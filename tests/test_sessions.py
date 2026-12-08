from datetime import date, datetime, timezone

from app import models
from app.domain import preferences


def _setup(client, **book):
    data = {"title": "Dune", "kind": "fiction", "total_pages": 380} | book
    bid = client.post("/api/v1/books", json=data).json()["id"]
    return client.post(f"/api/v1/books/{bid}/reads", json={"started_on": "2026-12-01"}).json()["id"]


def test_create_session_and_list(auth_client):
    rid = _setup(auth_client)
    r = auth_client.post("/api/v1/sessions", json={"read_id": rid, "date": "2026-12-02", "progress_end": 40,
                                                   "retelling_text": "Пол прибуває на Арракіс."})
    assert r.status_code == 201 and r.json()["warnings"] == []
    s = r.json()["session"]
    assert s["retelling_source"] == "typed" and s["progress_end"] == 40
    assert [x["id"] for x in auth_client.get(f"/api/v1/reads/{rid}/sessions").json()] == [s["id"]]


def test_progress_beyond_total_warns(auth_client):
    rid = _setup(auth_client)
    r = auth_client.post("/api/v1/sessions", json={"read_id": rid, "date": "2026-12-02", "progress_end": 412})
    assert r.status_code == 201
    assert r.json()["warnings"] == ["Page 412 is past the book's 380 pages"]


def test_percent_over_100_warns(auth_client):
    bid = auth_client.post("/api/v1/books", json={"title": "E", "kind": "fiction"}).json()["id"]
    rid = auth_client.post(f"/api/v1/books/{bid}/reads", json={"started_on": "2026-12-01", "unit": "percent"}).json()["id"]
    r = auth_client.post("/api/v1/sessions", json={"read_id": rid, "progress_end": 120})
    assert r.status_code == 201 and r.json()["warnings"] == ["120% is past the end of the book"]


def test_negative_values_rejected(auth_client):
    rid = _setup(auth_client)
    assert auth_client.post("/api/v1/sessions", json={"read_id": rid, "progress_end": -1}).status_code == 422
    assert auth_client.post("/api/v1/sessions", json={"read_id": rid, "duration_seconds": -5}).status_code == 422


def test_empty_session_rejected(auth_client):
    rid = _setup(auth_client)
    assert auth_client.post("/api/v1/sessions", json={"read_id": rid}).status_code == 422
    assert auth_client.post("/api/v1/sessions", json={"read_id": rid, "retelling_text": "   "}).status_code == 422


def test_default_session_date_uses_user_timezone():
    prefs = models.UserPreferences(timezone="Europe/Warsaw")
    now = datetime(2026, 12, 7, 23, 30, tzinfo=timezone.utc)
    assert preferences.user_today(prefs, now) == date(2026, 12, 8)


def test_default_session_date_in_api_is_user_today(auth_client, monkeypatch):
    monkeypatch.setattr(preferences, "_now", lambda: datetime(2026, 12, 7, 23, 30, tzinfo=timezone.utc))
    rid = _setup(auth_client)
    s = auth_client.post("/api/v1/sessions", json={"read_id": rid, "progress_end": 10}).json()["session"]
    assert s["date"] == "2026-12-08"


def test_update_and_delete_session(auth_client):
    rid = _setup(auth_client)
    sid = auth_client.post("/api/v1/sessions", json={"read_id": rid, "progress_end": 10}).json()["session"]["id"]
    r = auth_client.patch(f"/api/v1/sessions/{sid}", json={"read_id": rid, "progress_end": 20,
                                                          "retelling_text": "edited"})
    assert r.json()["session"]["progress_end"] == 20 and r.json()["session"]["retelling_text"] == "edited"
    assert auth_client.delete(f"/api/v1/sessions/{sid}").status_code == 204
    assert auth_client.get(f"/api/v1/reads/{rid}/sessions").json() == []


def test_other_users_session_is_404(auth_client, other_client):
    rid = _setup(auth_client)
    sid = auth_client.post("/api/v1/sessions", json={"read_id": rid, "progress_end": 10}).json()["session"]["id"]
    assert other_client.patch(f"/api/v1/sessions/{sid}", json={"read_id": rid, "progress_end": 1}).status_code == 404
    assert other_client.delete(f"/api/v1/sessions/{sid}").status_code == 404
    assert other_client.get(f"/api/v1/reads/{rid}/sessions").status_code == 404
    assert other_client.post("/api/v1/sessions", json={"read_id": rid, "progress_end": 1}).status_code == 404


def test_cannot_move_session_to_other_users_read(auth_client, other_client):
    rid = _setup(auth_client)
    other_rid = _setup(other_client)
    sid = auth_client.post("/api/v1/sessions", json={"read_id": rid, "progress_end": 10}).json()["session"]["id"]
    assert auth_client.patch(f"/api/v1/sessions/{sid}",
                             json={"read_id": other_rid, "progress_end": 1}).status_code == 404
