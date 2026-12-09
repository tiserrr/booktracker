import re

from sqlalchemy import func, select

from app import models
from app.domain import links


def _count(db, model, *where):
    db.expire_all()
    return db.scalar(select(func.count(model.id)).where(*where))


def _secret(html: str, path: str) -> str:
    m = re.search(rf"/{path}#([A-Za-z0-9_\-]+)", html)
    assert m, f"no /{path}# link in page"
    return m.group(1)


def test_admin_404_logged_out(client):
    r = client.get("/admin", follow_redirects=False)
    assert r.status_code == 404


def test_admin_404_normal_user(auth_client):
    assert auth_client.get("/admin").status_code == 404


def test_normal_user_cannot_post_admin(auth_client, db, user):
    assert auth_client.post("/admin/invites", data={"note": "x"}).status_code == 404
    assert auth_client.post(f"/admin/users/{user.id}/reset-link").status_code == 404
    assert _count(db, models.AuthLink) == 0


def test_admin_page_lists_users(admin_client, user):
    r = admin_client.get("/admin")
    assert r.status_code == 200
    assert "vitalii" in r.text and "boss" in r.text


def test_admin_creates_invite_shown_once(admin_client, db):
    r = admin_client.post("/admin/invites", data={"note": "for Anna"})
    assert r.status_code == 200
    secret = _secret(r.text, "join")
    assert links.find_active(db, secret, {"invite"}) is not None
    again = admin_client.get("/admin").text
    assert secret not in again and "for Anna" in again
    assert _count(db, models.ActivityEvent, models.ActivityEvent.action == "invite_created") == 1


def test_admin_note_is_capped(admin_client, db):
    admin_client.post("/admin/invites", data={"note": "n" * 300})
    db.expire_all()
    assert len(db.scalar(select(models.AuthLink.note))) == 100


def test_admin_revokes_invite(admin_client, db):
    secret = _secret(admin_client.post("/admin/invites", data={"note": ""}).text, "join")
    link_id = db.scalar(select(models.AuthLink.id))
    r = admin_client.post(f"/admin/invites/{link_id}/revoke", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    assert links.find_active(db, secret, {"invite"}) is None
    assert "revoked" in admin_client.get("/admin").text.lower()


def test_admin_cannot_revoke_reset_link_as_invite(admin_client, db, user):
    admin_client.post(f"/admin/users/{user.id}/reset-link")
    link_id = db.scalar(select(models.AuthLink.id))
    assert admin_client.post(f"/admin/invites/{link_id}/revoke").status_code == 404


def test_admin_reset_link(admin_client, db, user):
    r = admin_client.post(f"/admin/users/{user.id}/reset-link")
    assert r.status_code == 200
    secret = _secret(r.text, "reset")
    assert links.find_active(db, secret, {"reset"}).for_user_id == user.id
    assert _count(db, models.ActivityEvent, models.ActivityEvent.action == "reset_link_created") == 1


def test_admin_reset_link_unknown_user(admin_client):
    assert admin_client.post("/admin/users/9999/reset-link").status_code == 404


def test_admin_sees_events_without_secrets(admin_client, db):
    secret = _secret(admin_client.post("/admin/invites", data={"note": "x"}).text, "join")
    page = admin_client.get("/admin").text
    assert "invite_created" in page or "Invite created" in page
    assert secret not in page


def test_account_shows_admin_link_only_to_admin(auth_client, admin_client):
    assert 'href="/admin"' not in auth_client.get("/account/preferences").text
    assert 'href="/admin"' in admin_client.get("/account/preferences").text


def test_admin_wrong_method_is_404_not_405(client, auth_client, admin_client):
    for c in (client, auth_client, admin_client):
        assert c.post("/admin").status_code == 404
        assert c.get("/admin/invites").status_code == 404
        assert c.get("/admin/users/1/reset-link").status_code == 404
