from fastapi import Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import models
from app.domain import timer as timer_domain
from app.domain.preferences import get_prefs, user_today, user_zone


def timer_state(db: Session, user: models.User, prefs: models.UserPreferences) -> dict | None:
    """The running timer as the templates need it, or None (also None while time tracking is off)."""
    if not prefs.track_reading_time:
        return None
    tm = timer_domain.get_timer(db, user)
    if tm is None:
        return None
    now = timer_domain._now()
    started = timer_domain.aware(tm.started_at).astimezone(user_zone(prefs))
    return {
        "read_id": tm.read_id, "book": tm.read.book if tm.read else None,
        "paused": tm.paused_at is not None, "elapsed": timer_domain.elapsed_seconds(tm, now),
        "forgotten": timer_domain.is_forgotten(tm, now), "since": started.strftime("%H:%M"),
        "started_on": started.date(),
    }


def render(request: Request, db: Session, user: models.User, template: str, active: str,
           status_code: int = 200, **ctx) -> HTMLResponse:
    """Render a page inside the shell: adds the user, their prefs, today, the timer and the tab bar state."""
    prefs = get_prefs(db, user)
    return request.app.state.templates.TemplateResponse(request, template, {
        "user": user, "prefs": prefs, "active": active, "today": user_today(prefs),
        "nav_center": "record" if prefs.retellings_enabled else "log",
        "timer": timer_state(db, user, prefs),
        **ctx,
    }, status_code=status_code)
