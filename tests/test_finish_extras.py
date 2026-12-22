"""Finishing a book: the last retelling is offered first, and every answer can be edited afterwards."""
from datetime import timedelta

import pytest

from app import models
from app.domain import finish
from app.domain.preferences import get_prefs, user_today
from tests.factories import make_book, make_read, make_session


@pytest.fixture
def today(auth_client, db, user):
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": True})
    db.expire_all()
    return user_today(get_prefs(db, user))


def _reading(db, user, today, at=200, text=None, days_ago=2, total_pages=300, **read):
    r = make_read(db, user, make_book(db, user, total_pages=total_pages), started_on=today - timedelta(days=5), **read)
    make_session(db, user, r, today - timedelta(days=days_ago), progress=at, text=text)
    db.commit()
    return r


def _logs(db, read):
    db.expire_all()
    rows = db.query(models.ReadingSession).filter_by(read_id=read.id)
    return [(s.date, s.progress_end, s.retelling_text)
            for s in rows.order_by(models.ReadingSession.date, models.ReadingSession.id)]


# ---- the last retelling ------------------------------------------------------------

@pytest.mark.parametrize("status", ["reading", "paused"])
def test_finish_form_offers_the_last_retelling(auth_client, db, user, today, status):
    read = _reading(db, user, today, status=status)
    html = auth_client.get(f"/books/{read.book_id}").text
    assert 'name="retelling_text"' in html
    assert html.index('name="retelling_text"') < html.index("Mark as finished")


def test_finish_form_has_no_retelling_when_turned_off(auth_client, db, user, today):
    read = _reading(db, user, today)
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False})
    assert 'name="retelling_text"' not in auth_client.get(f"/books/{read.book_id}").text
    auth_client.post(f"/reads/{read.id}/finish", data={"retelling_text": "Hidden"})
    assert _logs(db, read)[-1] == (today, 300, None)


def test_not_offered_once_the_ending_is_retold(auth_client, db, user, today):
    read = _reading(db, user, today, at=300, text="Кінець")
    assert 'name="retelling_text"' not in auth_client.get(f"/books/{read.book_id}").text


def test_last_retelling_goes_on_the_final_log(auth_client, db, user, today):
    read = _reading(db, user, today)
    auth_client.post(f"/reads/{read.id}/finish", data={"retelling_text": "  Кінець  ", "rating": "4"})
    assert _logs(db, read)[1:] == [(today, 300, "Кінець")]
    assert read.status == "finished" and read.rating == 4
    assert db.query(models.ReadingSession).filter_by(retelling_text="Кінець").one().retelling_source == "typed"
    assert "Кінець" in auth_client.get(f"/books/{read.book_id}").text


def test_blank_retelling_still_finishes(auth_client, db, user, today):
    read = _reading(db, user, today)
    auth_client.post(f"/reads/{read.id}/finish", data={"retelling_text": "  "})
    assert _logs(db, read)[1:] == [(today, 300, None)] and read.status == "finished"


def test_last_page_logged_today_gets_the_retelling(db, user, today):
    read = _reading(db, user, today, at=300, days_ago=0)
    finish.finish_read(db, user, read.id, today, today, retelling="Кінець")
    assert _logs(db, read) == [(today, 300, "Кінець")]


@pytest.mark.parametrize("log", [
    {"at": 300},  # the last page was logged another day
    {"at": 300, "days_ago": 0, "text": "Раніше"},  # the last log already has a retelling
    {"at": 200, "total_pages": None},  # nobody knows where the book ends
])
def test_retelling_gets_its_own_log_and_moves_with_the_finish_date(db, user, today, log):
    read = _reading(db, user, today, **log)
    finish.finish_read(db, user, read.id, today, today, retelling="Кінець")
    logs = _logs(db, read)
    assert len(logs) == 2 and logs[-1] == (today, None, "Кінець")
    yesterday = today - timedelta(days=1)
    finish.edit_finish(db, user, read.id, yesterday, today)
    assert _logs(db, read)[-1] == (yesterday, None, "Кінець")
    assert len(_logs(db, read)) == 2


def test_finish_error_keeps_the_typed_retelling(auth_client, db, user, today):
    read = _reading(db, user, today)
    r = auth_client.post(f"/reads/{read.id}/finish",
                         data={"when": "other", "on": "2020-01-01", "retelling_text": "Довгий <переказ>"})
    assert r.status_code == 422 and "Довгий &lt;переказ&gt;" in r.text
    assert len(_logs(db, read)) == 1 and read.status == "reading"


# ---- editing the finish ----------------------------------------------------------------

def _finished(db, user, today, rating=None, on=True, text=None, source="app"):
    r = make_read(db, user, make_book(db, user, total_pages=300), status="finished",
                  finished_on=today if on else None, rating=rating, source=source)
    if text:
        make_session(db, user, r, today, progress=300, text=text, source=source, retelling_source="voice")
    db.commit()
    return r


def _edit(client, read, on, **data):
    return client.post(f"/reads/{read.id}/finish/edit", data={"when": "other", "on": on.isoformat() if on else "", **data},
                       follow_redirects=False)


@pytest.mark.parametrize("rating,value", [(4.0, "4"), (3.5, "3.5")])
def test_one_edit_form_starts_from_the_saved_answers(auth_client, db, user, today, rating, value):
    read = _finished(db, user, today, rating, text="Кінець")
    html = auth_client.get(f"/books/{read.book_id}").text
    form = html.split(f'action="/reads/{read.id}/finish/edit"', 1)[1].split("</form>", 1)[0]
    assert html.count("Edit finish") == 1
    assert f'name="rating" value="{value}" checked' in form and ">Кінець</textarea>" in form
    assert f'name="on" value="{today.isoformat()}"' in form
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False})
    assert "retelling_text" not in auth_client.get(f"/books/{read.book_id}").text


def test_edit_everything_at_once(auth_client, db, user, today):
    read = _finished(db, user, today, 3, text="Кінець")
    yesterday = today - timedelta(days=1)
    r = _edit(auth_client, read, yesterday, rating="4.5", retelling_text="Новий кінець")
    assert r.status_code == 303 and r.headers["location"] == f"/books/{read.book_id}"
    assert _logs(db, read) == [(yesterday, 300, "Новий кінець")]
    assert (read.rating, read.finished_on, read.status) == (4.5, yesterday, "finished")


def test_forgotten_rating_changes_only_the_rating(auth_client, db, user, today):
    """Even when the date would be refused now, and without adding logs or touching the retelling."""
    read = _finished(db, user, today - timedelta(days=3))
    make_session(db, user, read, today, progress=120, text="Один\nДва", retelling_source="voice")
    db.commit()
    assert _edit(auth_client, read, today - timedelta(days=3), rating="4", retelling_text="").status_code == 303
    assert _logs(db, read) == [(today, 120, "Один\nДва")] and read.rating == 4


def test_unchanged_retelling_keeps_its_source(auth_client, db, user, today):
    read = _finished(db, user, today, text="Один\nДва")
    _edit(auth_client, read, today, rating="4", retelling_text="Один\r\nДва")
    assert _logs(db, read) == [(today, 300, "Один\nДва")]
    assert db.query(models.ReadingSession).one().retelling_source == "voice"


def test_retelling_can_be_added_and_removed_later(auth_client, db, user, today):
    read = _finished(db, user, today)
    _edit(auth_client, read, today, retelling_text="Кінець")
    assert _logs(db, read) == [(today, None, "Кінець")]
    _edit(auth_client, read, today, retelling_text="")
    assert _logs(db, read) == []  # it held nothing else
    told = _finished(db, user, today, text="Кінець")
    _edit(auth_client, told, today, retelling_text="")
    assert _logs(db, told) == [(today, 300, None)]


def test_hidden_retelling_survives_an_edit(auth_client, db, user, today):
    read = _finished(db, user, today, text="Кінець")
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False})
    _edit(auth_client, read, today, rating="5")
    assert _logs(db, read) == [(today, 300, "Кінець")] and read.rating == 5


def test_unknown_finish_date_stays_unknown(auth_client, db, user, today):
    read = _finished(db, user, today, on=False)
    assert 'name="when" value="other" checked' in auth_client.get(f"/books/{read.book_id}").text
    assert _edit(auth_client, read, None, rating="4", retelling_text="Кінець").status_code == 303
    db.refresh(read)
    assert read.finished_on is None and read.rating == 4
    assert ">Кінець</textarea>" in auth_client.get(f"/books/{read.book_id}").text


def test_edit_error_keeps_the_answers_and_changes_nothing(auth_client, db, user, today):
    read = _finished(db, user, today, 3, text="Кінець")
    r = _edit(auth_client, read, today + timedelta(days=1), rating="4.5", retelling_text="Інший")
    assert r.status_code == 422 and "future" in r.text and ">Інший</textarea>" in r.text
    assert 'value="4.5" checked' in r.text and '<details class="finish-edit" open>' in r.text
    assert _logs(db, read) == [(today, 300, "Кінець")] and read.rating == 3


@pytest.mark.parametrize("bad", ["9", "4.2", "nan", "abc"])
def test_bad_rating_changes_nothing(auth_client, db, user, today, bad):
    read = _finished(db, user, today, 3)
    assert _edit(auth_client, read, today, rating=bad).status_code == 422
    db.refresh(read)
    assert read.rating == 3


def test_only_your_own_finished_books_can_be_edited(auth_client, db, user, today):
    assert _edit(auth_client, _reading(db, user, today), today, rating="4").status_code == 409
    other = models.User(username="other", display_name="O", password_hash="x")
    db.add(other)
    db.flush()
    assert _edit(auth_client, _finished(db, other, today), today, rating="4").status_code == 404


@pytest.mark.parametrize("before", [None, "Кінець"])
def test_last_page_added_later_shares_a_log_with_the_retelling(auth_client, db, user, today, before):
    read = _reading(db, user, today, total_pages=None)
    finish.finish_read(db, user, read.id, today, today, retelling=before)
    _edit(auth_client, read, today, last="280", retelling_text="Кінець")
    assert _logs(db, read)[1:] == [(today, 280, "Кінець")]
    assert ">Кінець</textarea>" in auth_client.get(f"/books/{read.book_id}").text
