import hashlib
import hmac
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, TimestampSigner
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.db import get_db
from app.security import SESSION_COOKIE, client_ip

COOKIE = SESSION_COOKIE
MAX_AGE = 90 * 24 * 3600
FAIL_LIMIT = 5
FAIL_WINDOW = 15 * 60

_hasher = PasswordHasher()


def hash_password(pw: str) -> str:
    return _hasher.hash(pw)


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, pw)
    except (VerificationError, InvalidHashError):
        return False


def create_user(db: Session, username: str, display_name: str, password: str,
                retellings_enabled: bool = False) -> models.User:
    user = models.User(username=username.strip().lower(), display_name=display_name.strip(),
                       password_hash=hash_password(password))
    db.add(user)
    db.flush()
    db.add(models.UserPreferences(user_id=user.id, retellings_enabled=retellings_enabled,
                                  retelling_input_mode="write", retelling_language="uk",
                                  track_reading_time=False, timezone="Europe/Warsaw", yearly_goals={}))
    db.commit()
    return user


class LoginRequired(Exception):
    def __init__(self, next_path: str):
        self.next_path = next_path


class RateLimiter:
    def __init__(self, limit: int = FAIL_LIMIT, window: int = FAIL_WINDOW):
        self.limit, self.window = limit, window
        self._fails: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str, now: float) -> int:
        q = self._fails.get(key)
        if q is None:
            return 0
        while q and now - q[0] > self.window:
            q.popleft()
        if not q:
            del self._fails[key]  # don't keep an entry for every visitor ever seen
            return 0
        return len(q)

    def blocked(self, key: str) -> bool:
        return self._prune(key, time.monotonic()) >= self.limit

    def fail(self, key: str) -> None:
        # Once blocked, stop recording: a flood can't grow memory or keep sliding its own window.
        if not self.blocked(key):
            self._fails[key].append(time.monotonic())

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)


def _signer(request: Request) -> TimestampSigner:
    return TimestampSigner(request.app.state.settings.secret_key, salt="bt-session")


def _fingerprint(user: models.User) -> str:
    """Changes whenever the password does, so a password change signs out every other device."""
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


def set_session_cookie(request: Request, resp, user: models.User) -> None:
    token = _signer(request).sign(f"{user.id}:{_fingerprint(user)}").decode()
    resp.set_cookie(COOKIE, token, max_age=MAX_AGE, httponly=True,
                    secure=request.app.state.settings.secure_cookies, samesite="lax")


def _user_from_cookie(request: Request, db: Session) -> models.User | None:
    raw = request.cookies.get(COOKIE)
    if not raw:
        return None
    try:
        uid_s, fp = _signer(request).unsign(raw, max_age=MAX_AGE).decode().split(":", 1)
        user = db.get(models.User, int(uid_s))
    except (BadSignature, ValueError):
        return None
    if user is None or not hmac.compare_digest(fp, _fingerprint(user)):
        return None
    return user


def current_user(request: Request, db: Session = Depends(get_db)) -> models.User:
    user = _user_from_cookie(request, db)
    if user is None:
        if request.url.path.startswith("/api/"):
            raise HTTPException(401, "Log in first")
        path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        raise LoginRequired(path)
    return user


def safe_next(next_path: str | None) -> str:
    if next_path and next_path.startswith("/") and not next_path.startswith("//") and "\\" not in next_path:
        return next_path
    return "/"


router = APIRouter()


@router.get("/login")
def login_form(request: Request, next: str = "/"):
    return request.app.state.templates.TemplateResponse(request, "login.html", {"next": safe_next(next)})


@router.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...), next: str = Form("/"),
          db: Session = Depends(get_db)):
    key = username.strip().lower()
    ip = client_ip(request)
    limiter: RateLimiter = request.app.state.rate_limiter
    ip_limiter: RateLimiter = request.app.state.ip_login_limiter
    if ip_limiter.blocked(ip) or limiter.blocked(key):
        return request.app.state.templates.TemplateResponse(
            request, "login.html", {"next": safe_next(next), "error": "Too many attempts. Try again in 15 minutes."},
            status_code=429)
    user = db.scalar(select(models.User).where(models.User.username == key))
    if user is None or not verify_password(password, user.password_hash):
        limiter.fail(key)
        ip_limiter.fail(ip)
        return request.app.state.templates.TemplateResponse(
            request, "login.html", {"next": safe_next(next), "error": "Wrong username or password."})
    limiter.reset(key)
    resp = RedirectResponse(safe_next(next), status_code=303)
    set_session_cookie(request, resp, user)
    return resp


@router.post("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE)
    return resp
