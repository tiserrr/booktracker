from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app import models
from app.domain import links
from app.domain.accounts import register_user

BAD = "This link doesn&#39;t work. Ask the person who sent it for a new one."


def _link(db, kind="invite", **kw):
    link, secret = links.create_link(db, kind, **kw)
    db.commit()
    return link, secret


def _form(secret, username="anna", password="long-enough-pw", **extra):
    data = {"secret": secret, "username": username, "display_name": "Anna", "password": password,
            "repeat": password, "timezone": "Europe/Kyiv", "website": ""}
    data.update(extra)
    return data


def _users(db):
    db.expire_all()
    return db.scalar(select(func.count(models.User.id)))


def _events(db, action):
    db.expire_all()
    return db.scalar(select(func.count(models.ActivityEvent.id)).where(models.ActivityEvent.action == action))


def test_check_valid_invite(client, db):
    _, secret = _link(db)
    r = client.post("/join/check", data={"secret": secret})
    assert r.status_code == 200 and r.json() == {"ok": True, "kind": "invite"}


def test_check_bad_secret_404(client):
    r = client.post("/join/check", data={"secret": "nope"})
    assert r.status_code == 404 and r.json() == {"ok": False}


def test_signup_with_invite_logs_in(client, db):
    link, secret = _link(db)
    r = client.post("/join", data=_form(secret, username=" Anna "), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert client.get("/").status_code == 200
    db.expire_all()
    user = db.scalar(select(models.User).where(models.User.username == "anna"))
    assert user.is_admin is False and user.display_name == "Anna"
    assert db.get(models.UserPreferences, user.id).timezone == "Europe/Kyiv"
    assert links.link_state(db.get(models.AuthLink, link.id)) == "used"
    assert _events(db, "invite_used") == 1


def test_signup_with_setup_makes_admin(client, db):
    _, secret = _link(db, "setup")
    assert client.post("/join", data=_form(secret), follow_redirects=False).status_code == 303
    db.expire_all()
    assert db.scalar(select(models.User).where(models.User.username == "anna")).is_admin is True
    assert _events(db, "setup_used") == 1


def test_setup_link_dead_once_admin_exists(client, db):
    _, secret = _link(db, "setup")
    register_user(db, "boss", "Boss", "long-enough-pw", "UTC", is_admin=True)
    db.commit()
    assert client.post("/join/check", data={"secret": secret}).status_code == 404
    r = client.post("/join", data=_form(secret))
    assert r.status_code == 404 and BAD in r.text
    assert _users(db) == 1


def test_invite_used_twice(client, db):
    _, secret = _link(db)
    assert client.post("/join", data=_form(secret), follow_redirects=False).status_code == 303
    before = _users(db)
    r = client.post("/join", data=_form(secret, username="other"), follow_redirects=False)
    assert r.status_code == 404 and BAD in r.text
    assert _users(db) == before


def test_expired_invite(client, db):
    _, secret = _link(db, now=datetime.now(UTC) - timedelta(days=8))
    r = client.post("/join", data=_form(secret))
    assert r.status_code == 404 and BAD in r.text
    assert _users(db) == 0


def test_trap_field_rejects(client, db):
    _, secret = _link(db)
    r = client.post("/join", data=_form(secret, website="http://spam.example"))
    assert r.status_code == 404 and BAD in r.text
    assert _users(db) == 0


def test_form_errors_not_counted(client, db):
    _, secret = _link(db)
    for _ in range(12):
        r = client.post("/join", data=_form(secret, password="short"))
        assert r.status_code == 400 and "at least 10 characters" in r.text
    assert client.post("/join", data=_form(secret), follow_redirects=False).status_code == 303


def test_form_error_keeps_values_not_secret(client, db):
    _, secret = _link(db)
    r = client.post("/join", data=_form(secret, username="anna", repeat="different-pw"))
    assert r.status_code == 400 and "don&#39;t match" in r.text
    assert 'value="anna"' in r.text and secret not in r.text


def test_taken_username(client, db, user):
    _, secret = _link(db)
    r = client.post("/join", data=_form(secret, username="Vitalii"))
    assert r.status_code == 400 and "That username is taken." in r.text


def test_bad_links_block_ip_and_log_once(client, db):
    _, secret = _link(db)
    for _ in range(10):
        client.post("/join/check", data={"secret": "wrong"})
    assert client.post("/join/check", data={"secret": secret}).status_code == 404
    assert client.post("/join", data=_form(secret)).status_code == 404
    client.post("/join/check", data={"secret": "wrong"})
    assert _events(db, "ip_blocked") == 1
    assert _users(db) == 0


def test_signup_limit_per_ip(client, db):
    for i in range(5):
        _, secret = _link(db)
        r = client.post("/join", data=_form(secret, username=f"user{i}"), follow_redirects=False)
        assert r.status_code == 303
        client.cookies.clear()
    _, secret = _link(db)
    r = client.post("/join", data=_form(secret, username="user6"))
    assert r.status_code == 429 and "Too many sign-ups from this network" in r.text


def test_join_referrer_policy_keeps_origin(client):
    # no-referrer would make browsers send "Origin: null" on the form POST, which the Origin check rejects.
    # The secret is in the fragment, which never goes into a Referer anyway.
    r = client.get("/join")
    assert r.status_code == 200 and r.headers["referrer-policy"] == "same-origin"


def test_origin_null_is_rejected(app, db):
    from fastapi.testclient import TestClient
    _, secret = _link(db)
    with TestClient(app, headers={"Origin": "null"}) as c:
        assert c.post("/join", data=_form(secret)).status_code == 403


def test_secret_never_in_html(client, db):
    _, secret = _link(db)
    assert secret not in client.get("/join").text


# ---- reset links ----

def _reset_form(secret, password="brand-new-pass", **extra):
    data = {"secret": secret, "password": password, "repeat": password, "website": ""}
    data.update(extra)
    return data


def test_reset_check_shows_username(client, db, user):
    _, secret = _link(db, "reset", for_user=user)
    r = client.post("/reset/check", data={"secret": secret})
    assert r.status_code == 200 and r.json() == {"ok": True, "kind": "reset", "username": "vitalii"}


def test_reset_sets_password_and_logs_in(client, db, user):
    from app.auth import verify_password
    _, secret = _link(db, "reset", for_user=user)
    r = client.post("/reset", data=_reset_form(secret), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert client.get("/").status_code == 200
    db.expire_all()
    assert verify_password("brand-new-pass", db.get(models.User, user.id).password_hash)
    assert _events(db, "reset_used") == 1


def test_reset_signs_out_other_devices(app, db, user):
    from fastapi.testclient import TestClient

    from tests.conftest import ORIGIN, login
    with TestClient(app, headers=ORIGIN) as old_device, TestClient(app, headers=ORIGIN) as c:
        login(old_device)
        assert old_device.get("/", follow_redirects=False).status_code == 200
        _, secret = _link(db, "reset", for_user=user)
        assert c.post("/reset", data=_reset_form(secret), follow_redirects=False).status_code == 303
        r = old_device.get("/", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_reset_link_single_use(client, db, user):
    _, secret = _link(db, "reset", for_user=user)
    assert client.post("/reset", data=_reset_form(secret), follow_redirects=False).status_code == 303
    r = client.post("/reset", data=_reset_form(secret, password="another-pass-9"))
    assert r.status_code == 404 and BAD in r.text


def test_reset_rules_and_trap(client, db, user):
    _, secret = _link(db, "reset", for_user=user)
    r = client.post("/reset", data=_reset_form(secret, password="short"))
    assert r.status_code == 400 and "at least 10 characters" in r.text and secret not in r.text
    r = client.post("/reset", data=_reset_form(secret, repeat="something-else"))
    assert r.status_code == 400
    r = client.post("/reset", data=_reset_form(secret, website="x"))
    assert r.status_code == 404 and BAD in r.text


def test_invite_secret_rejected_on_reset(client, db):
    _, secret = _link(db)
    assert client.post("/reset/check", data={"secret": secret}).status_code == 404
    assert client.post("/reset", data=_reset_form(secret)).status_code == 404


def test_reset_secret_rejected_on_join(client, db, user):
    _, secret = _link(db, "reset", for_user=user)
    assert client.post("/join/check", data={"secret": secret}).status_code == 404


def test_blocked_ip_does_not_grow_limiter(client, app):
    for _ in range(60):
        client.post("/join/check", data={"secret": "wrong"})
    limiter = app.state.link_limiter
    assert sum(len(q) for q in limiter._fails.values()) == 10


def test_limiter_lookup_does_not_store_unknown_keys():
    from app.auth import RateLimiter
    limiter = RateLimiter(10, 900)
    assert limiter.blocked("203.0.113.9") is False
    assert "203.0.113.9" not in limiter._fails


def test_username_field_accepts_trailing_space_in_browser(client):
    # iOS adds a space after an autocomplete word; the server strips it, so the browser must not refuse it.
    assert "pattern=" not in client.get("/join").text
