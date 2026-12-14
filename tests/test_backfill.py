from datetime import date, timedelta

import pytest

from app import models
from app.domain import library
from app.domain.library import BackfillError
from app.domain.preferences import get_prefs, user_today
from tests.factories import make_book, make_read

TODAY = date(2026, 12, 14)


def test_backfill_values_even():
    assert library.backfill_values(150, 5) == [30, 60, 90, 120, 150]


def test_backfill_values_rounding():
    assert library.backfill_values(100, 3) == [33, 67, 100]


def test_backfill_fraction_ends_exact():
    vals = library.backfill_values(42.5, 4)
    assert vals[-1] == 42.5 and vals == sorted(vals)


def _sessions(db, read):
    return db.query(models.ReadingSession).filter_by(read_id=read.id).order_by(models.ReadingSession.date).all()


def test_start_backfilled_dec9(db, user):
    b = make_book(db, user, total_pages=400)
    db.commit()
    read = library.start_read_backfilled(db, user, b.id, date(2026, 12, 9), 150, TODAY)
    assert read.status == "reading" and read.started_on == date(2026, 12, 9)
    ss = _sessions(db, read)
    assert [s.date for s in ss] == [date(2026, 12, d) for d in range(9, 14)]
    assert [s.progress_end for s in ss] == [30, 60, 90, 120, 150]
    assert {s.source for s in ss} == {"backfill"}


def test_start_today_one_session(db, user):
    b = make_book(db, user)
    db.commit()
    read = library.start_read_backfilled(db, user, b.id, TODAY, 20, TODAY)
    assert [(s.date, s.progress_end) for s in _sessions(db, read)] == [(TODAY, 20)]


def test_future_date_and_zero_page_rejected(db, user):
    with pytest.raises(BackfillError, match="future"):
        library.check_backfill(TODAY + timedelta(days=1), 10, TODAY)
    with pytest.raises(BackfillError, match="above 0"):
        library.check_backfill(TODAY, 0, TODAY)


def _today(db, user):
    return user_today(get_prefs(db, user))


BOOK = {"kind": "fiction", "format": "paper", "total_pages": "300"}


def _add(auth_client, title, **fields):
    return auth_client.post("/books/new", data={"title": title, **BOOK, **fields}, follow_redirects=False)


def _read(db, title):
    book = db.query(models.Book).filter_by(title=title).one()
    return db.query(models.Read).filter_by(book_id=book.id).one_or_none()


def test_add_book_want_to_read(auth_client, db, user):
    assert _add(auth_client, "Later", shelf="want").status_code == 303
    assert _read(db, "Later") is None


def test_add_book_reading_now_starts_today(auth_client, db, user):
    assert _add(auth_client, "Now", shelf="reading", started_on="", current="").status_code == 303
    read = _read(db, "Now")
    assert read.status == "reading" and read.started_on == _today(db, user) and _sessions(db, read) == []


def test_add_book_reading_with_date_and_page_backfills(auth_client, db, user):
    start = _today(db, user) - timedelta(days=5)
    assert _add(auth_client, "Mid", shelf="reading", started_on=start.isoformat(), current="150").status_code == 303
    read = _read(db, "Mid")
    assert read.started_on == start
    assert [s.progress_end for s in _sessions(db, read)] == [30, 60, 90, 120, 150]


def test_filled_fields_start_the_book_even_without_choice(auth_client, db, user):
    start = _today(db, user) - timedelta(days=2)
    assert _add(auth_client, "Filled", started_on=start.isoformat(), current="40").status_code == 303
    assert [s.progress_end for s in _sessions(db, _read(db, "Filled"))] == [20, 40]
    assert _add(auth_client, "Filled want", shelf="want", current="12").status_code == 303
    read = _read(db, "Filled want")
    assert read.started_on == _today(db, user) and [s.progress_end for s in _sessions(db, read)] == [12]


def test_old_page_checkbox_still_works(auth_client, db, user):
    start = _today(db, user) - timedelta(days=5)
    assert _add(auth_client, "Old page", already_started="1", started_on=start.isoformat(),
                current="150").status_code == 303
    assert len(_sessions(db, _read(db, "Old page"))) == 5


def test_add_book_needs_a_shelf_choice(auth_client, db, user):
    r = _add(auth_client, "Undecided")
    assert r.status_code == 422 and "Choose Want to read or Reading now" in r.text
    assert db.query(models.Book).filter_by(title="Undecided").count() == 0


def test_add_book_bad_start_creates_nothing(auth_client, db, user):
    future = _today(db, user) + timedelta(days=2)
    r = _add(auth_client, "Nope", shelf="reading", started_on=future.isoformat(), current="10")
    assert r.status_code == 422 and "future" in r.text
    r = _add(auth_client, "Nope", shelf="reading", started_on="", current="x")
    assert r.status_code == 422 and "above 0" in r.text
    assert db.query(models.Book).filter_by(title="Nope").count() == 0


def test_add_form_shows_the_choice(auth_client):
    html = auth_client.get("/books/new").text
    assert 'name="shelf" value="want"' in html and 'name="shelf" value="reading"' in html
    assert "already_started" not in html


def test_start_page_empty_fields_start_today(auth_client, db, user):
    b = make_book(db, user, title="Wanted")
    db.commit()
    html = auth_client.get(f"/books/{b.id}/start").text
    assert "Started on" in html and "already_started" not in html
    assert auth_client.post(f"/books/{b.id}/start", data={"started_on": "", "current": ""},
                            follow_redirects=False).status_code == 303
    read = db.query(models.Read).filter_by(book_id=b.id).one()
    assert read.started_on == _today(db, user) and _sessions(db, read) == []


def test_start_page_with_date_and_page(auth_client, db, user):
    b = make_book(db, user, title="Wanted")
    db.commit()
    start = _today(db, user) - timedelta(days=2)
    assert auth_client.post(f"/books/{b.id}/start", data={"started_on": start.isoformat(), "current": "40"},
                            follow_redirects=False).status_code == 303
    read = db.query(models.Read).filter_by(book_id=b.id).one()
    assert [s.progress_end for s in _sessions(db, read)] == [20, 40]


def test_start_page_date_only(auth_client, db, user):
    b = make_book(db, user)
    db.commit()
    start = _today(db, user) - timedelta(days=3)
    auth_client.post(f"/books/{b.id}/start", data={"started_on": start.isoformat(), "current": ""})
    read = db.query(models.Read).filter_by(book_id=b.id).one()
    assert read.started_on == start and _sessions(db, read) == []


def test_start_form_bad_input_422(auth_client, db, user):
    b = make_book(db, user)
    db.commit()
    r = auth_client.post(f"/books/{b.id}/start", data={"started_on": "", "current": "-3"})
    assert r.status_code == 422 and db.query(models.Read).filter_by(book_id=b.id).count() == 0


def test_start_when_reading_409(auth_client, db, user):
    b = make_book(db, user)
    make_read(db, user, b)
    db.commit()
    assert auth_client.post(f"/books/{b.id}/start", data={"started_on": "2026-12-01",
                                                          "current": "5"}).status_code == 409


def test_want_list_has_start_link(auth_client, db, user):
    b = make_book(db, user, title="Wanted")
    db.commit()
    html = auth_client.get("/library?shelf=want").text
    assert f'href="/books/{b.id}/start"' in html
    assert f'href="/books/{b.id}/start"' in auth_client.get(f"/books/{b.id}").text


def test_backfilled_days_count_toward_streak(db, user):
    from app.domain import stats
    b = make_book(db, user, total_pages=400)
    db.commit()
    library.start_read_backfilled(db, user, b.id, date(2026, 12, 9), 150, TODAY)
    assert stats.streak(stats.load_stats_data(db, user), TODAY) == 5
