import math
from datetime import date, timedelta

from app import models

PACE_WINDOW_DAYS = 14


def ordered(sessions: list[models.ReadingSession]) -> list[models.ReadingSession]:
    return sorted(sessions, key=lambda s: (s.date, s.created_at, s.id))


def session_deltas(read: models.Read, sessions: list[models.ReadingSession]) -> dict[int, float | None]:
    """Progress made in each session, in the read's own unit. Going backwards counts as 0."""
    prev = read.start_value or 0
    out: dict[int, float | None] = {}
    for s in ordered(sessions):
        if s.progress_end is None:
            out[s.id] = None
            continue
        out[s.id] = max(0.0, s.progress_end - prev)
        prev = s.progress_end
    return out


def to_pages(delta: float, unit: str, book: models.Book) -> float | None:
    if unit == "pages":
        return delta
    if unit == "percent":
        return delta / 100 * book.total_pages if book.total_pages else None
    if unit == "minutes":
        if book.total_pages and book.total_minutes:
            return delta / book.total_minutes * book.total_pages
        return None
    return None


def unit_total(read: models.Read, book: models.Book) -> float | None:
    return {"pages": book.total_pages, "percent": 100, "minutes": book.total_minutes}.get(read.progress_unit)


def last_progress(sessions: list[models.ReadingSession]) -> float | None:
    values = [s.progress_end for s in ordered(sessions) if s.progress_end is not None]
    return values[-1] if values else None


def progress_fraction(read: models.Read, sessions: list[models.ReadingSession], book: models.Book) -> float | None:
    total = unit_total(read, book)
    last = last_progress(sessions)
    if not total or last is None:
        return None
    return min(1.0, max(0.0, last / total))


def pace_and_eta(read: models.Read, sessions: list[models.ReadingSession], book: models.Book,
                 today: date) -> tuple[float | None, date | None]:
    """Units per day over this read's sessions in the last 14 days, and the projected finish date."""
    total = unit_total(read, book)
    since = today - timedelta(days=PACE_WINDOW_DAYS)
    window = [s for s in ordered(sessions) if s.progress_end is not None and since <= s.date <= today]
    if not total or len(window) < 2:
        return None, None
    first, last = window[0], window[-1]
    days = (last.date - first.date).days
    if days <= 0:
        return None, None
    pace = (last.progress_end - first.progress_end) / days
    if pace <= 0:
        return None, None
    remaining = total - last.progress_end
    if remaining <= 0:
        return pace, today
    return pace, today + timedelta(days=math.ceil(remaining / pace))
