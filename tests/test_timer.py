from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.domain import library, timer
from app.domain.library import BookIn
from tests.conftest import ORIGIN


def t(h, m=0, s=0):
    return datetime(2026, 12, 8, h, m, s, tzinfo=UTC)


@pytest.fixture
def read(db, user):
    b = library.create_book(db, user, BookIn(title="Dune", kind="fiction"))
    return library.start_read(db, user, b.id, date(2026, 12, 1))


def test_elapsed_excludes_paused_time(db, user, read):
    timer.start_timer(db, user, read.id, t(20))
    timer.pause_timer(db, user, t(20, 30))
    timer.resume_timer(db, user, t(21))
    assert timer.elapsed_seconds(timer.get_timer(db, user), t(21, 15)) == 2700


def test_elapsed_while_paused_is_frozen(db, user, read):
    timer.start_timer(db, user, read.id, t(20))
    timer.pause_timer(db, user, t(20, 10))
    assert timer.elapsed_seconds(timer.get_timer(db, user), t(23)) == 600


def test_second_start_conflicts(db, user, read):
    timer.start_timer(db, user, read.id, t(20))
    with pytest.raises(timer.TimerConflict) as e:
        timer.start_timer(db, user, read.id, t(20, 5))
    assert e.value.read_id == read.id


def test_stop_returns_seconds_and_clears(db, user, read):
    timer.start_timer(db, user, read.id, t(20))
    assert timer.stop_timer(db, user, t(20, 45)) == (read.id, 2700)
    assert timer.get_timer(db, user) is None


def test_forgotten_after_3h(db, user, read):
    tm = timer.start_timer(db, user, read.id, t(18))
    assert timer.is_forgotten(tm, t(21, 0, 1)) is True
    assert timer.is_forgotten(tm, t(20, 59)) is False


def test_timer_survives_new_client(app, auth_client, read):
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    auth_client.post("/api/v1/timer/start", json={"read_id": read.id})
    first = auth_client.get("/api/v1/timer").json()
    with TestClient(app, headers=ORIGIN) as fresh:
        fresh.cookies.update(auth_client.cookies)
        second = fresh.get("/api/v1/timer").json()
    assert first["active"] and second["started_at"] == first["started_at"]


def test_timer_endpoints_hidden_when_tracking_off(auth_client, read):
    assert auth_client.get("/api/v1/timer").status_code == 404
    assert auth_client.post("/api/v1/timer/start", json={"read_id": read.id}).status_code == 404
    assert auth_client.post("/api/v1/timer/discard").status_code == 204


def test_timer_api_flow(auth_client, read):
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    assert auth_client.post("/api/v1/timer/start", json={"read_id": read.id}).status_code == 200
    assert auth_client.post("/api/v1/timer/start", json={"read_id": read.id}).status_code == 409
    assert auth_client.post("/api/v1/timer/pause").json()["paused"] is True
    assert auth_client.post("/api/v1/timer/resume").json()["paused"] is False
    r = auth_client.post("/api/v1/timer/stop").json()
    assert r["read_id"] == read.id and r["seconds"] >= 0
    assert auth_client.get("/api/v1/timer").json() == {"active": False}


def test_cannot_time_other_users_read(auth_client, other_client, read):
    other_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    assert other_client.post("/api/v1/timer/start", json={"read_id": read.id}).status_code == 404


def test_naive_datetimes_from_sqlite_are_utc(db, user, read):
    timer.start_timer(db, user, read.id, t(20))
    db.expire_all()
    tm = timer.get_timer(db, user)
    assert timer.elapsed_seconds(tm, t(20) + timedelta(minutes=1)) == 60
