"""Home and Stats pages."""
import re
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import models
from app.auth import current_user
from app.db import get_db
from app.domain import insights, stats
from app.domain.preferences import user_now
from app.ui import pictures
from app.ui.format import fmt_minutes, fmt_num
from app.ui.render import render

router = APIRouter()


def _years(d: stats.StatsData, current: int) -> list[int]:
    ys = {current}
    for r in d.reads:
        ys.update(x.year for x in (r.started_on, r.finished_on) if x)
    for _, s in d.all_sessions():
        ys.add(s.date.year)
    return sorted(ys, reverse=True)


SHELF_PHONE, SHELF_WIDE = pictures.WIDTH, 1036  # content widths of a phone and a computer


def _day(d: date, today: date) -> str:
    """'19 December', with the year when it is another year and not just around New Year."""
    far = d.year != today.year and abs((d - today).days) > 180
    return f"{d.day} {d:%B}" + (f" {d.year}" if far else "")


def _hours(minutes: float) -> str:
    """'2h 10m', '9h' or '45m'."""
    h, m = divmod(round(minutes), 60)
    return f"{h}h" if h and not m else fmt_minutes(minutes)


def _position(c: stats.CurrentRead) -> str | None:
    """Where the reader is, in the read's own unit."""
    unit = c.read.progress_unit
    if unit == "percent":
        return f"{round(c.last)}% read"
    total = c.book.total_minutes if unit == "minutes" else c.book.total_pages
    show = _hours if unit == "minutes" else fmt_num
    text = show(c.last) + (f" of {show(total)}" if total else "")
    return text if unit == "minutes" else f"Page {text}"


def _reading_now(c: stats.CurrentRead, today: date) -> dict:
    begun = c.last is not None and round(c.last) > 0  # "Page 0" and "0% read" are no progress
    if begun and c.eta:
        note = f"Done around {_day(c.eta, today)}"
    else:
        note = f"Started {_day(c.read.started_on, today)}" if c.read.started_on else None
    return {"book": c.book, "note": note,
            "fraction": c.fraction if begun else None, "position": _position(c) if begun else None}


def _home_numbers(d: stats.StatsData, today: date) -> list[tuple[str, str]]:
    """(value, caption) of the numbers beside the month; one without real data is left out."""
    out = []
    pages = insights.pages_read(d, today.year)
    if pages is not None:
        out.append((fmt_num(pages), "pages\nthis year"))
    streak = insights.days_in_row(d, today)
    if streak is not None:
        out.append((fmt_num(streak), "days\nin a row"))
    pace = insights.pages_a_day(d, today.year, today)
    if pace is not None:
        # One decimal under 10, and never "0.0" for a slow year.
        out.append((fmt_num(max(pace, .1), 1 if round(pace, 1) < 10 else 0), "pages\na day"))
    return out


@router.get("/", response_class=HTMLResponse)
def home(request: Request, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    d = stats.load_stats_data(db, user)
    today = user_now(d.prefs).date()
    books = [d.book(r) for r in insights.finished_books(d, today.year)]
    goal = (d.prefs.yearly_goals or {}).get(str(today.year))
    count = goal or len(books)
    caption = None
    if count:
        of = f"{fmt_num(len(books))} of " if goal else ""
        caption = f"{of}{fmt_num(count)} book" + ("" if count == 1 else "s")
    first = today.replace(day=1)
    month = insights.day_books(d, first, (first + timedelta(days=31)).replace(day=1) - timedelta(days=1))
    shelf_phone = pictures.shelf(books, goal, SHELF_PHONE)
    # The link is named after its picture, plus where it goes.
    shelf_link = re.search(r'aria-label="([^"]*)"', shelf_phone)[1] + ". Open finished books"
    return render(
        request, db, user, "home.html", "home",
        year=today.year, shelf_caption=caption, shelf_link=shelf_link,
        shelf_phone=shelf_phone, shelf_wide=pictures.shelf(books, goal, SHELF_WIDE),
        current=[_reading_now(c, today) for c in stats.current_reads(d, today)],
        month_name=f"{today:%B}", month=pictures.month_books(month, today),
        daily_numbers=any(day.read and day.pages and day.day <= today for day in month),
        numbers=_home_numbers(d, today),
    )


# ---- Stats: the words -----------------------------------------------------------------

MONTHS = [f"{date(2000, m, 1):%B}" for m in range(1, 13)]
WINDOW_WEEKS = 14
SAME_LENGTH = .05  # averages closer than this are "about the same length"
SHARES = {1 / 4: "a quarter", 1 / 3: "a third", 1 / 2: "half", 2 / 3: "two thirds", 3 / 4: "three quarters"}


def _number(v: float) -> str:
    """'0.3', '4.5', '3' or '62': one decimal under 10, and never '0'."""
    return fmt_num(max(v, .1), 1 if round(v, 1) < 10 else 0).removesuffix(".0")


def _amount(v: float, word: str) -> str:
    number = _number(v)
    return f"{number} {word}" + ("" if number == "1" else "s")


def _period(year: int | None, today: date) -> str:
    """' this year', ' in 2025', or nothing for all time."""
    return "" if year is None else " this year" if year == today.year else f" in {year}"


def comparison(books: int, pages: int | None, before: str) -> str:
    """'2 fewer than last year, but 900 more pages'. before is 'last year' or 'in 2024'."""
    if books == 0 and pages == 0:
        return f"As many books and pages as {before}"
    text = f"{_number(abs(books))} {'more' if books > 0 else 'fewer'} than {before}" if books else f"As many as {before}"
    if pages is None:
        return text
    if pages == 0:
        return f"{text}, but the same number of pages"
    joint = "and" if books * pages > 0 else "but"
    return f"{text}, {joint} {_number(abs(pages))} {'more' if pages > 0 else 'fewer'} page{'s' if abs(pages) != 1 else ''}"


def reading_time(hours: float) -> tuple[str, str]:
    """('45', 'minutes'), ('1.5', 'hours') or ('120', 'hours')."""
    minutes = max(1, round(hours * 60))
    number, _, word = (_amount(minutes, "minute") if minutes < 60 else _amount(hours, "hour")).partition(" ")
    return number, word


def biggest_month(months: list[stats.MonthPages], year: int, today: date) -> str | None:
    """Only when there is another month to compare with, and no tie."""
    top = sorted(((round(m.actual + m.estimated), m.month) for m in months), reverse=True)
    if not top[1][0] or top[0][0] == top[1][0]:
        return None
    month = top[0][1]
    so_far = (year, month) == (today.year, today.month)
    return f"{MONTHS[month - 1]} {'is' if so_far else 'was'} the biggest month{' so far' if so_far else ''}."


def estimates(months: list[stats.MonthPages]) -> str | None:
    """Says that pages are estimated, and in which months if not in all of them."""
    read = [m for m in months if m.actual or m.estimated]
    partly = [MONTHS[m.month - 1] for m in read if m.estimated]
    if not partly:
        return None
    if len(partly) == len(read):
        some = "Some of these" if any(m.actual for m in read) else "These"
        return f"{some} pages are estimated: they weren’t logged day by day."
    if len(partly) > 3:
        names = f"{len(partly)} of the months"
    else:
        names = " and ".join(filter(None, [", ".join(partly[:-1]), partly[-1]]))
    return f"{names} include{'s' if len(partly) == 1 else ''} estimated pages that weren’t logged day by day."


def lengths_heading(lengths: list[tuple[int, int]], year: int | None, today: date) -> str:
    """How the average book changed from the first year shown to the last. A year in between that breaks the
    trend is not a trend, so then the two years are compared by name."""
    averages = [pages for _, pages in lengths]
    first, last = averages[0], averages[-1]
    verb = "are" if year in (None, today.year) else "were"
    close = [abs(pages - first) <= SAME_LENGTH * first for pages in averages]
    if close[-1]:
        return f"Your books {verb} about the same length" + ("" if all(close) else f" as in {lengths[0][0]}")
    word = "longer" if last > first else "shorter"
    if averages in (sorted(averages), sorted(averages, reverse=True)):
        return f"Your books {verb} getting {word}"
    return f"Your books {verb} {word} than in {lengths[0][0]}"


def share_of(share: float) -> str:
    """'About a third of', '42% of', or 'All'."""
    if share == 1:
        return "All"
    near = min(SHARES, key=lambda s: abs(s - share))
    if abs(near - share) <= .02:
        return f"About {SHARES[near]} of"
    return f"{min(99, max(1, round(share * 100)))}% of"


def height(metres: float) -> str:
    centimetres = round(metres * 100)
    return _amount(centimetres, "centimetre") if centimetres < 100 else _amount(metres, "metre")


# ---- Stats: the sections. Each is None (or empty) when insights has too little data for it. ------------

def _books_section(d: stats.StatsData, year: int | None, today: date) -> dict | None:
    reads = insights.finished_books(d, year)
    if not reads:
        return None
    if year is None:
        by_year: dict[int, list[models.Book]] = {}
        for r in reads:
            by_year.setdefault(r.finished_on.year, []).append(d.book(r))
        note = f"Since {min(by_year)}" if len(by_year) > 1 else None
        picture = pictures.piles([(str(y), books) for y, books in by_year.items()])
    else:
        change = insights.compared(d, year)
        note = comparison(*change, "last year" if year == today.year else f"in {year - 1}") if change else None
        picture = pictures.piles([(name, [d.book(r) for r in reads if r.finished_on.month == m])
                                  for m, name in enumerate(MONTHS, 1)], letters=True)
    return {"heading": f"{_amount(len(reads), 'book')} finished", "note": note, "picture": picture}


def _days_section(d: stats.StatsData, year: int | None, today: date) -> dict | None:
    current = year in (None, today.year)
    end = today if current else date(year, 12, 31)
    start = end - timedelta(days=end.weekday(), weeks=WINDOW_WEEKS - 1)  # a Monday, for full columns
    days = insights.day_books(d, start, end)
    read = sum(day.read for day in days)
    if not read:
        return None
    return {"note": f"You read on {_amount(read, 'day')} in the last {WINDOW_WEEKS} weeks" + ("" if current else f" of {year}"),
            "streak": insights.days_in_row(d, today) if current else None,
            "picture": pictures.week_books(days, today),
            "legend": pictures.day_legend() if any(day.pages for day in days) else None}


def _speed_section(d: stats.StatsData, year: int | None) -> dict | None:
    speed = insights.speed(d, year)
    if speed is None:
        return None
    note = None
    if speed.books:
        note = "Each book sits at its pages an hour."
        if any(nonfiction for _, nonfiction in speed.books):
            note += " Light ones are non-fiction."
    parts = [(_number(v), f"in {y}") for y, v in speed.earlier]
    if speed.fiction is not None:
        parts += [(_number(speed.fiction), "fiction"), (_number(speed.nonfiction), "non-fiction")]
    left_out = None
    if speed.left_out:
        verbs = ("has", "is") if speed.left_out == 1 else ("have", "are")
        left_out = (f"{_amount(speed.left_out, 'finished book')} {verbs[0]} no usable speed "
                    f"and {verbs[1]} left out.")
    return {"note": note, "overall": _number(speed.overall), "parts": parts, "left_out": left_out,
            "picture": pictures.speed_columns(speed.books) if speed.books else None}


def _pages_section(d: stats.StatsData, year: int | None, today: date) -> dict | None:
    total = insights.pages_read(d, year)
    if total is None:
        return None
    pages = _amount(round(total), "page")
    if year is None:
        by_kind = {estimated for _, _, estimated, _ in stats._daily_pages(d)}
        whole = stats.MonthPages(1, actual=False in by_kind, estimated=True in by_kind)
        return {"heading": f"{pages} read", "estimates": estimates([whole])}
    pace = insights.pages_a_day(d, year, today)
    months = stats.pages_per_month(d, year)
    note = " ".join(filter(None, [f"{pages}{_period(year, today)}.", biggest_month(months, year, today)]))
    return {"heading": f"{_amount(pace, 'page')} a day" if pace else f"{pages} read", "note": note,
            "picture": pictures.month_pages(months), "estimates": estimates(months)}


def _written_section(d: stats.StatsData, year: int | None, today: date, name: str) -> dict | None:
    written = insights.written_pages(d)
    if written is None:
        return None
    words, pages = written
    years = [s.date.year for _, s in d.all_sessions() if s.retelling_text]
    span = f"{min(years)} to {max(years)}" if min(years) < max(years) else str(min(years))
    note = _amount(words, "word")
    now = stats.retelling_stats(d, year).words_total if year else 0
    if now:
        note += f", {'all' if now == words else _number(now)} of them{_period(year, today)}"
    title = "Перекази" if d.prefs.retelling_language == "uk" else "Retellings"
    return {"pages": _number(pages), "note": note, "picture": pictures.written_book(name, span, title)}


def _authors_section(d: stats.StatsData, year: int | None, today: date) -> dict | None:
    authors = insights.top_authors(d, year)
    if not authors:
        return None
    finished = sum(d.book(r).total_pages or 0 for r in insights.finished_books(d, year))
    name, _, pages = authors[0]
    return {"note": f"{share_of(pages / finished)} the pages you finished{_period(year, today)} were by {name}",
            "rows": [(author, f"{_amount(len(books), 'book')}, {_amount(total, 'page')}", pictures.author_spines(books))
                     for author, books, total in authors]}


def _kinds_section(d: stats.StatsData, year: int | None) -> list | None:
    counts = insights.kinds(d, year)
    return counts and [(name, fmt_num(n), pictures.row_of_books(n, colour, most=max(counts))) for name, n, colour in
                       zip(("Fiction", "Non-fiction"), counts, (pictures.DAY_LEVELS[3], pictures.DAY_LEVELS[1]), strict=True)]


def _series_next(s: stats.SeriesStatus) -> str | None:
    """What to say when the next book isn't here. Nothing after a half number, where the next is anyone's guess."""
    if s.next_book or not float(s.next_number).is_integer():
        return None
    return f"Number {s.next_number:g} isn’t in your library."


def _stacked(d: stats.StatsData) -> str | None:
    metres = insights.stack_metres(d)
    if metres is None:
        return None
    return f"Everything since {min(day.year for day, *_ in stats._daily_pages(d))}, about {height(metres)}."


@router.get("/stats", response_class=HTMLResponse)
def stats_page(request: Request, year: str | None = None, user: models.User = Depends(current_user),
               db: Session = Depends(get_db)):
    d = stats.load_stats_data(db, user)
    today = user_now(d.prefs).date()
    sel: int | None = today.year
    if year == "all":
        sel = None
    elif year and re.fullmatch("[1-9][0-9]{3}", year):
        sel = int(year)
    hours, lengths = insights.hours(d, sel), insights.book_lengths(d, sel)
    sections = {
        "books": _books_section(d, sel, today),
        "days": _days_section(d, sel, today),
        "speed": _speed_section(d, sel),
        "time": hours and reading_time(hours),
        "pages": _pages_section(d, sel, today),
        "turners": [(d.book(r), f"{_amount(d.book(r).total_pages, 'page')} in {_amount(days, 'day')}", _number(pace))
                    for r, days, pace in insights.page_turners(d, sel)],
        "lengths": lengths and {"heading": lengths_heading(lengths, sel, today),
                                "picture": pictures.length_spines(lengths)},
        "written": _written_section(d, sel, today, user.display_name),
        "authors": _authors_section(d, sel, today),
        "kinds": _kinds_section(d, sel),
        "five_stars": insights.five_stars(d, sel)[::-1],  # newest first
        "series": [(s, _series_next(s)) for s in stats.series_tracker(d)],
        "stacked": _stacked(d),
    }
    return render(request, db, user, "stats.html", "stats", year=sel, years=_years(d, today.year),
                  period=_period(sel, today), empty=not any(sections.values()), **sections)
