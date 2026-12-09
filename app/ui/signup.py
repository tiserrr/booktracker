"""Sign-up and password reset through one-time links.

The secret travels in the URL fragment (/join#secret, /reset#secret), which browsers never send to the server.
static/js/link.js moves it into sessionStorage and posts it with the forms, so it never reaches a log or a page.
"""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.auth import RateLimiter, hash_password, set_session_cookie
from app.db import get_db
from app.domain.accounts import (
    UsernameTaken,
    normalize_username,
    password_error,
    register_user,
    username_error,
)
from app.domain.activity import log_event
from app.domain.links import consume, find_active
from app.security import client_ip

router = APIRouter()

BAD_LINK = "This link doesn't work. Ask the person who sent it for a new one."
TOO_MANY_SIGNUPS = "Too many sign-ups from this network. Try again later."
JOIN_KINDS = {"setup", "invite"}


def _page(request: Request, template: str, state: str, status: int = 200, **ctx):
    return request.app.state.templates.TemplateResponse(
        request, template, {"state": state, "bad_message": BAD_LINK, **ctx}, status_code=status)


def _limiter(request: Request) -> RateLimiter:
    return request.app.state.link_limiter


def record_bad(request: Request, db: Session, ip: str) -> None:
    """Count a bad link or trap hit for this IP; log once, on the attempt that gets it blocked."""
    limiter = _limiter(request)
    was_blocked = limiter.blocked(ip)
    limiter.fail(ip)
    if not was_blocked and limiter.blocked(ip):
        log_event(db, "ip_blocked", target=ip, detail=f"{limiter.limit} bad links or trap hits")
        db.commit()


def bad_link(request: Request, db: Session, ip: str, template: str = "join.html"):
    record_bad(request, db, ip)
    return _page(request, template, "bad", status=404)


def _admin_exists(db: Session) -> bool:
    return db.scalar(select(models.User.id).where(models.User.is_admin.is_(True))) is not None


def find_join_link(db: Session, secret: str) -> models.AuthLink | None:
    link = find_active(db, secret, JOIN_KINDS)
    if link is not None and link.kind == "setup" and _admin_exists(db):
        return None
    return link


@router.get("/join")
def join_page(request: Request):
    return _page(request, "join.html", "checking")


@router.post("/join/check")
def join_check(request: Request, secret: str = Form(""), db: Session = Depends(get_db)):
    ip = client_ip(request)
    link = None if _limiter(request).blocked(ip) else find_join_link(db, secret)
    if link is None:
        record_bad(request, db, ip)
        return JSONResponse({"ok": False}, status_code=404)
    return {"ok": True, "kind": link.kind}


@router.post("/join")
def join(request: Request, secret: str = Form(""), username: str = Form(""), display_name: str = Form(""),
         password: str = Form(""), repeat: str = Form(""), timezone: str = Form(""), website: str = Form(""),
         db: Session = Depends(get_db)):
    ip = client_ip(request)
    if _limiter(request).blocked(ip) or website:
        return bad_link(request, db, ip)
    link = find_join_link(db, secret)
    if link is None:
        return bad_link(request, db, ip)
    signups: RateLimiter = request.app.state.signup_limiter
    if signups.blocked(ip):
        return _page(request, "join.html", "form", status=429, error=TOO_MANY_SIGNUPS, kind=link.kind,
                     username=username, display_name=display_name)

    name = normalize_username(username)
    error = username_error(name) or password_error(password, name)
    if error is None and password != repeat:
        error = "The passwords don't match."
    if error is None and not display_name.strip():
        error = "Add the name you'd like to be greeted by."
    user = None
    if error is None:
        try:
            user = register_user(db, name, display_name, password, timezone, is_admin=link.kind == "setup")
        except UsernameTaken:
            error = "That username is taken."
    if error is not None:
        db.rollback()
        return _page(request, "join.html", "form", status=400, error=error, kind=link.kind,
                     username=name or username, display_name=display_name)
    if not consume(db, link, user):
        db.rollback()
        return bad_link(request, db, ip)
    log_event(db, f"{link.kind}_used", actor=user, target=f"link {link.id}")
    db.commit()
    signups.fail(ip)
    resp = RedirectResponse("/", status_code=303)
    set_session_cookie(request, resp, user)
    return resp


# ---- password reset ----

def _find_reset(db: Session, secret: str) -> models.AuthLink | None:
    link = find_active(db, secret, {"reset"})
    return link if link is not None and link.for_user is not None else None


@router.get("/reset")
def reset_page(request: Request):
    return _page(request, "reset.html", "checking")


@router.post("/reset/check")
def reset_check(request: Request, secret: str = Form(""), db: Session = Depends(get_db)):
    ip = client_ip(request)
    link = None if _limiter(request).blocked(ip) else _find_reset(db, secret)
    if link is None:
        record_bad(request, db, ip)
        return JSONResponse({"ok": False}, status_code=404)
    return {"ok": True, "kind": "reset", "username": link.for_user.username}


@router.post("/reset")
def reset(request: Request, secret: str = Form(""), password: str = Form(""), repeat: str = Form(""),
          website: str = Form(""), db: Session = Depends(get_db)):
    ip = client_ip(request)
    if _limiter(request).blocked(ip) or website:
        return bad_link(request, db, ip, "reset.html")
    link = _find_reset(db, secret)
    if link is None:
        return bad_link(request, db, ip, "reset.html")
    user = link.for_user
    error = password_error(password, user.username)
    if error is None and password != repeat:
        error = "The passwords don't match."
    if error is not None:
        return _page(request, "reset.html", "form", status=400, error=error, username=user.username)
    if not consume(db, link, user):
        db.rollback()
        return bad_link(request, db, ip, "reset.html")
    user.password_hash = hash_password(password)  # every other device's cookie stops working
    log_event(db, "reset_used", actor=user, target=f"link {link.id}")
    db.commit()
    resp = RedirectResponse("/", status_code=303)
    set_session_cookie(request, resp, user)
    return resp
