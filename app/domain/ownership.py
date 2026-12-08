from typing import TypeVar

from sqlalchemy.orm import Session

from app import models

T = TypeVar("T")


class NotFound(Exception):
    """Raised when a record doesn't exist or belongs to another user (always a 404)."""


def get_owned(db: Session, model: type[T], id: int, user: models.User) -> T:
    obj = db.get(model, id)
    if obj is None or getattr(obj, "user_id", None) != user.id:
        raise NotFound(f"{model.__name__} {id} not found")
    return obj
