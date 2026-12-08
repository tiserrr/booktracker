import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.domain.ownership import get_owned
from app.domain.preferences import get_prefs, user_today


class EmptySession(ValueError):
    pass


class SessionIn(BaseModel):
    read_id: int
    date: dt.date | None = None
    progress_end: float | None = Field(default=None, ge=0, le=1_000_000, allow_inf_nan=False)
    duration_seconds: int | None = Field(default=None, ge=0, le=7 * 24 * 3600)
    retelling_text: str | None = None
    retelling_source: Literal["voice", "typed"] | None = None

    @field_validator("retelling_text")
    @classmethod
    def _blank(cls, v):
        return v.strip() or None if isinstance(v, str) else v


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def _warnings(read: models.Read, data: SessionIn) -> list[str]:
    v, book = data.progress_end, read.book
    if v is None:
        return []
    if read.progress_unit == "pages" and book.total_pages and v > book.total_pages:
        return [f"Page {_fmt(v)} is past the book's {book.total_pages} pages"]
    if read.progress_unit == "percent" and v > 100:
        return [f"{_fmt(v)}% is past the end of the book"]
    if read.progress_unit == "minutes" and book.total_minutes and v > book.total_minutes:
        return [f"{_fmt(v)} minutes is past the book's length"]
    return []


def _apply(db: Session, user: models.User, s: models.ReadingSession, data: SessionIn) -> list[str]:
    if data.progress_end is None and data.retelling_text is None and data.duration_seconds is None:
        raise EmptySession("Add a page, a retelling or a reading time")
    read = get_owned(db, models.Read, data.read_id, user)
    s.read_id = read.id
    s.date = data.date or user_today(get_prefs(db, user))
    s.progress_end = data.progress_end
    s.duration_seconds = data.duration_seconds
    s.retelling_text = data.retelling_text
    s.retelling_source = (data.retelling_source or "typed") if data.retelling_text else None
    return _warnings(read, data)


def create_session(db: Session, user: models.User, data: SessionIn) -> tuple[models.ReadingSession, list[str]]:
    s = models.ReadingSession(user_id=user.id, source="app")
    warnings = _apply(db, user, s, data)
    db.add(s)
    db.commit()
    return s, warnings


def update_session(db: Session, user: models.User, session_id: int,
                   data: SessionIn) -> tuple[models.ReadingSession, list[str]]:
    s = get_owned(db, models.ReadingSession, session_id, user)
    warnings = _apply(db, user, s, data)
    db.commit()
    return s, warnings


class SessionPatch(BaseModel):
    """Partial update: only the fields the client sends change."""
    read_id: int | None = None
    date: dt.date | None = None
    progress_end: float | None = Field(default=None, ge=0, le=1_000_000, allow_inf_nan=False)
    duration_seconds: int | None = Field(default=None, ge=0, le=7 * 24 * 3600)
    retelling_text: str | None = None
    retelling_source: Literal["voice", "typed"] | None = None


def patch_session(db: Session, user: models.User, session_id: int,
                  patch: SessionPatch) -> tuple[models.ReadingSession, list[str]]:
    s = get_owned(db, models.ReadingSession, session_id, user)
    old_text, old_source = s.retelling_text, s.retelling_source
    merged = {"read_id": s.read_id, "date": s.date, "progress_end": s.progress_end,
              "duration_seconds": s.duration_seconds, "retelling_text": s.retelling_text}
    merged.update(patch.model_dump(exclude_unset=True))
    data = SessionIn(**merged)
    warnings = _apply(db, user, s, data)
    if s.retelling_text == old_text and "retelling_source" not in patch.model_fields_set:
        s.retelling_source = old_source  # unchanged text keeps where it came from (voice, typed, imported)
    db.commit()
    return s, warnings


def delete_session(db: Session, user: models.User, session_id: int) -> None:
    db.delete(get_owned(db, models.ReadingSession, session_id, user))
    db.commit()


def list_sessions(db: Session, user: models.User, read_id: int) -> list[models.ReadingSession]:
    read = get_owned(db, models.Read, read_id, user)
    return list(db.scalars(select(models.ReadingSession).where(models.ReadingSession.read_id == read.id)
                           .order_by(models.ReadingSession.date.desc(), models.ReadingSession.id.desc())))


def session_out(s: models.ReadingSession) -> dict:
    return {
        "id": s.id, "read_id": s.read_id, "date": s.date, "progress_end": s.progress_end,
        "duration_seconds": s.duration_seconds, "retelling_text": s.retelling_text,
        "retelling_source": s.retelling_source, "source": s.source,
    }
