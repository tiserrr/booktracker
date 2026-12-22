"""The Record / Log progress screen and the reading-timer controls."""
import math
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.auth import current_user
from app.db import get_db
from app.domain import sessions
from app.domain import timer as timer_domain
from app.domain.ownership import NotFound
from app.domain.preferences import PrefsIn, get_prefs, update_prefs, user_today
from app.domain.progress import last_progress
from app.domain.sessions import SessionIn
from app.ui.format import fmt_duration
from app.ui.render import render, timer_state
from app.ui.when import WhenError, parse_when

router = APIRouter()

TYPED_FIELDS = ("progress_end", "progress_h", "progress_m", "retelling_text", "duration_minutes", "when", "on")


def _reading(db: Session, user: models.User) -> list[models.Read]:
    reads = db.scalars(select(models.Read).where(models.Read.user_id == user.id, models.Read.status == "reading")).all()
    return sorted(reads, key=lambda r: r.book.title.casefold())


def _last_used(db: Session, user: models.User, reads: list[models.Read]) -> models.Read | None:
    ids = {r.id for r in reads}
    latest = db.scalars(
        select(models.ReadingSession).where(models.ReadingSession.user_id == user.id,
                                            models.ReadingSession.read_id.in_(ids))
        .order_by(models.ReadingSession.date.desc(), models.ReadingSession.created_at.desc(),
                  models.ReadingSession.id.desc()).limit(1)
    ).first()
    if latest is not None:
        return next(r for r in reads if r.id == latest.read_id)
    return reads[0] if reads else None


def _position(read: models.Read) -> float | None:
    """Where the reader stopped, in the read's unit: the last logged position, or where a midway start began.
    Position 0 counts as none."""
    last = last_progress(read.sessions)
    return (read.start_value if last is None else last) or None


def _page(request, db, user, *, selected_id=None, duration=None, values=None, error=None, notice=None,
          status_code=200):
    reads = _reading(db, user)
    by_id = {r.id: r for r in reads}
    timer = timer_state(db, user, get_prefs(db, user))
    selected = by_id.get(selected_id) or by_id.get(timer and timer["read_id"]) or _last_used(db, user, reads)
    return render(request, db, user, "record.html", "record", status_code=status_code,
                  reads=reads, selected=selected, stopped={r.id: _position(r) for r in reads},
                  duration_minutes=round(duration / 60) if duration else None,
                  values=values or {}, error=error, notice=notice, has_record_form=bool(reads))


@router.get("/record", response_class=HTMLResponse)
def record_page(request: Request, read: int | None = None, duration: int | None = None, mode: str | None = None,
                user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    if mode in ("talk", "write") and (mode == "write" or request.app.state.settings.voice_enabled):
        update_prefs(db, user, PrefsIn(retelling_input_mode=mode), request.app.state.settings.voice_enabled)
    return _page(request, db, user, selected_id=read, duration=duration)


def _float(v) -> float | None:
    v = (v or "").strip().replace(",", ".")
    if not v:
        return None
    f = float(v)
    if not math.isfinite(f):
        raise ValueError("not a finite number")
    return f


@router.post("/record")
async def save(request: Request, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    prefs = get_prefs(db, user)
    form = await request.form()
    values = {k: form.get(k) or "" for k in TYPED_FIELDS}
    if form.get("timer"):
        return _timer_button(request, db, user, form, values)
    read_id = None
    try:
        read_id = int(form.get("read_id") or 0)
        today = user_today(prefs)
        day = parse_when(form, today)
        if form.get("progress_h") or form.get("progress_m"):
            progress = (_float(form.get("progress_h")) or 0) * 60 + (_float(form.get("progress_m")) or 0)
        else:
            progress = _float(form.get("progress_end"))
        minutes = _float(form.get("duration_minutes"))
        duration = round(minutes * 60) if minutes is not None and prefs.track_reading_time else None
        # Saving straight from the form while this book's timer runs: use the timer's time and stop it.
        running = timer_domain.get_timer(db, user) if prefs.track_reading_time and minutes is None else None
        # A log for another day leaves the timer alone, unless that's the day the timer was started.
        if (running is not None and running.read_id == read_id
                and day in (today, timer_state(db, user, prefs)["started_on"])):
            duration = timer_domain.elapsed_seconds(running, timer_domain._now()) or None
        else:
            running = None
        data = SessionIn(
            read_id=read_id, date=day, progress_end=progress,
            duration_seconds=duration,
            retelling_text=form.get("retelling_text") if prefs.retellings_enabled else None,
            retelling_source="typed",
        )
        s, warnings = sessions.create_session(db, user, data)
        if running is not None:
            timer_domain.discard_timer(db, user)
    except NotFound:
        raise HTTPException(404, "Not found")
    except (sessions.EmptySession, WhenError) as e:
        return _page(request, db, user, selected_id=read_id, values=values, error=str(e), status_code=422)
    except (ValueError, ValidationError):
        return _page(request, db, user, selected_id=read_id or None, values=values,
                     error="Check the numbers: progress and time can't be negative", status_code=422)
    # Saved either way; warnings (e.g. past the last page) are shown on the book page, non-blocking.
    query = urlencode([("saved", 1)] + [("notice", w) for w in warnings])
    return RedirectResponse(f"/books/{s.read.book_id}?{query}", status_code=303)


# ---- timer controls ------------------------------------------------------------------

def _timer_button(request: Request, db: Session, user: models.User, form, values: dict):
    """A timer button on the Record page. It sends the whole form, so the page comes back with all of it."""
    try:
        chosen = int(form.get("read_id") or 0)
    except ValueError:
        chosen = 0
    action, now = form.get("timer"), timer_domain._now()
    state = timer_state(db, user, get_prefs(db, user))
    notice = error = None
    if not get_prefs(db, user).track_reading_time:
        pass  # turned off since the page was opened
    elif action == "start":
        try:
            timer_domain.start_timer(db, user, chosen, now)
        except NotFound:
            error = "Choose a book to time"
        except timer_domain.TimerConflict:
            pass  # already running: just show it
    elif state is None:
        pass  # stopped elsewhere since the page was opened
    elif action == "pause":
        timer_domain.pause_timer(db, user, now)
    elif action == "resume":
        timer_domain.resume_timer(db, user, now)
    elif action == "discard":
        timer_domain.discard_timer(db, user)
    elif action == "stop":
        read_id, seconds = timer_domain.stop_timer(db, user, now)
        minutes = round(seconds / 60)
        timed = f"{fmt_duration(minutes * 60) or '0 min'} timed for {state['book'].title}"
        if values["duration_minutes"].strip():
            notice = f"Timer stopped: {timed}. The minutes you typed are kept."
        else:
            values["duration_minutes"] = str(minutes)
            if read_id != chosen:
                notice = f"Timer stopped: {timed}, not for the book chosen here."
    elif action == "save":
        s = _save_timer(db, user, state)
        typed = any(v.strip() for k, v in values.items() if k != "when")
        if s is not None and not typed:
            return RedirectResponse(f"/books/{s.read.book_id}?saved=1", status_code=303)
        if s is not None:
            notice = f"Saved {fmt_duration(s.duration_seconds)} for {s.read.book.title}."
    return _page(request, db, user, selected_id=chosen, values=values, error=error, notice=notice)


def _save_timer(db: Session, user: models.User, state: dict) -> models.ReadingSession | None:
    """Stop the timer into a time-only session dated the day it started. None if no time had passed."""
    read_id, seconds = timer_domain.stop_timer(db, user, timer_domain._now())
    if seconds <= 0:
        return None
    s, _ = sessions.create_session(db, user, SessionIn(read_id=read_id, date=state["started_on"],
                                                       duration_seconds=seconds))
    return s


# The routes below serve the forgotten-timer dialog on every other page (stop, save, discard),
# and Record pages opened before the buttons above existed (start, pause, resume).

def _tracking(user: models.User = Depends(current_user), db: Session = Depends(get_db)) -> models.User:
    if not get_prefs(db, user).track_reading_time:
        raise HTTPException(404, "Reading time tracking is off")
    return user


def _back(request: Request, fallback: str = "/record") -> RedirectResponse:
    ref = request.headers.get("referer", "")
    host = request.headers.get("host", "")
    path = ref.split(host, 1)[1] if host and host in ref else ""
    return RedirectResponse(path if path.startswith("/") and not path.startswith("//") else fallback, status_code=303)


@router.post("/record/timer/start")
async def timer_start(request: Request, user: models.User = Depends(_tracking), db: Session = Depends(get_db)):
    form = await request.form()
    try:
        timer_domain.start_timer(db, user, int(form.get("read_id") or 0), timer_domain._now())
    except NotFound:
        raise HTTPException(404, "Not found")
    except timer_domain.TimerConflict:
        pass  # already running: just show it
    return RedirectResponse("/record", status_code=303)


@router.post("/record/timer/pause")
def timer_pause(request: Request, user: models.User = Depends(_tracking), db: Session = Depends(get_db)):
    try:
        timer_domain.pause_timer(db, user, timer_domain._now())
    except timer_domain.NoTimer:
        pass
    return _back(request)


@router.post("/record/timer/resume")
def timer_resume(request: Request, user: models.User = Depends(_tracking), db: Session = Depends(get_db)):
    try:
        timer_domain.resume_timer(db, user, timer_domain._now())
    except timer_domain.NoTimer:
        pass
    return _back(request)


@router.post("/record/timer/stop")
def timer_stop(user: models.User = Depends(_tracking), db: Session = Depends(get_db)):
    """Stop and open the record form with the time filled in (also the forgotten timer's "Edit time")."""
    try:
        read_id, seconds = timer_domain.stop_timer(db, user, timer_domain._now())
    except timer_domain.NoTimer:
        return RedirectResponse("/record", status_code=303)
    return RedirectResponse(f"/record?{urlencode({'read': read_id, 'duration': seconds})}", status_code=303)


@router.post("/record/timer/save")
def timer_save(user: models.User = Depends(_tracking), db: Session = Depends(get_db)):
    """The forgotten timer's "Save as …": a time-only session dated the day the timer started."""
    prefs = get_prefs(db, user)
    state = timer_state(db, user, prefs)
    if state is None:
        return RedirectResponse("/record", status_code=303)
    s = _save_timer(db, user, state)
    if s is not None:
        return RedirectResponse(f"/books/{s.read.book_id}?saved=1", status_code=303)
    return RedirectResponse("/record", status_code=303)


@router.post("/record/timer/discard")
def timer_discard(request: Request, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    timer_domain.discard_timer(db, user)
    return _back(request)
