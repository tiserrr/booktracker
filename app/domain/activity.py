"""Activity log for admin and security events. Never pass a secret or a password in here."""
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models


def log_event(db: Session, action: str, actor: models.User | None = None, target: str | None = None,
              detail: str | None = None, now: datetime | None = None) -> None:
    db.add(models.ActivityEvent(at=now or datetime.now(UTC), actor_id=actor.id if actor else None, action=action,
                                target=target[:100] if target else None, detail=detail[:200] if detail else None))


def recent_events(db: Session, limit: int = 50) -> list[models.ActivityEvent]:
    return list(db.scalars(select(models.ActivityEvent)
                           .order_by(models.ActivityEvent.at.desc(), models.ActivityEvent.id.desc()).limit(limit)))
