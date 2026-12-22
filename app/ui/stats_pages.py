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
from app.ui import charts, pictures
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


@router.get("/stats", response_class=HTMLResponse)
def stats_page(request: Request, year: str | None = None, user: models.User = Depends(current_user),
               db: Session = Depends(get_db)):
    d = stats.load_stats_data(db, user)
    now = user_now(d.prefs)
    today = now.date()
    sel: int | None
    if year == "all":
        sel = None
    elif year and year.isdigit() and len(year) == 4:
        sel = int(year)
    else:
        sel = today.year
    ctx: dict = {"year": sel, "years": _years(d, today.year), "today": today}
    finished = stats._finished(d, sel)
    ctx["finished_count"] = len(finished)
    ctx["pages_total"] = stats.total_pages(d, sel)
    if sel is not None:
        bpm = stats.books_per_month(d, sel)
        ppm = stats.pages_per_month(d, sel)
        ctx.update(
            month_bars=charts.month_bars(bpm), pages_bars=charts.pages_bars(ppm),
            has_pages=any(m.actual or m.estimated for m in ppm),
            pages_per_day=stats.pages_per_day_avg(d, sel, today),
            goal=stats.goal_progress(d, sel, today),
        )
        ctx["ring"] = charts.goal_ring(ctx["goal"].finished, ctx["goal"].goal, size=150)
    else:
        per_year = stats.books_per_year(d)
        peak = max((y.fiction + y.nonfiction for y in per_year), default=0)
        ctx.update(per_year=per_year, per_year_peak=peak)
    ctx["streak"] = stats.streak(d, today)
    days = stats.reading_days(d, today - timedelta(weeks=26), today)
    ctx["calendar"] = charts.reading_calendar(days, today, weeks=26)
    ctx["reading_days_count"] = len(days)
    ctx["current"] = stats.current_reads(d, today)
    ctx["days_per_book"], ctx["avg_pages"] = stats.days_per_book(d, sel)
    ctx["kind"] = stats.kind_split(d, sel)
    r = stats.ratings(d, sel)
    ctx["ratings"], ctx["ratings_svg"] = r, charts.ratings_bars(r.distribution)
    ctx["series"] = stats.series_tracker(d)
    if d.prefs.retellings_enabled:
        ctx["retellings"] = stats.retelling_stats(d, sel)
        if sel is not None and ctx["retellings"].words_total:
            ctx["words_chart"] = charts.month_values(ctx["retellings"].words_per_month, "Words retold", "words")
    if d.prefs.track_reading_time:
        ctx["time"] = stats.time_stats(d, sel)
        if sel is not None and ctx["time"].hours_total:
            ctx["hours_chart"] = charts.month_values(ctx["time"].hours_per_month, "Hours read", "h", digits=1)
    return render(request, db, user, "stats.html", "stats", **ctx)
