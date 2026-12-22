from datetime import UTC, date, datetime

import pytest

from app.domain import preferences
from tests.factories import make_book, make_read, make_session


def test_home_and_stats_render_for_empty_user(auth_client):
    for url in ("/", "/stats", "/stats?year=all", "/stats?year=2019"):
        r = auth_client.get(url)
        assert r.status_code == 200, url
        low = r.text.lower()
        assert "nan" not in low.replace("non-fiction", "") and ">none<" not in low and "none " not in low
        assert "0 pages/hour" not in r.text and "0 pages an hour" not in r.text
    assert "Finish a book to see it here." in auth_client.get("/stats").text


def _at(monkeypatch, *when):
    monkeypatch.setattr(preferences, "_now", lambda: datetime(*when, tzinfo=UTC))


def test_home_shelf_and_goal(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    preferences.get_prefs(db, user).yearly_goals = {"2026": 30}
    make_read(db, user, make_book(db, user, title="Dune", total_pages=412), status="finished",
              finished_on=date(2026, 3, 1))
    db.commit()
    html = auth_client.get("/").text
    assert ">2026</h1>" in html and ">1 of 30 books<" in html and "29 to go" in html
    assert 'href="/library?shelf=finished"' in html and 'class="shelf"' in html

    preferences.get_prefs(db, user).yearly_goals = {}
    db.commit()
    html = auth_client.get("/").text
    assert ">1 book<" in html and "to go" not in html


def test_home_shelf_before_the_first_finished_book(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 1, 1, 12)
    assert "0 book" not in auth_client.get("/").text
    preferences.get_prefs(db, user).yearly_goals = {"2026": 24}
    db.commit()
    html = auth_client.get("/").text
    assert ">0 of 24 books<" in html and "24 to go" in html


def test_home_numbers_only_when_real(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    captions = ("this year", "in a row", "a day")

    def numbers():
        html = auth_client.get("/").text
        return [c for c in captions if c in html], html

    found, html = numbers()
    assert found == [] and "home-month full" in html

    r = make_read(db, user, make_book(db, user, total_pages=400), started_on=date(2026, 12, 1))
    make_session(db, user, r, date(2026, 12, 8), progress=3)
    db.commit()
    found, html = numbers()
    assert found == ["this year", "a day"] and "home-month full" not in html
    assert "<b>3</b>" in html and "<b>3.0</b>" in html and "pages each day" in html

    make_session(db, user, r, date(2026, 12, 7), progress=2)
    db.commit()
    found, html = numbers()
    assert found == list(captions) and "<b>2</b>" in html


def test_home_pages_a_day_under_one_is_not_zero(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 10, 18)
    r = make_read(db, user, make_book(db, user, total_pages=400), started_on=date(2026, 12, 1))
    make_session(db, user, r, date(2026, 12, 1), progress=3)
    db.commit()
    assert "<b>0.3</b>" in auth_client.get("/").text


def test_home_current_book(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    html = auth_client.get("/").text
    assert 'href="/library?shelf=want"' in html

    b = make_book(db, user, title="Dune", total_pages=412)
    r = make_read(db, user, b, started_on=date(2026, 12, 1))
    db.commit()
    html = auth_client.get("/").text
    assert "Started 1 December" in html and 'class="progress"' not in html and "Page " not in html
    assert 'class="drawn-cover"' in html and 'href="/library?shelf=want"' not in html

    make_session(db, user, r, date(2026, 12, 2), progress=60)
    make_session(db, user, r, date(2026, 12, 7), progress=160)
    db.commit()
    html = auth_client.get("/").text
    assert "Page 160 of 412" in html and "Done around 21 December" in html and 'class="progress"' in html


@pytest.mark.parametrize(("unit", "totals", "progress", "line"), [
    ("pages", {}, 160, "Page 160<"),
    ("percent", {}, 45, "45% read"),
    ("minutes", {"total_minutes": 540}, 130, "2h 10m of 9h<"),
    ("minutes", {}, 45, ">45m<"),
])
def test_home_current_book_units(auth_client, db, user, unit, totals, progress, line):
    r = make_read(db, user, make_book(db, user, **totals), unit=unit)
    make_session(db, user, r, date(2026, 12, 2), progress=progress)
    db.commit()
    assert line in auth_client.get("/").text


@pytest.mark.parametrize(("unit", "totals", "progress"), [
    ("pages", {"total_pages": 412}, 0),
    ("percent", {}, 0.4),
    ("minutes", {"total_minutes": 540}, 0.4),
])
def test_home_progress_that_rounds_to_zero_is_no_progress(auth_client, db, user, monkeypatch, unit, totals,
                                                          progress):
    _at(monkeypatch, 2026, 12, 8, 18)
    r = make_read(db, user, make_book(db, user, **totals), unit=unit, started_on=date(2026, 12, 1))
    make_session(db, user, r, date(2026, 12, 2), progress=0)
    make_session(db, user, r, date(2026, 12, 7), progress=progress)
    db.commit()
    html = auth_client.get("/").text
    assert 'class="now-position"' not in html and 'class="progress"' not in html
    assert "Started 1 December" in html and "Done around" not in html


def test_home_several_current_books_and_years_on_dates(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 22, 18)
    make_read(db, user, make_book(db, user, title="Old one"), started_on=date(2025, 3, 3))
    r = make_read(db, user, make_book(db, user, title="New one", total_pages=300), started_on=date(2026, 12, 20))
    make_session(db, user, r, date(2026, 12, 20), progress=50)
    make_session(db, user, r, date(2026, 12, 22), progress=90)
    db.commit()
    html = auth_client.get("/").text
    assert html.count('class="now"') == 2 and html.index("New one") < html.index("Old one")
    assert "Started 3 March 2025" in html  # long ago: the year is said
    assert "Done around 2 January<" in html  # just after New Year: it needs none


def test_home_shelf_link_says_where_it_goes(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    preferences.get_prefs(db, user).yearly_goals = {"2026": 30}
    make_read(db, user, make_book(db, user), status="finished", finished_on=date(2026, 3, 1))
    db.commit()
    html = auth_client.get("/").text
    assert html.count('aria-label="1 book finished, 29 to go. Open finished books"') == 2


def test_home_overfull_shelf_in_both_widths(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    for _ in range(220):  # more than fit at 5 px even across a computer screen
        make_read(db, user, make_book(db, user), status="finished", finished_on=date(2026, 3, 1))
    db.commit()
    assert auth_client.get("/").text.count('class="shelf overfull"') == 2


def test_home_empty_account(auth_client, monkeypatch):
    _at(monkeypatch, 2026, 1, 1, 12)
    r = auth_client.get("/")
    assert r.status_code == 200
    assert 'class="month-books"' in r.text and 'class="shelf"' in r.text
    assert "nan" not in r.text.lower() and "pages each day" not in r.text


def test_stats_hides_time_section_when_off(auth_client):
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": False, "retellings_enabled": False})
    html = auth_client.get("/stats").text
    assert "Reading time" not in html and "Retellings" not in html
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True, "retellings_enabled": True})
    html = auth_client.get("/stats").text
    assert "Reading time" in html and "Retellings" in html


def test_stats_year_selector(auth_client, db, user):
    b = make_book(db, user)
    make_read(db, user, b, status="finished", started_on=date(2024, 3, 1), finished_on=date(2024, 3, 9))
    db.commit()
    html = auth_client.get("/stats?year=2024").text
    assert 'href="/stats?year=2024"' in html and 'href="/stats?year=all"' in html
    assert "All time" in html


def test_stats_bad_year_falls_back(auth_client):
    assert auth_client.get("/stats?year=abc").status_code == 200


def test_seed_demo_refuses_production_db(monkeypatch, capsys):
    from app import cli
    monkeypatch.setenv("BT_DATABASE_URL", "sqlite:////data/books.db")
    monkeypatch.setenv("BT_SECRET_KEY", "x")
    assert cli.main(["seed-demo", "vitalii"]) == 1
    assert "refus" in capsys.readouterr().err.lower()


def test_seed_demo_creates_a_year_of_reading(db, user):
    from app import models
    from app.demo import seed_demo
    seed_demo(db, user, date(2026, 12, 8))
    finished = db.query(models.Read).filter_by(user_id=user.id, status="finished").all()
    assert 20 <= len(finished) <= 30
    assert all(r.finished_on.year == 2026 for r in finished)
    assert db.query(models.Read).filter_by(user_id=user.id, status="reading").count() >= 2
    assert db.query(models.ReadingSession).filter_by(user_id=user.id).count() > 30
