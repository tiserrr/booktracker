"""One-time links (setup, invite, reset). The secret is shown once; only its SHA-256 is stored."""
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import models

LIFETIMES = {"setup": timedelta(hours=24), "invite": timedelta(days=7), "reset": timedelta(hours=24)}


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    # SQLite gives naive datetimes back; everything is stored in UTC.
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def create_link(db: Session, kind: str, created_by: models.User | None = None, for_user: models.User | None = None,
                note: str | None = None, now: datetime | None = None) -> tuple[models.AuthLink, str]:
    if kind not in LIFETIMES:
        raise ValueError(kind)
    now = _now(now)
    if kind in ("setup", "reset"):
        # Only the newest setup link (and the newest reset link per user) works.
        q = update(models.AuthLink).where(models.AuthLink.kind == kind, models.AuthLink.used_at.is_(None),
                                          models.AuthLink.revoked_at.is_(None))
        if kind == "reset":
            q = q.where(models.AuthLink.for_user_id == for_user.id)
        db.execute(q.values(revoked_at=now))
    secret = secrets.token_urlsafe(32)
    link = models.AuthLink(kind=kind, token_hash=_hash(secret), created_by_id=created_by.id if created_by else None,
                           for_user_id=for_user.id if for_user else None, note=(note or "").strip()[:100] or None,
                           created_at=now, expires_at=now + LIFETIMES[kind])
    db.add(link)
    db.flush()
    return link, secret


def find_active(db: Session, secret: str, kinds: set[str], now: datetime | None = None) -> models.AuthLink | None:
    if not secret or len(secret) > 200:
        return None
    link = db.scalar(select(models.AuthLink).where(models.AuthLink.token_hash == _hash(secret)))
    if link is None or link.kind not in kinds or link_state(link, now) != "active":
        return None
    return link


def consume(db: Session, link: models.AuthLink, used_by: models.User, now: datetime | None = None) -> bool:
    """Atomically mark the link used. False if it was used, revoked or expired in the meantime."""
    now = _now(now)
    res = db.execute(update(models.AuthLink)
                     .where(models.AuthLink.id == link.id, models.AuthLink.used_at.is_(None),
                            models.AuthLink.revoked_at.is_(None), models.AuthLink.expires_at > now)
                     .values(used_at=now, used_by_id=used_by.id)
                     .execution_options(synchronize_session=False))
    if res.rowcount == 1:
        db.refresh(link)
        return True
    return False


def revoke(db: Session, link: models.AuthLink, now: datetime | None = None) -> None:
    if link.used_at is None and link.revoked_at is None:
        link.revoked_at = _now(now)


def link_state(link: models.AuthLink, now: datetime | None = None) -> str:
    if link.used_at is not None:
        return "used"
    if link.revoked_at is not None:
        return "revoked"
    if _aware(link.expires_at) <= _now(now):
        return "expired"
    return "active"


def link_url(base: str, link_kind: str, secret: str) -> str:
    path = "reset" if link_kind == "reset" else "join"
    return f"{base.rstrip('/')}/{path}#{secret}"
