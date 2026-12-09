import hashlib
from datetime import UTC, datetime, timedelta

from app import models
from app.domain.activity import log_event, recent_events
from app.domain.links import consume, create_link, find_active, link_state, link_url, revoke

T0 = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def test_secret_not_stored(db, user):
    link, secret = create_link(db, "invite", created_by=user, note="for Anna", now=T0)
    db.commit()
    assert link.token_hash == hashlib.sha256(secret.encode()).hexdigest()
    row = db.get(models.AuthLink, link.id)
    assert secret not in {str(v) for v in vars(row).values()}
    assert len(secret) >= 40


def test_expiry_boundary(db, user):
    link, secret = create_link(db, "invite", created_by=user, now=T0)
    db.commit()
    db.expire_all()
    edge = T0 + timedelta(days=7)
    assert find_active(db, secret, {"invite"}, now=edge - timedelta(seconds=1)) is not None
    assert find_active(db, secret, {"invite"}, now=edge + timedelta(seconds=1)) is None
    assert link_state(db.get(models.AuthLink, link.id), now=edge + timedelta(seconds=1)) == "expired"


def test_lifetimes(db, user):
    for kind, life in (("setup", timedelta(hours=24)), ("reset", timedelta(hours=24))):
        link, _ = create_link(db, kind, for_user=user if kind == "reset" else None, now=T0)
        db.commit()
        db.expire_all()
        assert link.expires_at.replace(tzinfo=UTC) - T0 == life


def test_consume_once(db, user, other_user):
    link, secret = create_link(db, "invite", created_by=user, now=T0)
    db.commit()
    assert consume(db, link, other_user, now=T0) is True
    assert consume(db, link, other_user, now=T0) is False
    db.commit()
    assert find_active(db, secret, {"invite"}, now=T0) is None
    assert link_state(link, now=T0) == "used"


def test_consume_refuses_expired(db, user, other_user):
    link, _ = create_link(db, "invite", created_by=user, now=T0)
    db.commit()
    assert consume(db, link, other_user, now=T0 + timedelta(days=8)) is False


def test_revoked_not_found(db, user):
    link, secret = create_link(db, "invite", created_by=user, now=T0)
    revoke(db, link, now=T0)
    db.commit()
    assert find_active(db, secret, {"invite"}, now=T0) is None
    assert link_state(link, now=T0) == "revoked"


def test_kind_filter(db, user):
    _, secret = create_link(db, "reset", for_user=user, now=T0)
    db.commit()
    assert find_active(db, secret, {"setup", "invite"}, now=T0) is None
    assert find_active(db, secret, {"reset"}, now=T0) is not None


def test_unknown_secret(db):
    assert find_active(db, "nope", {"invite"}, now=T0) is None
    assert find_active(db, "", {"invite"}, now=T0) is None


def test_new_reset_revokes_older(db, user):
    _, old = create_link(db, "reset", for_user=user, now=T0)
    _, new = create_link(db, "reset", for_user=user, now=T0)
    db.commit()
    assert find_active(db, old, {"reset"}, now=T0) is None
    assert find_active(db, new, {"reset"}, now=T0) is not None


def test_new_setup_revokes_older(db):
    _, old = create_link(db, "setup", now=T0)
    _, new = create_link(db, "setup", now=T0)
    db.commit()
    assert find_active(db, old, {"setup"}, now=T0) is None
    assert find_active(db, new, {"setup"}, now=T0) is not None


def test_link_url():
    assert link_url("https://b.example/", "invite", "s3") == "https://b.example/join#s3"
    assert link_url("https://b.example", "setup", "s3") == "https://b.example/join#s3"
    assert link_url("https://b.example", "reset", "s3") == "https://b.example/reset#s3"


def test_log_event_recent(db, user):
    for i in range(3):
        log_event(db, f"a{i}", actor=user, target=str(i), now=T0 + timedelta(minutes=i))
    db.commit()
    events = recent_events(db, limit=2)
    assert [e.action for e in events] == ["a2", "a1"]
    assert events[0].actor_id == user.id
