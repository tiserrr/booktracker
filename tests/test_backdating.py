"""Progress and finishing on the day it happened, not the day it was logged."""
from datetime import UTC, date, datetime, timedelta

import pytest

from app import models
from app.domain import finish, library, stats
from app.domain import timer as timer_domain
from app.domain.finish import FinishError
from app.domain.preferences import get_prefs, user_today
from tests.factories import make_book, make_read, make_session

TODAY = date(2026, 12, 15)
YESTERDAY = TODAY - timedelta(days=1)


def _today(db, user):
    return user_today(get_prefs(db, user))


def _logs(db, read):
    db.expire_all()
    rows = db.query(models.ReadingSession).filter_by(read_id=read.id).order_by(models.ReadingSession.date,
                                                                               models.ReadingSession.id)
    return [(s.date, s.progress_end) for s in rows]


def _reading(db, user, at=200, days_ago=2, today=TODAY, unit="pages", **book):
    b = make_book(db, user, **({"total_pages": 300} | book))
    read = make_read(db, user, b, unit=unit, started_on=today - timedelta(days=5))
    if at is not None:
        make_session(db, user, read, today - timedelta(days=days_ago), progress=at)
    db.commit()
    return read


# ---- saving progress --------------------------------------------------------------

def _save(client, read, **data):
    return client.post("/record", data={"read_id": read.id, "progress_end": "240", **data}, follow_redirects=False)


@pytest.mark.parametrize("fields,ago", [({}, 0), ({"when": "today"}, 0), ({"when": "yesterday"}, 1)])
def test_progress_day(auth_client, db, user, fields, ago):
    today = _today(db, user)
    read = _reading(db, user, at=None, today=today)
    assert _save(auth_client, read, **fields).status_code == 303
    assert _logs(db, read) == [(today - timedelta(days=ago), 240)]


def test_progress_another_date(auth_client, db, user):
    today = _today(db, user)
    read = _reading(db, user, at=None, today=today)
    day = today - timedelta(days=4)
    assert _save(auth_client, read, when="other", on=day.isoformat()).status_code == 303
    assert _logs(db, read) == [(day, 240)]


@pytest.mark.parametrize("ahead,message", [(1, "future"), (None, "Choose a date")])
def test_progress_bad_date_saves_nothing_and_keeps_input(auth_client, db, user, ahead, message):
    today = _today(db, user)
    read = _reading(db, user, at=None, today=today)
    on = (today + timedelta(days=ahead)).isoformat() if ahead else ""
    r = _save(auth_client, read, when="other", on=on)
    assert r.status_code == 422 and message in r.text and 'value="240"' in r.text
    assert 'name="when" value="other" checked' in r.text
    assert _logs(db, read) == []


def test_progress_form_preselects_today(auth_client, db, user):
    _reading(db, user)
    assert 'name="when" value="today" checked' in auth_client.get("/record").text


def test_running_timer_is_left_alone_by_yesterdays_progress(auth_client, db, user):
    read = _reading(db, user, at=None, today=_today(db, user))
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    timer_domain.start_timer(db, user, read.id, datetime.now(UTC))
    _save(auth_client, read, when="yesterday")
    db.expire_all()
    assert db.query(models.ReadingSession).one().duration_seconds is None
    assert timer_domain.get_timer(db, user) is not None


# ---- finishing --------------------------------------------------------------------

def test_finish_yesterday_logs_the_last_pages(db, user):
    read = _reading(db, user)
    finish.finish_read(db, user, read.id, YESTERDAY, TODAY, rating=4.5)
    assert (read.status, read.finished_on, read.rating) == ("finished", YESTERDAY, 4.5)
    assert _logs(db, read) == [(TODAY - timedelta(days=2), 200), (YESTERDAY, 300)]
    d = stats.load_stats_data(db, user)
    assert stats.total_pages(d, None) == 300 and stats.streak(d, TODAY) == 2


def test_finish_does_not_duplicate_the_last_page(db, user):
    read = _reading(db, user, at=300)
    finish.finish_read(db, user, read.id, YESTERDAY, TODAY)
    assert len(_logs(db, read)) == 1


@pytest.mark.parametrize("unit,book,end", [("minutes", {"total_minutes": 600}, 600), ("percent", {}, 100)])
def test_finish_uses_the_reads_own_unit(db, user, unit, book, end):
    read = _reading(db, user, at=50, unit=unit, **book)
    finish.finish_read(db, user, read.id, TODAY, TODAY)
    assert _logs(db, read)[-1] == (TODAY, end)


def test_unknown_length_uses_last_page_or_adds_nothing(db, user):
    a = _reading(db, user, total_pages=None)
    b = _reading(db, user, total_pages=None)
    assert finish.needs_last(a)
    finish.finish_read(db, user, a.id, TODAY, TODAY, last=280)
    finish.finish_read(db, user, b.id, TODAY, TODAY)
    assert _logs(db, a)[-1] == (TODAY, 280) and len(_logs(db, b)) == 1


@pytest.mark.parametrize("on,message", [(TODAY + timedelta(days=1), "future"), (TODAY - timedelta(days=9), "started"),
                                        (TODAY - timedelta(days=3), "logged")])
def test_impossible_finish_dates_change_nothing(db, user, on, message):
    read = _reading(db, user)
    with pytest.raises(FinishError, match=message):
        finish.finish_read(db, user, read.id, on, TODAY)
    db.expire_all()
    assert read.status == "reading" and len(_logs(db, read)) == 1


def test_finished_book_cannot_finish_again(db, user):
    read = _reading(db, user)
    finish.finish_read(db, user, read.id, TODAY, TODAY)
    with pytest.raises(library.InvalidTransition):
        finish.finish_read(db, user, read.id, TODAY, TODAY)


def test_api_finish_logs_too_and_rejects_bad_dates(auth_client, db, user):
    read = _reading(db, user, today=_today(db, user))
    url = f"/api/v1/reads/{read.id}/finish"
    assert auth_client.post(url, json={"on": "2020-01-01"}).status_code == 422
    assert auth_client.post(url, json={"on": _today(db, user).isoformat()}).status_code == 200
    assert _logs(db, read)[-1] == (_today(db, user), 300)


# ---- changing the finish date ------------------------------------------------------

def test_change_adds_the_missing_log(db, user):
    """A book finished before this feature: dated the next morning, with no final log."""
    read = _reading(db, user)
    library.change_read_status(db, user, read.id, "finish", TODAY, 4)
    finish.change_finish_date(db, user, read.id, YESTERDAY, TODAY)
    assert read.finished_on == YESTERDAY and read.rating == 4
    assert _logs(db, read)[-1] == (YESTERDAY, 300)


def test_change_moves_the_final_log(db, user):
    read = _reading(db, user)
    finish.finish_read(db, user, read.id, TODAY, TODAY)
    finish.change_finish_date(db, user, read.id, YESTERDAY, TODAY)
    assert _logs(db, read) == [(TODAY - timedelta(days=2), 200), (YESTERDAY, 300)]


def test_change_moves_the_final_log_when_length_is_unknown(db, user):
    read = _reading(db, user, total_pages=None)
    finish.finish_read(db, user, read.id, TODAY, TODAY, last=280)
    finish.change_finish_date(db, user, read.id, YESTERDAY, TODAY)
    assert _logs(db, read)[-1] == (YESTERDAY, 280) and len(_logs(db, read)) == 2


def test_change_cannot_go_before_an_earlier_log(db, user):
    read = _reading(db, user)
    finish.finish_read(db, user, read.id, TODAY, TODAY)
    with pytest.raises(FinishError, match="logged"):
        finish.change_finish_date(db, user, read.id, TODAY - timedelta(days=3), TODAY)
    db.expire_all()
    assert read.finished_on == TODAY and _logs(db, read)[-1] == (TODAY, 300)


def test_change_imported_book_gets_only_the_date(db, user):
    b = make_book(db, user, total_pages=300, source="bookmory")
    read = make_read(db, user, b, status="finished", started_on=date(2026, 11, 1), finished_on=date(2026, 11, 9),
                     source="bookmory")
    make_session(db, user, read, date(2026, 11, 9), text="Переказ", source="gdoc")
    db.commit()
    finish.change_finish_date(db, user, read.id, date(2026, 11, 8), TODAY)
    assert read.finished_on == date(2026, 11, 8) and _logs(db, read) == [(date(2026, 11, 9), None)]


def test_change_needs_a_finished_book(db, user):
    read = _reading(db, user)
    with pytest.raises(library.InvalidTransition):
        finish.change_finish_date(db, user, read.id, TODAY, TODAY)


# ---- book page ----------------------------------------------------------------------

def test_finish_form_yesterday(auth_client, db, user):
    today = _today(db, user)
    read = _reading(db, user, today=today)
    assert "Last page" not in auth_client.get(f"/books/{read.book_id}").text
    r = auth_client.post(f"/reads/{read.id}/finish", data={"when": "yesterday", "rating": "4"}, follow_redirects=False)
    assert r.status_code == 303
    assert _logs(db, read)[-1] == (today - timedelta(days=1), 300)
    assert read.finished_on == today - timedelta(days=1) and read.rating == 4


def test_finish_form_error_keeps_the_form_open(auth_client, db, user):
    today = _today(db, user)
    read = _reading(db, user, today=today)
    r = auth_client.post(f"/reads/{read.id}/finish", data={
        "when": "other", "on": (today - timedelta(days=4)).isoformat(), "rating": "4.5"})
    assert r.status_code == 422 and "logged" in r.text and '<details class="finish" open>' in r.text
    assert 'value="4.5" checked' in r.text
    db.expire_all()
    assert read.status == "reading"


def test_finish_form_asks_last_page_when_length_unknown(auth_client, db, user):
    today = _today(db, user)
    read = _reading(db, user, today=today, total_pages=None)
    assert "Last page" in auth_client.get(f"/books/{read.book_id}").text
    url = f"/reads/{read.id}/finish"
    assert auth_client.post(url, data={"last": "abc"}).status_code == 422
    assert auth_client.post(url, data={"last": "-5"}).status_code == 422
    auth_client.post(url, data={"last": "280"})
    assert _logs(db, read)[-1] == (today, 280)


def test_change_finish_date_form(auth_client, db, user):
    today = _today(db, user)
    read = _reading(db, user, today=today)
    library.change_read_status(db, user, read.id, "finish", today)
    page = auth_client.get(f"/books/{read.book_id}").text
    assert f'action="/reads/{read.id}/finish-date"' in page
    assert f'name="on" value="{today.isoformat()}"' in page
    url = f"/reads/{read.id}/finish-date"
    assert auth_client.post(url, data={"when": "other", "on": ""}).status_code == 422
    assert auth_client.post(url, data={"when": "yesterday"}, follow_redirects=False).status_code == 303
    assert _logs(db, read)[-1] == (today - timedelta(days=1), 300)


def test_cannot_change_someone_elses_finish_date(auth_client, db, user):
    other = models.User(username="other", display_name="O", password_hash="x")
    db.add(other)
    db.flush()
    read = make_read(db, other, make_book(db, other), status="finished", finished_on=TODAY)
    db.commit()
    assert auth_client.post(f"/reads/{read.id}/finish-date", data={"when": "today"}).status_code == 404
