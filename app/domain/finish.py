"""Finishing a book on the day it was finished, with a log for its last pages."""
from datetime import date

from sqlalchemy.orm import Session

from app import models
from app.domain.library import InvalidTransition, valid_rating
from app.domain.ownership import get_owned
from app.domain.progress import last_progress, ordered, unit_total

# Imported sessions carry made-up dates (the read's finish date), so they say nothing about when reading happened.
LOGGED_HERE = ("app", "backfill")


class FinishError(ValueError):
    pass


def _day(d: date) -> str:
    return f"{d.day} {d:%b}"


def _final_log(read: models.Read) -> models.ReadingSession | None:
    """The log that ended a finished read: its last progress, dated the finish date, reaching the end if that's known."""
    logs = [s for s in ordered(read.sessions) if s.progress_end is not None]
    if read.status != "finished" or not logs:
        return None
    last, total = logs[-1], unit_total(read, read.book)
    if last.source not in LOGGED_HERE or last.date != read.finished_on or (total and last.progress_end < total):
        return None
    return last


def needs_last(read: models.Read) -> bool:
    """Whether to ask where the book ends: its length is unknown and no final log says so."""
    return unit_total(read, read.book) is None and _final_log(read) is None


def _check_date(read: models.Read, on: date, today: date, moving: models.ReadingSession | None = None) -> None:
    if on > today:
        raise FinishError("The finish date can't be in the future")
    if read.started_on and on < read.started_on:
        raise FinishError(f"You started this book on {_day(read.started_on)}, so it can't be finished before that")
    latest = max((s.date for s in read.sessions if s.source in LOGGED_HERE and s is not moving), default=None)
    if latest and on < latest:
        raise FinishError(f"You logged reading on {_day(latest)}, so the book can't be finished before that")


def _log_ending(read: models.Read, on: date, last: float | None) -> None:
    """Log from the last saved progress to the end of the book, unless that's already logged."""
    end = unit_total(read, read.book) or last
    if end is None:
        return
    at = last_progress(read.sessions)
    if at is None or at < end:
        read.sessions.append(models.ReadingSession(user_id=read.user_id, date=on, progress_end=end, source="app"))


def finish_read(db: Session, user: models.User, read_id: int, on: date, today: date,
                rating: float | None = None, last: float | None = None) -> models.Read:
    """`last` is where the book ends, used only when its length is unknown."""
    read = get_owned(db, models.Read, read_id, user)
    if read.status not in ("reading", "paused"):
        raise InvalidTransition(f"Can't finish a {read.status} read")
    _check_date(read, on, today)
    read.rating = valid_rating(rating)
    _log_ending(read, on, last)
    read.status, read.finished_on = "finished", on
    db.commit()
    return read


def change_finish_date(db: Session, user: models.User, read_id: int, on: date, today: date,
                       last: float | None = None) -> models.Read:
    """Correct a finish date. The final log moves with it, or is added if it was never made."""
    read = get_owned(db, models.Read, read_id, user)
    if read.status != "finished":
        raise InvalidTransition(f"Can't change the finish date of a {read.status} read")
    final = _final_log(read)
    _check_date(read, on, today, moving=final)
    if final is not None:
        final.date = on
    elif read.source == "app" or last_progress(read.sessions) is not None:
        # An imported read with no progress keeps its estimated page stats, which a log would replace.
        _log_ending(read, on, last)
    read.finished_on = on
    db.commit()
    return read
