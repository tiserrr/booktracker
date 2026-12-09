from datetime import UTC, datetime

from app import models
from app.auth import verify_password
from app.domain import preferences
from tests.conftest import PASSWORD


def _form(**kw):
    base = {"retellings_enabled": "on", "retelling_language": "uk", "timezone": "Europe/Warsaw", "goal": ""}
    base.update(kw)
    return {k: v for k, v in base.items() if v is not None}


def _prefs(db, user):
    db.expire_all()
    return db.query(models.UserPreferences).filter_by(user_id=user.id).one()


def test_preferences_page_shows_help_text(auth_client):
    html = auth_client.get("/account/preferences").text
    assert "Retell what you read, by talking or writing. Off hides retellings everywhere; nothing is deleted." in html
    assert "Show a timer and time-based stats. Off hides them; nothing is deleted." in html
    assert 'action="/logout"' in html and "Change password" in html


def test_toggle_retellings_changes_nav(auth_client, db, user):
    r = auth_client.post("/account/preferences", data=_form(retellings_enabled=None), follow_redirects=False)
    assert r.status_code == 303
    assert _prefs(db, user).retellings_enabled is False
    html = auth_client.get("/account/preferences").text
    assert ">Log progress<" in html and "Retelling language" not in html
    auth_client.post("/account/preferences", data=_form())
    assert ">Record<" in auth_client.get("/").text


def test_language_kept_when_retellings_off(auth_client, db, user):
    auth_client.post("/account/preferences", data=_form(retelling_language="pl"))
    auth_client.post("/account/preferences", data={"timezone": "Europe/Warsaw", "goal": ""})
    p = _prefs(db, user)
    assert p.retellings_enabled is False and p.retelling_language == "pl"


def test_toggle_time_tracking_shows_timer_bar(auth_client, db, user):
    auth_client.post("/account/preferences", data=_form(track_reading_time="on"))
    assert _prefs(db, user).track_reading_time is True
    b = models.Book(user_id=user.id, title="B", authors="", kind="fiction", tags=[], source="app")
    db.add(b)
    db.flush()
    db.add(models.Read(user_id=user.id, book_id=b.id, status="reading", progress_unit="pages", source="app"))
    db.commit()
    assert "timer-bar" in auth_client.get("/record").text
    auth_client.post("/account/preferences", data=_form())
    assert "timer-bar" not in auth_client.get("/record").text


def test_goal_saved_per_year(auth_client, db, user, monkeypatch):
    monkeypatch.setattr(preferences, "_now", lambda: datetime(2026, 6, 1, 12, tzinfo=UTC))
    preferences.get_prefs(db, user).yearly_goals = {"2025": 20}
    db.commit()
    auth_client.post("/account/preferences", data=_form(goal="30"))
    assert _prefs(db, user).yearly_goals == {"2025": 20, "2026": 30}
    assert 'name="goal" value="30"' in auth_client.get("/account/preferences").text
    auth_client.post("/account/preferences", data=_form(goal=""))
    assert _prefs(db, user).yearly_goals == {"2025": 20}


def test_invalid_goal_and_timezone_rejected(auth_client, db, user):
    r = auth_client.post("/account/preferences", data=_form(goal="0"))
    assert r.status_code == 422 and "role=\"alert\"" in r.text
    r = auth_client.post("/account/preferences", data=_form(timezone="Mars/Olympus"))
    assert r.status_code == 422
    assert _prefs(db, user).timezone == "Europe/Warsaw"


def test_timezone_saved(auth_client, db, user):
    auth_client.post("/account/preferences", data=_form(timezone="America/New_York"))
    assert _prefs(db, user).timezone == "America/New_York"


def test_change_password_requires_current(auth_client, db, user, client):
    r = auth_client.post("/account/password", data={"current": "wrong-one", "new": "new-pass-123",
                                                     "repeat": "new-pass-123"})
    assert r.status_code == 422 and "Current password is wrong" in r.text
    r = auth_client.post("/account/password", data={"current": PASSWORD, "new": "short", "repeat": "short"})
    assert r.status_code == 422 and "at least 10 characters" in r.text
    r = auth_client.post("/account/password", data={"current": PASSWORD, "new": "new-pass-123",
                                                     "repeat": "other-pass-123"})
    assert r.status_code == 422 and "passwords don&#39;t match" in r.text
    r = auth_client.post("/account/password", data={"current": PASSWORD, "new": "new-pass-123",
                                                     "repeat": "new-pass-123"}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert verify_password("new-pass-123", db.get(models.User, user.id).password_hash)


def test_change_password_needs_10(auth_client):
    r = auth_client.post("/account/password", data={"current": PASSWORD, "new": "x" * 9, "repeat": "x" * 9})
    assert r.status_code == 422 and "at least 10 characters" in r.text
    r = auth_client.post("/account/password", data={"current": PASSWORD, "new": "vitalii", "repeat": "vitalii"})
    assert r.status_code == 422
    r = auth_client.post("/account/password", data={"current": PASSWORD, "new": "x" * 10, "repeat": "x" * 10},
                         follow_redirects=False)
    assert r.status_code == 303
