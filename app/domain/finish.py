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


def ending_retelling(read: models.Read) -> models.ReadingSession | None:
    """The log holding a finished read's last retelling: its latest log, if that's from the finish or the last page."""
    logs = ordered(read.sessions)
    if read.status != "finished" or not logs or not logs[-1].retelling_text:
        return None
    s, total = logs[-1], unit_total(read, read.book)
    at_end = total and s.progress_end is not None and s.progress_end >= total
    return s if at_end or read.finished_on in (None, s.date) else None


def needs_retelling(read: models.Read) -> bool:
    """Whether to suggest the last retelling: not once the end is logged and the latest log has one."""
    total, at, logs = unit_total(read, read.book), last_progress(read.sessions), ordered(read.sessions)
    return not (total and at is not None and at >= total and logs[-1].retelling_text)


def _check_date(read: models.Read, on: date, today: date, moving: tuple[models.ReadingSession, ...] = ()) -> None:
    if on > today:
        raise FinishError("The finish date can't be in the future")
    if read.started_on and on < read.started_on:
        raise FinishError(f"You started this book on {_day(read.started_on)}, so it can't be finished before that")
    latest = max((s.date for s in read.sessions if s.source in LOGGED_HERE and s not in moving), default=None)
    if latest and on < latest:
        raise FinishError(f"You logged reading on {_day(latest)}, so the book can't be finished before that")


def _log_ending(read: models.Read, on: date, last: float | None,
                log: models.ReadingSession | None = None) -> models.ReadingSession | None:
    """Log from the last saved progress to the end of the book, on `log` if given, unless that's already logged.

    Returns the log that now ends the book, or None if nothing was logged.
    """
    end = unit_total(read, read.book) or last
    if end is None:
        return None
    at = last_progress(read.sessions)
    if at is not None and at >= end:
        return None
    if log is None:
        log = models.ReadingSession(user_id=read.user_id, date=on, source="app")
        read.sessions.append(log)
    log.progress_end = end
    return log


def _add_retelling(read: models.Read, on: date, text: str, log: models.ReadingSession | None) -> None:
    """Put the last retelling on the log just made, else on that day's latest log if it has none, else on its own."""
    if log is None:
        logs = ordered(read.sessions)
        latest = logs[-1] if logs else None
        if (latest is not None and latest.source in LOGGED_HERE and latest.date == on
                and latest.progress_end is not None and not latest.retelling_text):
            log = latest
        else:
            log = models.ReadingSession(user_id=read.user_id, date=on, source="app")
            read.sessions.append(log)
    log.retelling_text, log.retelling_source = text, "typed"


def finish_read(db: Session, user: models.User, read_id: int, on: date, today: date,
                rating: float | None = None, last: float | None = None,
                retelling: str | None = None) -> models.Read:
    """`last` is where the book ends, used only when its length is unknown. `retelling` covers the last pages."""
    read = get_owned(db, models.Read, read_id, user)
    if read.status not in ("reading", "paused"):
        raise InvalidTransition(f"Can't finish a {read.status} read")
    _check_date(read, on, today)
    read.rating = valid_rating(rating)
    log = _log_ending(read, on, last)
    if retelling and retelling.strip():
        _add_retelling(read, on, retelling.strip(), log)
    read.status, read.finished_on = "finished", on
    db.commit()
    return read


def _edit_retelling(read: models.Read, on: date, text: str, log: models.ReadingSession | None,
                    new: models.ReadingSession | None) -> None:
    """Change, add or (when text is empty) remove the last retelling.

    log: the one that holds it now, if any. new: the final log just made, if any, where a first retelling goes.
    """
    text = text.strip()
    if log is None:
        if text:
            _add_retelling(read, on, text, new)
    elif text.splitlines() == log.retelling_text.strip().splitlines():
        pass  # unchanged (browsers send their own line endings), so it keeps its source
    elif text:
        log.retelling_text, log.retelling_source = text, "typed"
    elif log.progress_end is None and log.duration_seconds is None:
        read.sessions.remove(log)  # it held nothing else
    else:
        log.retelling_text = log.retelling_source = None


def edit_finish(db: Session, user: models.User, read_id: int, on: date | None, today: date,
                rating: float | None = None, last: float | None = None, retelling: str | None = None) -> models.Read:
    """Correct any answer given when finishing. None leaves the rating or retelling as it is; "" removes the retelling.

    On a new date the final log and last retelling move along, and a final log that was never made is added.
    The date is only checked when it changes, so an old one never blocks another correction.
    """
    read = get_owned(db, models.Read, read_id, user)
    if read.status != "finished":
        raise InvalidTransition(f"Can't edit the finish of a {read.status} read")
    final, told = _final_log(read), ending_retelling(read)
    # A retelling without a page, written here for the finish, belongs to the finish date.
    own = told if (told is not None and told.source == "app" and told.progress_end is None
                   and told.date == read.finished_on) else None
    moved = on is not None and on != read.finished_on
    if moved:
        moving = tuple(s for s in (final, own) if s is not None)
        _check_date(read, on, today, moving=moving)
        for s in moving:
            s.date = on
    if rating is not None:
        read.rating = valid_rating(rating)
    log = None
    # An imported read with no progress keeps its estimated page stats, which a log would replace.
    has_progress = read.source == "app" or last_progress(read.sessions) is not None
    if on is not None and final is None and has_progress and (moved or last is not None):
        log = _log_ending(read, on, last, own)
    if retelling is not None:
        _edit_retelling(read, on or today, retelling, told, log)
    read.finished_on = on
    db.commit()
    return read
