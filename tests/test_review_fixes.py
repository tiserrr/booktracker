"""Regression tests for the final-review findings (Plan 1)."""
from datetime import UTC, date, datetime
from pathlib import Path

from app import models
from app.domain import preferences, stats
from app.domain import timer as timer_domain
from tests.conftest import ORIGIN, PASSWORD
from tests.factories import make_book, make_read, make_session

ROOT = Path(__file__).resolve().parent.parent


# I1: "0 pages a day" for a new reader
def test_pages_per_day_counts_from_first_activity(db, user):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b, started_on=date(2026, 12, 6))
    make_session(db, user, r, date(2026, 12, 6), progress=40)
    make_session(db, user, r, date(2026, 12, 7), progress=90)
    db.commit()
    assert stats.pages_per_day_avg(stats.load_stats_data(db, user), 2026, date(2026, 12, 8)) == 30


def test_home_never_shows_zero_pages_a_day(auth_client, db, user, monkeypatch):
    monkeypatch.setattr(preferences, "_now", lambda: datetime(2026, 12, 8, 18, tzinfo=UTC))
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b, started_on=date(2026, 1, 1))
    make_session(db, user, r, date(2026, 1, 1), progress=5)
    db.commit()
    html = auth_client.get("/").text
    assert "<dd>0</dd>" not in html  # 5 pages over 342 days → shown with a decimal, not "0"


# I2: saving while the timer runs
def test_save_uses_running_timer_for_that_read(auth_client, db, user, monkeypatch):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    db.commit()
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    t0 = datetime(2026, 12, 8, 18, 0, tzinfo=UTC)
    monkeypatch.setattr(timer_domain, "_now", lambda: t0)
    auth_client.post("/record/timer/start", data={"read_id": r.id})
    monkeypatch.setattr(timer_domain, "_now", lambda: t0.replace(minute=35))
    auth_client.post("/record", data={"read_id": r.id, "progress_end": "50", "duration_minutes": ""})
    s = db.query(models.ReadingSession).one()
    assert s.duration_seconds == 35 * 60
    assert db.query(models.Timer).count() == 0


# I3: PATCH must be partial
def test_patch_session_keeps_unsent_fields(auth_client, db, user):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    s = make_session(db, user, r, date(2026, 12, 2), progress=20, text="переказ", retelling_source="voice")
    db.commit()
    resp = auth_client.patch(f"/api/v1/sessions/{s.id}", json={"progress_end": 40})
    assert resp.status_code == 200
    db.refresh(s)
    assert (s.progress_end, s.retelling_text, s.retelling_source, s.date) == (40, "переказ", "voice", date(2026, 12, 2))


def test_patch_session_can_clear_text_explicitly(auth_client, db, user):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    s = make_session(db, user, r, date(2026, 12, 2), progress=20, text="x")
    db.commit()
    auth_client.patch(f"/api/v1/sessions/{s.id}", json={"retelling_text": None})
    db.refresh(s)
    assert s.retelling_text is None and s.progress_end == 20


# I4: password change revokes other cookies
def test_password_change_revokes_old_cookies(app, auth_client, db, user):
    from fastapi.testclient import TestClient

    from tests.conftest import login
    with TestClient(app, headers=ORIGIN) as other_device:
        login(other_device)
        assert other_device.get("/api/v1/books").status_code == 200
        r = auth_client.post("/account/password", data={"current": PASSWORD, "new": "new-pass-123",
                                                        "repeat": "new-pass-123"}, follow_redirects=False)
        assert r.status_code == 303
        assert other_device.get("/api/v1/books").status_code == 401
        assert auth_client.get("/api/v1/books").status_code == 200  # the device that changed it stays in


# Re-graded: non-finite numbers must never be stored
def test_infinite_values_rejected(auth_client, db, user):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    db.commit()
    assert auth_client.post("/record", data={"read_id": r.id, "progress_end": "1e400"}).status_code == 422
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    assert auth_client.post("/record", data={"read_id": r.id, "progress_end": "5",
                                             "duration_minutes": "1e400"}).status_code == 422
    raw = f'{{"read_id": {r.id}, "progress_end": 1e999}}'
    resp = auth_client.post("/api/v1/sessions", content=raw, headers={"content-type": "application/json"})
    assert resp.status_code == 422
    assert db.query(models.ReadingSession).count() == 0
    assert auth_client.get(f"/books/{b.id}").status_code == 200


# Re-graded: the deploy must not touch the deploy user's shared Docker login, nor other edge config
def test_deploy_script_uses_private_docker_config():
    script = (ROOT / "deploy/remote-deploy.sh").read_text()
    assert "DOCKER_CONFIG" in script and "mktemp" in script
    assert "edge-caddy-1" in script and "docker-compose.yml" not in script


def test_workflow_deploy_job_token_is_read_only():
    wf = (ROOT / ".github/workflows/deploy.yml").read_text()
    deploy_job = wf.split("\n  deploy:", 1)[1]
    assert "packages: read" in deploy_job


# The 2026-12-22 redesign (its sections 5 and 6) replaced the monthly words and hours charts of spec 7.6
def test_stats_page_shows_hours_and_no_short_retellings(auth_client, db, user, monkeypatch):
    monkeypatch.setattr(preferences, "_now", lambda: datetime(2026, 12, 8, 18, tzinfo=UTC))
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    make_session(db, user, r, date(2026, 3, 2), progress=30, duration=3600, text="один два три")
    db.commit()
    html = auth_client.get("/stats").text
    assert "Reading time" in html and "hour this year" in html
    assert "retelling" not in html.lower()  # three words are too few for a book of one's own
