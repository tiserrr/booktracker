"""Admin page: invite links, users and their reset links, and the activity log.

Everything here answers 404 to anyone who isn't the admin, so the page can't be discovered.
"""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.auth import _user_from_cookie
from app.db import get_db
from app.domain.activity import log_event, recent_events
from app.domain.links import create_link, link_state, link_url, revoke
from app.ui.render import render

router = APIRouter()

EVENT_LABELS = {
    "setup_link_created": "Setup link created",
    "setup_used": "Admin account created",
    "invite_created": "Invite created",
    "invite_revoked": "Invite revoked",
    "invite_used": "Invite used",
    "reset_link_created": "Reset link created",
    "reset_used": "Password reset",
    "ip_blocked": "Visitor blocked after bad links",
}


def admin_user(request: Request, db: Session = Depends(get_db)) -> models.User:
    user = _user_from_cookie(request, db)
    if user is None or not user.is_admin:
        raise HTTPException(404)
    return user


def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def _page(request: Request, db: Session, admin: models.User, **ctx):
    invites = list(db.scalars(select(models.AuthLink).where(models.AuthLink.kind == "invite")
                              .order_by(models.AuthLink.created_at.desc(), models.AuthLink.id.desc()).limit(100)))
    users = list(db.scalars(select(models.User).order_by(models.User.created_at, models.User.id)))
    return render(request, db, admin, "admin.html", "account",
                  invites=[(i, link_state(i)) for i in invites], users=users,
                  events=recent_events(db, 50), event_labels=EVENT_LABELS, **ctx)


@router.get("/admin")
def admin_page(request: Request, admin: models.User = Depends(admin_user), db: Session = Depends(get_db)):
    return _page(request, db, admin)


@router.post("/admin/invites")
def create_invite(request: Request, note: str = Form(""), admin: models.User = Depends(admin_user),
                  db: Session = Depends(get_db)):
    link, secret = create_link(db, "invite", created_by=admin, note=note[:100])
    log_event(db, "invite_created", actor=admin, target=f"link {link.id}", detail=link.note)
    db.commit()
    return _page(request, db, admin, new_link={"url": link_url(_base(request), "invite", secret),
                                              "label": "Invite link", "expires": "7 days"})


@router.post("/admin/invites/{link_id}/revoke")
def revoke_invite(link_id: int, admin: models.User = Depends(admin_user), db: Session = Depends(get_db)):
    link = db.get(models.AuthLink, link_id)
    if link is None or link.kind != "invite":
        raise HTTPException(404)
    revoke(db, link)
    log_event(db, "invite_revoked", actor=admin, target=f"link {link.id}")
    db.commit()
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/users/{user_id}/reset-link")
def create_reset(request: Request, user_id: int, admin: models.User = Depends(admin_user),
                 db: Session = Depends(get_db)):
    target = db.get(models.User, user_id)
    if target is None:
        raise HTTPException(404)
    _link, secret = create_link(db, "reset", created_by=admin, for_user=target)
    log_event(db, "reset_link_created", actor=admin, target=f"user {target.id}", detail=target.username)
    db.commit()
    return _page(request, db, admin, new_link={"url": link_url(_base(request), "reset", secret),
                                              "label": f"Reset link for {target.username}", "expires": "24 hours"})
