"""Reading timer stored on the server. started_at is the original start; accumulated_seconds is total paused time."""
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app import models
from app.domain.ownership import get_owned

FORGOTTEN_AFTER = timedelta(hours=3)


class TimerConflict(Exception):
    def __init__(self, read_id: int):
        super().__init__(f"A timer is already running for read {read_id}")
        self.read_id = read_id


class NoTimer(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def aware(d: datetime | None) -> datetime | None:
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def get_timer(db: Session, user: models.User) -> models.Timer | None:
    return db.get(models.Timer, user.id)


def _require(db: Session, user: models.User) -> models.Timer:
    tm = get_timer(db, user)
    if tm is None:
        raise NoTimer("No timer is running")
    return tm


def start_timer(db: Session, user: models.User, read_id: int, now: datetime) -> models.Timer:
    existing = get_timer(db, user)
    if existing is not None:
        raise TimerConflict(existing.read_id)
    read = get_owned(db, models.Read, read_id, user)
    tm = models.Timer(user_id=user.id, read_id=read.id, started_at=now, paused_at=None, accumulated_seconds=0)
    db.add(tm)
    db.commit()
    return tm


def pause_timer(db: Session, user: models.User, now: datetime) -> models.Timer:
    tm = _require(db, user)
    if tm.paused_at is None:
        tm.paused_at = now
        db.commit()
    return tm


def resume_timer(db: Session, user: models.User, now: datetime) -> models.Timer:
    tm = _require(db, user)
    if tm.paused_at is not None:
        tm.accumulated_seconds += int((now - aware(tm.paused_at)).total_seconds())
        tm.paused_at = None
        db.commit()
    return tm


def elapsed_seconds(tm: models.Timer, now: datetime) -> int:
    end = aware(tm.paused_at) or now
    return max(0, int((end - aware(tm.started_at)).total_seconds()) - tm.accumulated_seconds)


def stop_timer(db: Session, user: models.User, now: datetime) -> tuple[int, int]:
    tm = _require(db, user)
    result = (tm.read_id, elapsed_seconds(tm, now))
    db.delete(tm)
    db.commit()
    return result


def discard_timer(db: Session, user: models.User) -> None:
    tm = get_timer(db, user)
    if tm is not None:
        db.delete(tm)
        db.commit()


def is_forgotten(tm: models.Timer, now: datetime) -> bool:
    return elapsed_seconds(tm, now) > FORGOTTEN_AFTER.total_seconds()
