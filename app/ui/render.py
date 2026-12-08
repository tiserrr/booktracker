from fastapi import Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import models
from app.domain.preferences import get_prefs, user_today


def render(request: Request, db: Session, user: models.User, template: str, active: str,
           status_code: int = 200, **ctx) -> HTMLResponse:
    """Render a page inside the shell: adds the user, their prefs, today and the tab bar state."""
    prefs = get_prefs(db, user)
    return request.app.state.templates.TemplateResponse(request, template, {
        "user": user, "prefs": prefs, "active": active, "today": user_today(prefs),
        "nav_center": "record" if prefs.retellings_enabled else "log",
        **ctx,
    }, status_code=status_code)
