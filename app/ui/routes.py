from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app import models
from app.auth import current_user
from app.db import get_db
from app.domain.preferences import get_prefs, user_now

router = APIRouter()


def render(request: Request, db: Session, user: models.User, template: str, active: str, **ctx) -> HTMLResponse:
    """Render a page inside the shell: adds the user, their prefs and the tab bar state."""
    prefs = get_prefs(db, user)
    return request.app.state.templates.TemplateResponse(request, template, {
        "user": user, "prefs": prefs, "active": active,
        "nav_center": "record" if prefs.retellings_enabled else "log",
        **ctx,
    })


def greeting(now: datetime) -> str:
    h = now.hour
    return "Good morning" if 5 <= h < 12 else "Good afternoon" if 12 <= h < 18 else "Evening"


@router.get("/", response_class=HTMLResponse)
def home(request: Request, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return render(request, db, user, "home.html", "home", greeting=greeting(user_now(get_prefs(db, user))))
