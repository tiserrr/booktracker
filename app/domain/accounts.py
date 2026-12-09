"""Account rules shared by every sign-up path: usernames, passwords, time zones, creating the user."""
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.auth import hash_password

USERNAME_RE = re.compile(r"[a-z0-9._-]{3,32}")
PASSWORD_MIN, PASSWORD_MAX = 10, 256
DEFAULT_TZ = "Europe/Warsaw"


class UsernameTaken(ValueError):
    pass


def normalize_username(raw: str) -> str:
    return (raw or "").strip().lower()


def username_error(username: str) -> str | None:
    if not USERNAME_RE.fullmatch(username or ""):
        return "Usernames are 3–32 characters: letters, digits, dot, dash or underscore."
    return None


def password_error(password: str, username: str) -> str | None:
    if len(password) < PASSWORD_MIN:
        return "The password needs at least 10 characters."
    if len(password) > PASSWORD_MAX:
        return "The password is too long."
    if password.strip().lower() == normalize_username(username):
        return "The password can't be the same as the username."
    return None


def safe_timezone(raw: str | None) -> str:
    if not raw or len(raw) > 64 or ".." in raw or raw.startswith("/"):
        return DEFAULT_TZ
    try:
        ZoneInfo(raw)
    except (ZoneInfoNotFoundError, ValueError):
        return DEFAULT_TZ
    return raw


def register_user(db: Session, username: str, display_name: str, password: str, timezone: str,
                  is_admin: bool = False) -> models.User:
    """Create an active user with default preferences. The caller validates the inputs and commits."""
    name = normalize_username(username)
    if db.scalar(select(models.User.id).where(models.User.username == name)) is not None:
        raise UsernameTaken(name)
    user = models.User(username=name, display_name=display_name.strip()[:100] or name,
                       password_hash=hash_password(password), is_admin=is_admin)
    db.add(user)
    db.flush()
    db.add(models.UserPreferences(user_id=user.id, retellings_enabled=False, retelling_input_mode="write",
                                  retelling_language="uk", track_reading_time=False,
                                  timezone=safe_timezone(timezone), yearly_goals={}))
    return user
