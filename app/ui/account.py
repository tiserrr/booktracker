"""Account → Preferences: feature toggles, language, goal, time zone, password."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app import models
from app.auth import current_user, hash_password, set_session_cookie, verify_password
from app.db import get_db
from app.domain.accounts import password_error
from app.domain.preferences import PrefsIn, get_prefs, update_prefs, user_today
from app.ui.render import render

router = APIRouter()

TIMEZONES = ["Europe/Warsaw", "Europe/Kyiv", "Europe/London", "Europe/Berlin", "Europe/Lisbon", "Europe/Istanbul",
             "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "America/Toronto",
             "Asia/Dubai", "Asia/Tokyo", "Asia/Singapore", "Australia/Sydney", "UTC"]
LANGUAGES = [("uk", "Ukrainian"), ("en", "English"), ("pl", "Polish")]


def _page(request, db, user, *, errors=None, pw_error=None, saved=False, status_code=200):
    prefs = get_prefs(db, user)
    year = user_today(prefs).year
    zones = TIMEZONES if prefs.timezone in TIMEZONES else [prefs.timezone, *TIMEZONES]
    return render(request, db, user, "preferences.html", "account", status_code=status_code,
                  year=year, goal=(prefs.yearly_goals or {}).get(str(year)), timezones=zones, languages=LANGUAGES,
                  errors=errors or [], pw_error=pw_error, saved=saved)


@router.get("/account/preferences", response_class=HTMLResponse)
def preferences_page(request: Request, saved: int = 0, user: models.User = Depends(current_user),
                     db: Session = Depends(get_db)):
    return _page(request, db, user, saved=bool(saved))


@router.post("/account/preferences")
async def save_preferences(request: Request, user: models.User = Depends(current_user),
                           db: Session = Depends(get_db)):
    form = await request.form()
    prefs = get_prefs(db, user)
    year = str(user_today(prefs).year)
    retell = form.get("retellings_enabled") == "on"
    goal_raw = (form.get("goal") or "").strip()
    try:
        goal = int(goal_raw) if goal_raw else None
        changes = PrefsIn(
            retellings_enabled=retell,
            track_reading_time=form.get("track_reading_time") == "on",
            # The language select only exists while retellings are on; otherwise keep the stored value.
            retelling_language=(form.get("retelling_language") or None) if retell else None,
            timezone=form.get("timezone") or None,
            yearly_goals={year: goal} if goal is not None else None,
        )
    except (ValueError, ValidationError) as e:
        msgs = []
        for err in (e.errors() if isinstance(e, ValidationError) else []):
            field = err["loc"][0] if err["loc"] else ""
            msgs.append({"yearly_goals": "The goal must be between 1 and 1000 books",
                         "timezone": "Choose a time zone from the list"}.get(field, "Check your settings"))
        db.rollback()
        return _page(request, db, user, errors=msgs or ["The goal must be a whole number"], status_code=422)
    update_prefs(db, user, changes, request.app.state.settings.voice_enabled)
    if goal is None and year in (prefs.yearly_goals or {}):
        prefs.yearly_goals = {k: v for k, v in prefs.yearly_goals.items() if k != year}
        db.commit()
    return RedirectResponse("/account/preferences?saved=1", status_code=303)


@router.post("/account/password")
async def change_password(request: Request, user: models.User = Depends(current_user),
                          db: Session = Depends(get_db)):
    form = await request.form()
    current, new, repeat = (form.get(k) or "" for k in ("current", "new", "repeat"))
    error = None
    if not verify_password(current, user.password_hash):
        error = "Current password is wrong."
    elif (rule := password_error(new, user.username)) is not None:
        error = rule
    elif new != repeat:
        error = "The new passwords don't match."
    if error:
        return _page(request, db, user, pw_error=error, status_code=422)
    user.password_hash = hash_password(new)
    db.commit()
    resp = RedirectResponse("/account/preferences?saved=1", status_code=303)
    set_session_cookie(request, resp, user)  # this device stays signed in; every other cookie is now invalid
    return resp
