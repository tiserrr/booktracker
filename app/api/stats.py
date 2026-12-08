from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import models
from app.api.books import book_out, read_out
from app.auth import current_user
from app.db import get_db
from app.domain import stats
from app.domain.preferences import user_today

router = APIRouter()


def build_stats(d: stats.StatsData, year: int | None, today) -> dict:
    """All statistics as plain JSON. Hidden features are omitted, never zeroed."""
    days, avg_pages = stats.days_per_book(d, year)
    r = stats.ratings(d, year)
    out: dict = {
        "year": year if year is not None else "all",
        "today": today,
        "streak": stats.streak(d, today),
        "current": [
            {"book": book_out(c.book), "read": read_out(c.read), "fraction": c.fraction, "pace": c.pace, "eta": c.eta}
            for c in stats.current_reads(d, today)
        ],
        "days_per_book": days,
        "avg_book_pages": avg_pages,
        "kind_split": stats.kind_split(d, year),
        "ratings": {"distribution": {str(k): v for k, v in r.distribution.items()},
                    "top": [book_out(b) for b in r.top]},
        "series": [
            {"series": {"id": s.series.id, "name": s.series.name}, "finished_numbers": s.finished_numbers,
             "next_number": s.next_number, "next_book": book_out(s.next_book) if s.next_book else None}
            for s in stats.series_tracker(d)
        ],
        "pages_total": stats.total_pages(d, year),
    }
    if year is None:
        out["books_per_year"] = [asdict(y) for y in stats.books_per_year(d)]
    else:
        out["books_per_month"] = [asdict(m) for m in stats.books_per_month(d, year)]
        out["pages_per_month"] = [asdict(m) for m in stats.pages_per_month(d, year)]
        out["pages_per_day_avg"] = stats.pages_per_day_avg(d, year, today)
        out["goal"] = asdict(stats.goal_progress(d, year, today))
    if d.prefs.track_reading_time:
        out["time"] = asdict(stats.time_stats(d, year))
    if d.prefs.retellings_enabled:
        rs = stats.retelling_stats(d, year)
        out["retellings"] = {"words_per_month": rs.words_per_month, "words_total": rs.words_total,
                             "with_retelling": rs.with_retelling, "without_retelling": rs.without_retelling,
                             "books_without": [book_out(b) for b in rs.books_without]}
    return out


def parse_year(year: str | None, today) -> int | None:
    if year is None:
        return today.year
    if year == "all":
        return None
    if not (year.isdigit() and len(year) == 4):
        raise HTTPException(422, "year must be YYYY or 'all'")
    return int(year)


@router.get("/stats")
def get_stats(year: str | None = Query(None), user: models.User = Depends(current_user),
              db: Session = Depends(get_db)):
    d = stats.load_stats_data(db, user)
    today = user_today(d.prefs)
    return build_stats(d, parse_year(year, today), today)
