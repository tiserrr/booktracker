"""The statistics a reader sees, worked out only from real data.

Every function is pure over a StatsData snapshot and returns None (or an empty list) when the reader has too
little data for it. Pages leave those out entirely, so every minimum lives here and nowhere else.
`year=None` means all time.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from app import models
from app.domain.stats import (
    SPEED_MIN_ENTRIES,
    StatsData,
    _daily_pages,
    _finished,
    _in,
    _timed_entries,
    logged_days,
    month_end,
    month_pages_per_day_avg,
    pages_per_day_avg,
    reading_days,
    retelling_stats,
    streak,
    time_stats,
    total_pages,
)

# A statistic with no constant here needs just one real thing: a finished book, a logged day, any recorded time.
MIN_STREAK = 2              # days in a row
MIN_SPEED_BOOKS = 5         # timed finished books, for the column of books
MIN_PAGES = 1               # pages, so that a total never reads "0"
MIN_TURNERS = 3             # different books with pages and both dates...
MIN_TURNER_DAYS = 2         # ...each read over this many days
MIN_BIG_DAYS = 3            # days with logged pages
MIN_LENGTH_BOOKS = 3        # finished books with a page count in a year...
MIN_LENGTH_YEARS = 2        # ...and years like that
MIN_WORDS = 3000            # words of retellings
MIN_AUTHOR_BOOKS = 5        # finished books with an author and pages...
MIN_AUTHOR_REPEAT = 2       # ...and books by the most read author
MIN_FIVE_STARS = 3          # different five-star books
MIN_STACK_PAGES = 1000      # pages, all time
FLOAT_ERROR = 1e-6          # pages lost when estimates are spread over days and added up again

TOP = 4                     # books or authors in a "top" list
LENGTH_YEARS = 3            # years compared by book length
WORDS_PER_PAGE = 300
PAGE_MM = 0.05


@dataclass
class DayBook:
    """One calendar day. pages are the ones logged on it. Without any, estimated holds the pages worked out for it:
    filled in when a book was added mid-read, or spread over an imported book."""
    day: date
    read: bool                      # logged or filled in, never imported
    pages: float | None
    estimated: float | None = None
    filled: bool = False            # read, but never logged


@dataclass
class Speed:
    """Pages an hour. A part below its own minimum is None or empty."""
    overall: float
    earlier: list[tuple[int, float]]  # (year, speed), oldest first
    fiction: float | None             # both kinds or neither
    nonfiction: float | None
    books: list[tuple[float, bool]]   # (speed, is non-fiction) of each finished read, by finish date
    left_out: int                     # finished reads without a usable speed


@dataclass
class LoggedBook:
    """A finished book whose every page was logged on its day."""
    read: models.Read
    days: int       # days with logged pages
    best: float     # pages on the best of them
    best_day: date


@dataclass
class BigDay:
    day: date
    pages: float
    books: list[models.Book]  # most pages first


# --- books finished -----------------------------------------------------------

def finished_books(d: StatsData, year: int | None) -> list[models.Read]:
    return sorted(_finished(d, year), key=lambda r: (r.finished_on, r.id))


def compared(d: StatsData, year: int | None) -> tuple[int, int | None] | None:
    """Books and pages more (or fewer) than the year before. Pages are None if either year has no page counts."""
    if year is None:
        return None
    now, before = _finished(d, year), _finished(d, year - 1)
    if not now or not before:
        return None
    pages_now, pages_before = _page_counts(d, now), _page_counts(d, before)
    pages = sum(pages_now) - sum(pages_before) if pages_now and pages_before else None
    return len(now) - len(before), pages


def _page_counts(d: StatsData, reads: list[models.Read]) -> list[int]:
    return [d.book(r).total_pages for r in reads if d.book(r).total_pages]


# --- reading days -------------------------------------------------------------

def day_books(d: StatsData, start: date, end: date) -> list[DayBook]:
    """Every day from start to end."""
    logged: dict[date, float] = defaultdict(float)
    estimated: dict[date, float] = defaultdict(float)
    for day, pages, est, _ in _daily_pages(d):
        (estimated if est else logged)[day] += pages
    read, real = reading_days(d, start, end), logged_days(d)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return [DayBook(day, day in read, logged.get(day), None if day in logged else estimated.get(day),
                    day in read and day not in real) for day in days]


def reading_day_count(d: StatsData, year: int | None, today: date) -> int:
    return sum(_in(day, year) for day in reading_days(d, date.min, today))


def days_in_row(d: StatsData, today: date) -> int | None:
    n = streak(d, today)
    return n if n >= MIN_STREAK else None


# --- speed and hours ----------------------------------------------------------

def _pages_an_hour(entries: list[tuple[float, float]], minimum: int = SPEED_MIN_ENTRIES) -> float | None:
    if len(entries) < minimum:
        return None
    return round(sum(pages for pages, _ in entries) / sum(hours for _, hours in entries), 1)


def speed(d: StatsData, year: int | None) -> Speed | None:
    """None with reading time off, or with too few believable timed entries in the year."""
    if not d.prefs.track_reading_time:
        return None
    by_year, by_read = defaultdict(list), defaultdict(list)
    by_kind: dict[bool, list[tuple[float, float]]] = {False: [], True: []}
    viewed = []
    for r, day, pages, hours_ in _timed_entries(d):
        entry = (pages, hours_)
        by_year[day.year].append(entry)
        by_read[r.id].append(entry)
        if _in(day, year):
            viewed.append(entry)
            by_kind[_nonfiction(d, r)].append(entry)
    overall = _pages_an_hour(viewed)
    if overall is None:
        return None

    earlier = []
    if year is not None:
        speeds = [(y, _pages_an_hour(by_year[y])) for y in sorted(by_year) if y < year]
        earlier = [(y, v) for y, v in speeds if v is not None]
    fiction, nonfiction = _pages_an_hour(by_kind[False]), _pages_an_hour(by_kind[True])
    if fiction is None or nonfiction is None:
        fiction = nonfiction = None
    finished = finished_books(d, year)
    books = [(_pages_an_hour(by_read[r.id], 1), _nonfiction(d, r)) for r in finished if r.id in by_read]
    return Speed(overall, earlier, fiction, nonfiction, books if len(books) >= MIN_SPEED_BOOKS else [],
                 len(finished) - len(books))


def hours(d: StatsData, year: int | None) -> float | None:
    """All recorded reading time, believable speed or not. None with reading time off."""
    if not d.prefs.track_reading_time:
        return None
    return time_stats(d, year).hours_total or None


# --- pages --------------------------------------------------------------------

def pages_read(d: StatsData, year: int | None) -> float | None:
    """Pages read, including the estimates for imported books."""
    pages = total_pages(d, year)
    return pages if round(pages) >= MIN_PAGES else None


def page_sources(d: StatsData) -> tuple[bool, bool]:
    """Whether any pages, of all time, were (logged on their day, estimated)."""
    estimated = {est for _, _, est, _ in _daily_pages(d)}
    return False in estimated, True in estimated


def first_year_of_pages(d: StatsData) -> int | None:
    return min((day.year for day, *_ in _daily_pages(d)), default=None)


def years_of_pages(d: StatsData) -> list[tuple[int, float]]:
    """(year, pages) of every year with pages, oldest first."""
    years: dict[int, float] = defaultdict(float)
    for day, pages, *_ in _daily_pages(d):
        years[day.year] += pages
    return [(year, pages) for year, pages in sorted(years.items()) if round(pages) >= MIN_PAGES]


def pages_a_day(d: StatsData, year: int | None, today: date) -> float | None:
    """The year's average, for a year with pages. None for all time."""
    if year is None or pages_read(d, year) is None:
        return None
    return pages_per_day_avg(d, year, today)


def month_pages(d: StatsData, month: date, today: date) -> float | None:
    """Pages read in the month so far, including estimates."""
    end = min(today, month_end(month))
    pages = sum(p for day, p, _, _ in _daily_pages(d) if month.replace(day=1) <= day <= end)
    return pages if round(pages) >= MIN_PAGES else None


def pages_a_day_in_month(d: StatsData, month: date, today: date) -> float | None:
    """The month's average, for a month with pages."""
    return None if month_pages(d, month, today) is None else month_pages_per_day_avg(d, month, today)


def first_month_of_pages(d: StatsData) -> date | None:
    """The 1st of the first month with any pages."""
    first = min((day for day, *_ in _daily_pages(d)), default=None)
    return first and first.replace(day=1)


def stack_metres(d: StatsData) -> float | None:
    """The height of every page ever read, stacked."""
    pages = total_pages(d, None)
    return pages * PAGE_MM / 1000 if pages >= MIN_STACK_PAGES - FLOAT_ERROR else None


# --- books --------------------------------------------------------------------

def _best_logged(d: StatsData, year: int | None) -> list[LoggedBook]:
    logged: dict[int, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    guessed = set()
    for day, pages, est, r in _daily_pages(d):
        logged[r.id][day] += pages
        if est:
            guessed.add(r.id)
    out = []
    for r in finished_books(d, year):
        days = logged.get(r.id, {})
        if r.source == "app" and not r.start_value and r.id not in guessed and len(days) >= MIN_TURNER_DAYS:
            best_day = max(days, key=lambda day: (days[day], day))
            out.append(LoggedBook(r, len(days), days[best_day], best_day))
    by_book: dict[int, LoggedBook] = {}
    for book in sorted(out, key=lambda b: (b.best, b.best_day), reverse=True):
        by_book.setdefault(book.read.book_id, book)
    return list(by_book.values())


def logged_turners(d: StatsData, year: int | None) -> list[LoggedBook]:
    """Finished books by the most pages read in a day, for books whose every page was logged here on its day."""
    return _best_logged(d, year)[:TOP]


def page_turners(d: StatsData, year: int | None) -> list[tuple[models.Read, int]]:
    """(read, days from start to finish) of the other books, read fastest first: their real days aren't known.

    A book read more than once appears once, with its fastest read.
    """
    known = {book.read.book_id for book in _best_logged(d, year)}
    out = []
    for r in finished_books(d, year):
        pages = d.book(r).total_pages
        days = (r.finished_on - r.started_on).days + 1 if r.started_on else 0
        if pages and days >= MIN_TURNER_DAYS and r.book_id not in known:
            out.append((r, days, pages / days))
    by_book: dict[int, tuple[models.Read, int]] = {}
    for r, days, _ in sorted(out, key=lambda t: t[2], reverse=True):
        by_book.setdefault(r.book_id, (r, days))
    return list(by_book.values())[:TOP] if len(by_book) >= MIN_TURNERS else []


def biggest_days(d: StatsData, year: int | None) -> list[BigDay]:
    """The days with the most logged pages, all books together. A tie puts the later day first."""
    by_day: dict[date, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    for day, pages, est, r in _daily_pages(d):
        if not est and _in(day, year):
            by_day[day][r.book_id] += pages
    if len(by_day) < MIN_BIG_DAYS:
        return []
    days = [BigDay(day, sum(books.values()), [d.books[i] for i in sorted(books, key=books.get, reverse=True)])
            for day, books in by_day.items()]
    return sorted(days, key=lambda b: (b.pages, b.day), reverse=True)[:TOP]


def book_lengths(d: StatsData, year: int | None) -> list[tuple[int, int]]:
    """(year, average pages of a finished book), oldest first: up to three years ending at `year`."""
    by_year = defaultdict(list)
    for r in _finished(d, None):
        if d.book(r).total_pages:
            by_year[r.finished_on.year].append(d.book(r).total_pages)
    averages = [(y, round(sum(by_year[y]) / len(by_year[y]))) for y in sorted(by_year)
                if len(by_year[y]) >= MIN_LENGTH_BOOKS]
    if year is not None:
        averages = [(y, pages) for y, pages in averages if year - LENGTH_YEARS < y <= year]
        if not averages or averages[-1][0] != year:
            return []
    return averages[-LENGTH_YEARS:] if len(averages) >= MIN_LENGTH_YEARS else []


def top_authors(d: StatsData, year: int | None) -> list[tuple[str, list[models.Book], int]]:
    """(author, books, pages), most pages first. A book read twice is listed and counted twice."""
    by_author: dict[str, list[models.Book]] = defaultdict(list)
    for r in finished_books(d, year):
        book = d.book(r)
        # Only the first name: some imported books list their translators as authors.
        author = (book.authors or "").split(",")[0].strip()
        if author and book.total_pages:
            by_author[author].append(book)
    counts = [len(books) for books in by_author.values()]
    if sum(counts) < MIN_AUTHOR_BOOKS or max(counts) < MIN_AUTHOR_REPEAT:
        return []
    authors = [(name, books, sum(b.total_pages for b in books)) for name, books in by_author.items()]
    return sorted(authors, key=lambda a: (-a[2], a[0]))[:TOP]


def _nonfiction(d: StatsData, read: models.Read) -> bool:
    return d.book(read).kind == "nonfiction"


def kinds(d: StatsData, year: int | None) -> tuple[int, int] | None:
    """Finished (fiction, non-fiction) books, when there is at least one of each."""
    reads = _finished(d, year)
    nonfiction = sum(_nonfiction(d, r) for r in reads)
    fiction = len(reads) - nonfiction
    return (fiction, nonfiction) if fiction and nonfiction else None


def five_stars(d: StatsData, year: int | None) -> list[models.Book]:
    """Different books rated five stars, by finish date."""
    books = {r.book_id: d.book(r) for r in finished_books(d, year) if r.rating == 5}
    return list(books.values()) if len(books) >= MIN_FIVE_STARS else []


# --- the book you've written --------------------------------------------------

def written_pages(d: StatsData) -> tuple[int, int] | None:
    """(words, pages) of every retelling so far. None with retellings off."""
    if not d.prefs.retellings_enabled:
        return None
    words = retelling_stats(d, None).words_total
    return (words, words // WORDS_PER_PAGE) if words >= MIN_WORDS else None
