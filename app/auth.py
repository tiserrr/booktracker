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

COOKIE = "bt_session"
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

    def _prune(self, key: str, now: float) -> deque[float]:
        q = self._fails[key]
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def blocked(self, key: str) -> bool:
        return len(self._prune(key, time.monotonic())) >= self.limit

    def fail(self, key: str) -> None:
        self._fails[key].append(time.monotonic())

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)


def _signer(request: Request) -> TimestampSigner:
    return TimestampSigner(request.app.state.settings.secret_key, salt="bt-session")


def _user_from_cookie(request: Request, db: Session) -> models.User | None:
    raw = request.cookies.get(COOKIE)
    if not raw:
        return None
    try:
        uid = int(_signer(request).unsign(raw, max_age=MAX_AGE).decode())
    except (BadSignature, ValueError):
        return None
    return db.get(models.User, uid)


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
    limiter: RateLimiter = request.app.state.rate_limiter
    if limiter.blocked(key):
        return request.app.state.templates.TemplateResponse(
            request, "login.html", {"next": safe_next(next), "error": "Too many attempts. Try again in 15 minutes."},
            status_code=429)
    user = db.scalar(select(models.User).where(models.User.username == key))
    if user is None or not verify_password(password, user.password_hash):
        limiter.fail(key)
        return request.app.state.templates.TemplateResponse(
            request, "login.html", {"next": safe_next(next), "error": "Wrong username or password."})
    limiter.reset(key)
    resp = RedirectResponse(safe_next(next), status_code=303)
    resp.set_cookie(COOKIE, _signer(request).sign(str(user.id)).decode(), max_age=MAX_AGE, httponly=True,
                    secure=request.app.state.settings.secure_cookies, samesite="lax")
    return resp


@router.post("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE)
    return resp
