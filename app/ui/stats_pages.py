"""Home and Stats pages."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import models
from app.auth import current_user
from app.db import get_db
from app.domain import stats
from app.domain.preferences import user_now
from app.ui import charts
from app.ui.render import render

router = APIRouter()


def greeting(now: datetime) -> str:
    h = now.hour
    return "Morning" if 5 <= h < 12 else "Afternoon" if 12 <= h < 18 else "Evening"


def _years(d: stats.StatsData, current: int) -> list[int]:
    ys = {current}
    for r in d.reads:
        ys.update(x.year for x in (r.started_on, r.finished_on) if x)
    for _, s in d.all_sessions():
        ys.add(s.date.year)
    return sorted(ys, reverse=True)


@router.get("/", response_class=HTMLResponse)
def home(request: Request, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    d = stats.load_stats_data(db, user)
    now = user_now(d.prefs)
    today, year = now.date(), now.year
    goal = stats.goal_progress(d, year, today)
    days, _ = stats.days_per_book(d, year)
    return render(
        request, db, user, "home.html", "home",
        greeting=greeting(now), streak=stats.streak(d, today), goal=goal,
        ring=charts.goal_ring(goal.finished, goal.goal, size=168),
        pages=stats.total_pages(d, year), pace=stats.pages_per_day_avg(d, year, today), days_per_book=days,
        bars=charts.month_bars(stats.books_per_month(d, year)), current=stats.current_reads(d, today), year=year,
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
