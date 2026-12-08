import sqlalchemy as sa

from app import cli, models
from tests.conftest import PASSWORD


def _post_login(client, password=PASSWORD, username="vitalii"):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=False)


def test_login_sets_90_day_cookie(client, user):
    r = _post_login(client)
    assert r.status_code == 303
    assert r.cookies.get("bt_session")
    sc = r.headers["set-cookie"]
    assert "Max-Age=7776000" in sc and "HttpOnly" in sc


def test_login_redirects_to_safe_next(client, user):
    r = client.post("/login", data={"username": "vitalii", "password": PASSWORD, "next": "/library"},
                    follow_redirects=False)
    assert r.headers["location"] == "/library"
    r = client.post("/login", data={"username": "vitalii", "password": PASSWORD, "next": "//evil.com"},
                    follow_redirects=False)
    assert r.headers["location"] == "/"


def test_wrong_password_rejected(client, user):
    r = _post_login(client, password="nope")
    assert r.status_code == 200
    assert "Wrong username or password" in r.text
    assert "bt_session" not in r.headers.get("set-cookie", "")


def test_rate_limit_after_5_failures(client, user):
    for _ in range(5):
        assert _post_login(client, password="nope").status_code == 200
    assert _post_login(client).status_code == 429


def test_pages_redirect_to_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/"


def test_api_requires_auth(client):
    assert client.get("/api/v1/books").status_code == 401


def test_tampered_cookie_rejected(client, user):
    client.cookies.set("bt_session", "1.forged.sig")
    assert client.get("/api/v1/books").status_code == 401


def test_logout_clears_cookie(auth_client):
    assert auth_client.get("/api/v1/books").status_code == 200
    r = auth_client.post("/logout", follow_redirects=False)
    assert r.status_code == 303
    assert auth_client.get("/api/v1/books").status_code == 401


def test_create_user_cli_sets_prefs(settings, db, monkeypatch):
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "secret-pass-1")
    monkeypatch.setenv("BT_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("BT_SECRET_KEY", "x")
    assert cli.main(["create-user", "anna", "--display-name", "Anna", "--retellings"]) == 0
    assert cli.main(["create-user", "bob", "--display-name", "Bob"]) == 0
    db.expire_all()
    prefs = {u.username: db.get(models.UserPreferences, u.id) for u in db.scalars(sa.select(models.User))}
    assert prefs["anna"].retellings_enabled is True
    assert prefs["bob"].retellings_enabled is False
    assert prefs["bob"].timezone == "Europe/Warsaw" and prefs["bob"].track_reading_time is False


def test_cli_rejects_mismatched_passwords(settings, monkeypatch):
    answers = iter(["one-password", "two-password"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    monkeypatch.setenv("BT_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("BT_SECRET_KEY", "x")
    assert cli.main(["create-user", "carl", "--display-name", "Carl"]) == 1
