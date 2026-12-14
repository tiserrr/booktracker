from fastapi.testclient import TestClient

from tests.conftest import PASSWORD

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: https://covers.openlibrary.org https://books.google.com; font-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def _login(c, **headers):
    return c.post("/login", data={"username": "vitalii", "password": PASSWORD},
                  headers=headers, follow_redirects=False)


def test_post_without_origin_is_403(app, user):
    with TestClient(app) as c:
        assert _login(c).status_code == 403


def test_post_cross_origin_is_403(app, user):
    with TestClient(app) as c:
        assert _login(c, Origin="https://evil.example").status_code == 403


def test_referer_fallback_same_host_ok(app, user):
    with TestClient(app) as c:
        assert _login(c, Referer="http://testserver/login").status_code == 303


def test_referer_other_host_is_403(app, user):
    with TestClient(app) as c:
        assert _login(c, Referer="https://evil.example/x").status_code == 403


def test_authorization_without_cookie_is_exempt(app):
    with TestClient(app) as c:
        r = c.post("/api/v1/books", json={"title": "X"}, headers={"Authorization": "Bearer x"})
        assert r.status_code != 403


def test_authorization_with_cookie_is_not_exempt(app, user):
    with TestClient(app, headers={"Origin": "http://testserver"}) as c:
        _login(c)
        c.headers.pop("Origin")
        r = c.post("/api/v1/books", json={"title": "X"}, headers={"Authorization": "Bearer x"})
        assert r.status_code == 403


def test_get_needs_no_origin(app):
    with TestClient(app) as c:
        assert c.get("/login").status_code == 200


def test_security_headers_present(client):
    r = client.get("/login")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "same-origin"
    assert r.headers["content-security-policy"] == CSP


def test_login_ip_limit(client, user):
    for name in ("a1", "b2", "c3", "d4"):
        for _ in range(5):
            client.post("/login", data={"username": name, "password": "wrong-pass"})
    r = client.post("/login", data={"username": "vitalii", "password": PASSWORD}, follow_redirects=False)
    assert r.status_code == 429
