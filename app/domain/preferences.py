from datetime import date, datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from app import models


def _now() -> datetime:
    return datetime.now(timezone.utc)


def user_zone(prefs: models.UserPreferences) -> ZoneInfo:
    return ZoneInfo(prefs.timezone or "Europe/Warsaw")


def user_now(prefs: models.UserPreferences, now: datetime | None = None) -> datetime:
    return (now or _now()).astimezone(user_zone(prefs))


def user_today(prefs: models.UserPreferences, now: datetime | None = None) -> date:
    return user_now(prefs, now).date()


class PrefsIn(BaseModel):
    retellings_enabled: bool | None = None
    retelling_input_mode: Literal["write", "talk"] | None = None
    retelling_language: Literal["uk", "en", "pl"] | None = None
    track_reading_time: bool | None = None
    timezone: str | None = None
    yearly_goals: dict[str, int] | None = None

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        if v is not None:
            try:
                ZoneInfo(v)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError("Unknown time zone")
        return v

    @field_validator("yearly_goals")
    @classmethod
    def _goals(cls, v):
        if v is not None:
            for year, goal in v.items():
                if not year.isdigit() or len(year) != 4 or goal < 1 or goal > 1000:
                    raise ValueError("Goals are {year: books} with 1–1000 books")
        return v


class TalkUnavailable(ValueError):
    pass


def get_prefs(db: Session, user: models.User) -> models.UserPreferences:
    prefs = db.get(models.UserPreferences, user.id)
    if prefs is None:
        prefs = models.UserPreferences(user_id=user.id, retellings_enabled=False, retelling_input_mode="write",
                                       retelling_language="uk", track_reading_time=False,
                                       timezone="Europe/Warsaw", yearly_goals={})
        db.add(prefs)
        db.commit()
    return prefs


def update_prefs(db: Session, user: models.User, changes: PrefsIn, voice_enabled: bool) -> models.UserPreferences:
    if changes.retelling_input_mode == "talk" and not voice_enabled:
        raise TalkUnavailable("Voice input isn't available yet")
    prefs = get_prefs(db, user)
    for k, v in changes.model_dump(exclude_none=True).items():
        if k == "yearly_goals":
            v = {**(prefs.yearly_goals or {}), **v}
        setattr(prefs, k, v)
    db.commit()
    return prefs


def prefs_out(p: models.UserPreferences) -> dict:
    return {
        "retellings_enabled": p.retellings_enabled, "retelling_input_mode": p.retelling_input_mode,
        "retelling_language": p.retelling_language, "track_reading_time": p.track_reading_time,
        "timezone": p.timezone, "yearly_goals": dict(p.yearly_goals or {}),
    }
