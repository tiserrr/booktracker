from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import models
from app.auth import current_user
from app.db import get_db
from app.domain import preferences, timer
from app.domain.ownership import NotFound

router = APIRouter(prefix="/timer")


class StartIn(BaseModel):
    read_id: int


def tracking_user(user: models.User = Depends(current_user), db: Session = Depends(get_db)) -> models.User:
    if not preferences.get_prefs(db, user).track_reading_time:
        raise HTTPException(404, "Reading time tracking is off")
    return user


def timer_out(tm: models.Timer | None) -> dict:
    if tm is None:
        return {"active": False}
    now = timer._now()
    return {"active": True, "read_id": tm.read_id, "started_at": timer.aware(tm.started_at).isoformat(),
            "paused": tm.paused_at is not None, "elapsed_seconds": timer.elapsed_seconds(tm, now),
            "forgotten": timer.is_forgotten(tm, now)}


def _guard(fn):
    try:
        return fn()
    except NotFound:
        raise HTTPException(404, "Read not found")
    except timer.NoTimer as e:
        raise HTTPException(409, str(e))
    except timer.TimerConflict as e:
        raise HTTPException(409, {"message": str(e), "read_id": e.read_id})


@router.get("")
def get(user: models.User = Depends(tracking_user), db: Session = Depends(get_db)):
    return timer_out(timer.get_timer(db, user))


@router.post("/start")
def start(data: StartIn, user: models.User = Depends(tracking_user), db: Session = Depends(get_db)):
    return timer_out(_guard(lambda: timer.start_timer(db, user, data.read_id, timer._now())))


@router.post("/pause")
def pause(user: models.User = Depends(tracking_user), db: Session = Depends(get_db)):
    return timer_out(_guard(lambda: timer.pause_timer(db, user, timer._now())))


@router.post("/resume")
def resume(user: models.User = Depends(tracking_user), db: Session = Depends(get_db)):
    return timer_out(_guard(lambda: timer.resume_timer(db, user, timer._now())))


@router.post("/stop")
def stop(user: models.User = Depends(tracking_user), db: Session = Depends(get_db)):
    read_id, seconds = _guard(lambda: timer.stop_timer(db, user, timer._now()))
    return {"read_id": read_id, "seconds": seconds}


@router.post("/discard", status_code=204)
def discard(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    timer.discard_timer(db, user)
    return Response(status_code=204)
