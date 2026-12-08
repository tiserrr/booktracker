from datetime import UTC, date, datetime

import pytest

from app.domain import preferences
from app.ui.routes import greeting
from tests.factories import make_book, make_read, make_session


def test_home_and_stats_render_for_empty_user(auth_client):
    for url in ("/", "/stats", "/stats?year=all", "/stats?year=2019"):
        r = auth_client.get(url)
        assert r.status_code == 200, url
        low = r.text.lower()
        assert "nan" not in low.replace("non-fiction", "") and ">none<" not in low and "none " not in low
        assert "0 pages/hour" not in r.text and "0 pages an hour" not in r.text
    assert "Start a streak today." in auth_client.get("/").text
    assert "Finish a book to see it here." in auth_client.get("/stats").text


@pytest.mark.parametrize(("hour", "word"), [(4, "Evening"), (5, "Morning"), (11, "Morning"), (12, "Afternoon"),
                                            (17, "Afternoon"), (18, "Evening"), (23, "Evening")])
def test_greeting_by_local_hour(hour, word):
    assert greeting(datetime(2026, 12, 8, hour, 30)) == word


def test_home_greeting_uses_user_timezone(auth_client, monkeypatch):
    # 05:30 UTC is 06:30 in Warsaw → morning
    monkeypatch.setattr(preferences, "_now", lambda: datetime(2026, 12, 8, 5, 30, tzinfo=UTC))
    assert "Morning, Vitalii" in auth_client.get("/").text


def test_home_shows_streak_goal_and_current(auth_client, db, user, monkeypatch):
    monkeypatch.setattr(preferences, "_now", lambda: datetime(2026, 12, 8, 18, 0, tzinfo=UTC))
    preferences.get_prefs(db, user).yearly_goals = {"2026": 30}
    b = make_book(db, user, title="Dune", total_pages=412)
    r = make_read(db, user, b, started_on=date(2026, 12, 1))
    for d in (6, 7, 8):
        make_session(db, user, r, date(2026, 12, d), progress=d * 20)
    db.commit()
    html = auth_client.get("/").text
    assert "Day 3 of your reading streak." in html
    assert "of 30 books" in html and "Dune" in html and 'class="ring-arc"' in html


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
