"""Reading statistics. Every function is pure over a StatsData snapshot.

`year=None` means all time; month-based lists need a concrete year.
"""
import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.domain.preferences import get_prefs
from app.domain.progress import (
    last_progress,
    ordered,
    pace_and_eta,
    progress_fraction,
    session_deltas,
    to_pages,
)

SPEED_MIN, SPEED_MAX, SPEED_MIN_ENTRIES = 5, 150, 3


@dataclass
class StatsData:
    books: dict[int, models.Book]
    reads: list[models.Read]
    sessions: dict[int, list[models.ReadingSession]]  # by read_id
    prefs: models.UserPreferences
    series: dict[int, models.Series]

    def book(self, read: models.Read) -> models.Book:
        return self.books[read.book_id]

    def all_sessions(self):
        for r in self.reads:
            for s in self.sessions.get(r.id, []):
                yield r, s


def load_stats_data(db: Session, user: models.User) -> StatsData:
    books = {b.id: b for b in db.scalars(select(models.Book).where(models.Book.user_id == user.id))}
    reads = list(db.scalars(select(models.Read).where(models.Read.user_id == user.id)))
    by_read: dict[int, list[models.ReadingSession]] = defaultdict(list)
    for s in db.scalars(select(models.ReadingSession).where(models.ReadingSession.user_id == user.id)):
        by_read[s.read_id].append(s)
    series = {s.id: s for s in db.scalars(select(models.Series).where(models.Series.user_id == user.id))}
    return StatsData(books, reads, dict(by_read), get_prefs(db, user), series)


def _in(d: date | None, year: int | None) -> bool:
    return d is not None and (year is None or d.year == year)


def month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _finished(d: StatsData, year: int | None) -> list[models.Read]:
    return [r for r in d.reads if r.status == "finished" and _in(r.finished_on, year)]


def _has_progress(d: StatsData, read: models.Read) -> bool:
    return any(s.progress_end is not None for s in d.sessions.get(read.id, []))


def _catch_up(read: models.Read, sessions: list[models.ReadingSession]) -> models.ReadingSession | None:
    """The log that covers reading done before it, so its pages were not all read that day.

    That is the first log of an imported read continued here (the import doesn't say where the reader was), or the
    only log of a read, made when it was marked as finished.
    """
    logs = [s for s in ordered(sessions) if s.progress_end is not None]
    if not logs or read.start_value:
        return None
    first = logs[0]
    if read.source != "app":
        return next((s for s in logs if s.progress_end > 0), None)  # "page 0" covers no reading
    if (read.status == "finished" and len(logs) == 1 and first.date == read.finished_on
            and read.started_on and read.started_on < first.date):
        return first
    return None


# --- 1. books per month -------------------------------------------------------

@dataclass
class MonthBooks:
    month: int
    fiction: int = 0
    nonfiction: int = 0


def books_per_month(d: StatsData, year: int) -> list[MonthBooks]:
    out = [MonthBooks(m) for m in range(1, 13)]
    for r in _finished(d, year):
        mb = out[r.finished_on.month - 1]
        if d.book(r).kind == "nonfiction":
            mb.nonfiction += 1
        else:
            mb.fiction += 1
    return out


@dataclass
class YearBooks:
    year: int
    fiction: int = 0
    nonfiction: int = 0


def books_per_year(d: StatsData) -> list[YearBooks]:
    years: dict[int, YearBooks] = {}
    for r in _finished(d, None):
        yb = years.setdefault(r.finished_on.year, YearBooks(r.finished_on.year))
        if d.book(r).kind == "nonfiction":
            yb.nonfiction += 1
        else:
            yb.fiction += 1
    return [years[y] for y in sorted(years)]


# --- 2. pages -----------------------------------------------------------------

def _daily_pages(d: StatsData) -> list[tuple[date, float, bool, models.Read]]:
    """(day, pages, estimated?, read) entries: actual from sessions; estimated from backfilled days, and spread
    evenly over imported reads and the days before a catch-up log."""
    out = []

    def spread(r: models.Read, pages: float, end: date) -> None:
        start = r.started_on if r.started_on and r.started_on <= end else end
        days = (end - start).days + 1
        out.extend((start + timedelta(days=i), pages / days, True, r) for i in range(days))

    for r in d.reads:
        book = d.book(r)
        sessions = d.sessions.get(r.id, [])
        if any(s.progress_end is not None for s in sessions):
            deltas, catch_up = session_deltas(r, sessions), _catch_up(r, sessions)
            for s in sessions:
                delta = deltas.get(s.id)
                pages = to_pages(delta, r.progress_unit, book) if delta else None
                if not pages:
                    continue
                if s is catch_up:
                    spread(r, pages, s.date)
                else:
                    out.append((s.date, pages, s.source == "backfill", r))
        elif (r.source != "app" and r.status == "finished" and book.total_pages
              and r.started_on and r.finished_on and r.finished_on >= r.started_on):
            spread(r, book.total_pages, r.finished_on)
    return out


@dataclass
class MonthPages:
    month: int
    actual: float = 0.0
    estimated: float = 0.0


def pages_per_month(d: StatsData, year: int) -> list[MonthPages]:
    out = [MonthPages(m) for m in range(1, 13)]
    for day, pages, est, _ in _daily_pages(d):
        if day.year == year:
            if est:
                out[day.month - 1].estimated += pages
            else:
                out[day.month - 1].actual += pages
    return out


def total_pages(d: StatsData, year: int | None) -> float:
    return sum(p for day, p, _, _ in _daily_pages(d) if _in(day, year))


def pages_per_day_avg(d: StatsData, year: int, today: date) -> float | None:
    """Pages per day from the first reading day of the year to today (or the year's end), so a reader who
    started last week isn't averaged over the whole year."""
    days_read = [(day, p) for day, p, _, _ in _daily_pages(d) if day.year == year and day <= today]
    total = sum(p for _, p in days_read)
    if not total:
        return None
    first = min(day for day, _ in days_read)
    end = today if year == today.year else date(year, 12, 31)
    return total / ((end - first).days + 1)


def month_pages_per_day_avg(d: StatsData, month: date, today: date) -> float | None:
    """The same for one month: from the 1st, or from the year's first reading day if that is later, to the
    month's end or today."""
    days_read = [(day, p) for day, p, _, _ in _daily_pages(d) if day.year == month.year and day <= today]
    start, end = month.replace(day=1), min(today, month_end(month))
    total = sum(p for day, p in days_read if start <= day <= end)
    if not total:
        return None
    start = max(start, min(day for day, _ in days_read))
    return total / ((end - start).days + 1)


# --- 3. goal ------------------------------------------------------------------

@dataclass
class GoalProgress:
    finished: int
    goal: int | None
    ahead_by: float | None


def goal_progress(d: StatsData, year: int, today: date) -> GoalProgress:
    finished = len(_finished(d, year))
    goal = (d.prefs.yearly_goals or {}).get(str(year))
    if not goal:
        return GoalProgress(finished, None, None)
    days_in_year = 366 if calendar.isleap(year) else 365
    if year < today.year:
        elapsed = days_in_year
    elif year > today.year:
        elapsed = 0
    else:
        elapsed = today.timetuple().tm_yday
    return GoalProgress(finished, goal, finished - goal * elapsed / days_in_year)


# --- 4. streak ----------------------------------------------------------------

def logged_days(d: StatsData) -> set[date]:
    """Days with a log made in the app, including one dated back. Not filled in, not imported."""
    return {s.date for _, s in d.all_sessions() if s.source == "app"}


def reading_days(d: StatsData, start: date, end: date) -> set[date]:
    """Logged days, and days filled in when a book was added mid-read. Never imported ones."""
    return {s.date for _, s in d.all_sessions() if s.source in ("app", "backfill") and start <= s.date <= end}


def streak(d: StatsData, today: date) -> int:
    """Logged days in a row. Adding a book with a past start date never changes it."""
    days = logged_days(d)
    cur = today if today in days else today - timedelta(days=1)
    n = 0
    while cur in days:
        n += 1
        cur -= timedelta(days=1)
    return n


# --- 5. current reads ---------------------------------------------------------

@dataclass
class CurrentRead:
    book: models.Book
    read: models.Read
    fraction: float | None
    pace: float | None
    eta: date | None
    last: float | None = None  # where the reader is, in the read's unit


def current_reads(d: StatsData, today: date) -> list[CurrentRead]:
    out = []
    for r in d.reads:
        if r.status != "reading":
            continue
        book, sessions = d.book(r), d.sessions.get(r.id, [])
        pace, eta = pace_and_eta(r, sessions, book, today)
        out.append(CurrentRead(book, r, progress_fraction(r, sessions, book), pace, eta,
                               last_progress(sessions)))
    return sorted(out, key=lambda c: (c.read.started_on or date.min, c.read.id), reverse=True)


# --- 6. days per book ---------------------------------------------------------

def days_per_book(d: StatsData, year: int | None) -> tuple[float | None, float | None]:
    reads = _finished(d, year)
    spans = [(r.finished_on - r.started_on).days + 1 for r in reads if r.started_on and r.finished_on >= r.started_on]
    pages = [d.book(r).total_pages for r in reads if d.book(r).total_pages]
    return (sum(spans) / len(spans) if spans else None, sum(pages) / len(pages) if pages else None)


# --- 7. fiction / non-fiction -------------------------------------------------

def kind_split(d: StatsData, year: int | None) -> dict[str, dict[str, float]]:
    out = {"fiction": {"books": 0, "pages": 0}, "nonfiction": {"books": 0, "pages": 0}}
    for r in _finished(d, year):
        out["nonfiction" if d.book(r).kind == "nonfiction" else "fiction"]["books"] += 1
    for day, pages, _, r in _daily_pages(d):
        if _in(day, year):
            out["nonfiction" if d.book(r).kind == "nonfiction" else "fiction"]["pages"] += pages
    return out


# --- 8. ratings ---------------------------------------------------------------

@dataclass
class Ratings:
    distribution: dict[float, int]
    top: list[models.Book]


def ratings(d: StatsData, year: int | None) -> Ratings:
    rated = [r for r in _finished(d, year) if r.rating is not None]
    dist: dict[float, int] = defaultdict(int)
    for r in rated:
        dist[float(r.rating)] += 1
    rated.sort(key=lambda r: (r.rating, r.finished_on), reverse=True)
    top, seen = [], set()
    for r in rated:
        if r.book_id not in seen:
            seen.add(r.book_id)
            top.append(d.book(r))
        if len(top) == 5:
            break
    return Ratings(dict(dist), top)


# --- 9. series ----------------------------------------------------------------

@dataclass
class SeriesStatus:
    series: models.Series
    finished_numbers: list[float]
    next_number: float | None
    next_book: models.Book | None


def series_tracker(d: StatsData) -> list[SeriesStatus]:
    finished_books = {r.book_id for r in d.reads if r.status == "finished"}
    out = []
    for sid, series in d.series.items():
        members = [b for b in d.books.values() if b.series_id == sid and b.series_number is not None]
        done = sorted(b.series_number for b in members if b.id in finished_books)
        if not done:
            continue
        pending = sorted((b for b in members if b.id not in finished_books), key=lambda b: b.series_number)
        if pending:
            out.append(SeriesStatus(series, done, pending[0].series_number, pending[0]))
        else:
            out.append(SeriesStatus(series, done, max(done) + 1, None))
    return sorted(out, key=lambda s: s.series.name.casefold())


# --- 10. retellings -----------------------------------------------------------

@dataclass
class RetellingStats:
    words_per_month: list[int]
    words_total: int
    with_retelling: int
    without_retelling: int
    books_without: list[models.Book]


def retelling_stats(d: StatsData, year: int | None) -> RetellingStats:
    per_month = [0] * 12
    total = 0
    for _, s in d.all_sessions():
        if s.retelling_text and _in(s.date, year):
            n = len(s.retelling_text.split())
            total += n
            per_month[s.date.month - 1] += n
    with_, without = 0, []
    for r in sorted(_finished(d, year), key=lambda r: r.finished_on):
        if any(s.retelling_text for s in d.sessions.get(r.id, [])):
            with_ += 1
        else:
            without.append(d.book(r))
    return RetellingStats(per_month if year is not None else [], total, with_, len(without), without)


# --- time ---------------------------------------------------------------------

@dataclass
class TimeStats:
    hours_per_month: list[float]
    hours_total: float
    avg_session_minutes: float | None
    pages_per_hour: float | None


def _timed_entries(d: StatsData) -> list[tuple[models.Read, date, float, float]]:
    """(read, day, pages, hours) for every session or imported read that has both, at a believable speed.

    Left out: backfilled days, the catch-up log of an imported read, and the imported time of a read also logged or
    timed here, because in each the time and the pages don't belong together.
    """
    out = []
    for r in d.reads:
        sessions = d.sessions.get(r.id, [])
        if r.progress_unit == "pages":
            deltas = session_deltas(r, sessions)
            imported_catch_up = _catch_up(r, sessions) if r.source != "app" else None
            for s in sessions:
                delta = deltas.get(s.id)
                if delta and s.duration_seconds and s.source != "backfill" and s is not imported_catch_up:
                    out.append((r, s.date, delta, s.duration_seconds / 3600))
        book = d.book(r)
        if (r.source != "app" and r.status == "finished" and book.total_pages and r.imported_time_seconds
                and r.finished_on and not _has_progress(d, r) and not any(s.duration_seconds for s in sessions)):
            out.append((r, r.finished_on, book.total_pages, r.imported_time_seconds / 3600))
    return [e for e in out if SPEED_MIN <= e[2] / e[3] <= SPEED_MAX]


def _speed_entries(d: StatsData, year: int | None) -> list[tuple[float, float]]:
    """(pages, hours) pairs that qualify for the speed figure."""
    return [(pages, hours) for _, day, pages, hours in _timed_entries(d) if _in(day, year)]


def time_stats(d: StatsData, year: int | None) -> TimeStats:
    """Hours are timed sessions plus the time imported with finished reads, counted in the month they finished.

    The two never overlap: an import brings one total per read and no timed sessions, so any timed session was
    logged here afterwards. The average is of sessions only.
    """
    per_month = [0.0] * 12
    durations = [(s.date, s.duration_seconds) for _, s in d.all_sessions()
                 if s.duration_seconds and _in(s.date, year)]
    imported = [(r.finished_on, r.imported_time_seconds) for r in _finished(d, year) if r.imported_time_seconds]
    for day, seconds in durations + imported:
        per_month[day.month - 1] += seconds / 3600
    in_sessions = sum(seconds for _, seconds in durations)
    entries = _speed_entries(d, year)
    speed = None
    if len(entries) >= SPEED_MIN_ENTRIES:
        speed = round(sum(p for p, _ in entries) / sum(h for _, h in entries), 1)
    return TimeStats(
        [round(h, 2) for h in per_month] if year is not None else [],
        round((in_sessions + sum(seconds for _, seconds in imported)) / 3600, 2),
        round(in_sessions / len(durations) / 60, 1) if durations else None,
        speed,
    )
