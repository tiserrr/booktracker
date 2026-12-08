from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app import models
from app.auth import current_user
from app.db import get_db
from app.domain import preferences, sessions
from app.domain.ownership import NotFound
from app.domain.sessions import SessionIn

router = APIRouter()


def _guard(fn):
    try:
        return fn()
    except NotFound:
        raise HTTPException(404, "Not found")
    except sessions.EmptySession as e:
        raise HTTPException(422, str(e))


@router.post("/sessions", status_code=201)
def create(data: SessionIn, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    s, warnings = _guard(lambda: sessions.create_session(db, user, data))
    return {"session": sessions.session_out(s), "warnings": warnings}


@router.patch("/sessions/{session_id}")
def update(session_id: int, data: sessions.SessionPatch, user: models.User = Depends(current_user),
           db: Session = Depends(get_db)):
    s, warnings = _guard(lambda: sessions.patch_session(db, user, session_id, data))
    return {"session": sessions.session_out(s), "warnings": warnings}


@router.delete("/sessions/{session_id}", status_code=204)
def delete(session_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    _guard(lambda: sessions.delete_session(db, user, session_id))
    return Response(status_code=204)


@router.get("/reads/{read_id}/sessions")
def list_for_read(read_id: int, user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return [sessions.session_out(s) for s in _guard(lambda: sessions.list_sessions(db, user, read_id))]


@router.get("/preferences")
def get_prefs(user: models.User = Depends(current_user), db: Session = Depends(get_db)):
    return preferences.prefs_out(preferences.get_prefs(db, user))


@router.patch("/preferences")
def patch_prefs(data: preferences.PrefsIn, request: Request, user: models.User = Depends(current_user),
                db: Session = Depends(get_db)):
    try:
        p = preferences.update_prefs(db, user, data, request.app.state.settings.voice_enabled)
    except preferences.TalkUnavailable as e:
        raise HTTPException(422, str(e))
    return preferences.prefs_out(p)
