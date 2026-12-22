from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import models
from app.domain.ownership import get_owned

Kind = Literal["fiction", "nonfiction"]
Format = Literal["paper", "ebook", "audio"]
Unit = Literal["pages", "percent", "minutes"]
Shelf = Literal["reading", "want", "finished", "paused", "abandoned"]
Action = Literal["pause", "resume", "finish", "abandon"]


class InvalidTransition(Exception):
    pass


class BookIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    authors: str = ""
    kind: Kind
    total_pages: int | None = Field(default=None, gt=0)
    total_minutes: int | None = Field(default=None, gt=0)
    format: Format | None = None
    isbn: str | None = None
    publisher: str | None = None
    series_name: str | None = None
    series_number: float | None = Field(default=None, ge=0)
    cover_url: str | None = None

    @field_validator("title", "authors", "series_name", "isbn", "publisher", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v


def valid_rating(rating: float | None) -> float | None:
    if rating is None:
        return None
    if not (0.5 <= rating <= 5) or (rating * 2) != int(rating * 2):
        raise ValueError("Rating must be 0.5 to 5 in half steps")
    return rating


def _series(db: Session, user: models.User, name: str | None) -> models.Series | None:
    if not name:
        return None
    key = name.casefold()
    for s in db.scalars(select(models.Series).where(models.Series.user_id == user.id)):
        if s.name.casefold() == key:
            return s
    s = models.Series(user_id=user.id, name=name)
    db.add(s)
    db.flush()
    return s


def _apply(db: Session, user: models.User, book: models.Book, data: BookIn) -> None:
    fields = data.model_dump(exclude={"series_name", "cover_url"})
    for k, v in fields.items():
        setattr(book, k, v)
    s = _series(db, user, data.series_name)
    book.series_id = s.id if s else None
    if s is None:
        book.series_number = None


def create_book(db: Session, user: models.User, data: BookIn) -> models.Book:
    book = models.Book(user_id=user.id, title=data.title, kind=data.kind, tags=[])
    _apply(db, user, book, data)
    db.add(book)
    db.commit()
    return book


def update_book(db: Session, user: models.User, book_id: int, data: BookIn) -> models.Book:
    book = get_owned(db, models.Book, book_id, user)
    _apply(db, user, book, data)
    db.commit()
    return book


def delete_book(db: Session, user: models.User, book_id: int) -> None:
    db.delete(get_owned(db, models.Book, book_id, user))
    db.commit()


def default_unit(book: models.Book) -> Unit:
    return "minutes" if book.format == "audio" else "pages"


def start_read(db: Session, user: models.User, book_id: int, started_on: date, unit: Unit | None = None) -> models.Read:
    book = get_owned(db, models.Book, book_id, user)
    read = models.Read(user_id=user.id, book_id=book.id, status="reading",
                       progress_unit=unit or default_unit(book), started_on=started_on, source="app")
    db.add(read)
    db.commit()
    return read


class BackfillError(ValueError):
    pass


def backfill_values(current: float, days: int) -> list[float]:
    """Running progress for each of `days` days, spread evenly and ending exactly on `current`."""
    return [round(current * i / days) for i in range(1, days)] + [current]


def check_backfill(started_on: date, current: float | None, today: date) -> None:
    """current is None when they haven't said where they are: only the date is checked."""
    if started_on > today:
        raise BackfillError("The start date can't be in the future")
    if current is not None and not current > 0:
        raise BackfillError("Enter where you are now, above 0")


def start_read_backfilled(db: Session, user: models.User, book_id: int, started_on: date, current: float,
                          today: date) -> models.Read:
    """Start a read that began on `started_on`, logging even progress for each day before today.

    A read started today gets a single session today instead.
    """
    check_backfill(started_on, current, today)
    book = get_owned(db, models.Book, book_id, user)
    read = models.Read(user_id=user.id, book_id=book.id, status="reading", progress_unit=default_unit(book),
                       started_on=started_on, source="app")
    days = (today - started_on).days
    dates = [started_on + timedelta(days=i) for i in range(days)] or [today]
    for day, value in zip(dates, backfill_values(current, len(dates))):
        read.sessions.append(models.ReadingSession(user_id=user.id, date=day, progress_end=value, source="backfill"))
    db.add(read)
    db.commit()
    return read


_ALLOWED: dict[str, set[str]] = {
    "pause": {"reading"},
    "resume": {"paused"},
    "finish": {"reading", "paused"},
    "abandon": {"reading", "paused"},
}
_RESULT = {"pause": "paused", "resume": "reading", "finish": "finished", "abandon": "abandoned"}


def change_read_status(db: Session, user: models.User, read_id: int, action: Action, on: date,
                       rating: float | None = None) -> models.Read:
    read = get_owned(db, models.Read, read_id, user)
    if read.status not in _ALLOWED[action]:
        raise InvalidTransition(f"Can't {action} a {read.status} read")
    read.status = _RESULT[action]
    if action in ("finish", "abandon"):
        read.finished_on = on
    if action == "finish":
        read.rating = valid_rating(rating)
    db.commit()
    return read


def latest_read(book: models.Book) -> models.Read | None:
    if not book.reads:
        return None
    return max(book.reads, key=lambda r: (r.started_on or date.min, r.created_at, r.id))


def shelf(book: models.Book) -> Shelf:
    r = latest_read(book)
    return "want" if r is None else r.status  # type: ignore[return-value]


def search_books(db: Session, user: models.User, q: str, shelf_filter: str | None,
                 with_progress: bool = False) -> list[models.Book]:
    """with_progress also loads the logged progress of every read (not the retellings), for read summaries."""
    reads = selectinload(models.Book.reads)
    if with_progress:
        s = models.ReadingSession
        reads = reads.selectinload(models.Read.sessions).load_only(s.read_id, s.date, s.progress_end, s.created_at)
    books = db.scalars(
        select(models.Book).where(models.Book.user_id == user.id)
        .options(reads, selectinload(models.Book.series))
        .order_by(models.Book.updated_at.desc())
    ).all()
    needle = q.strip().casefold()
    out = []
    for b in books:
        if needle:
            hay = " ".join([b.title, b.authors or "", b.series.name if b.series else ""]).casefold()
            if needle not in hay:
                continue
        if shelf_filter == "paused_abandoned":
            if shelf(b) not in ("paused", "abandoned"):
                continue
        elif shelf_filter and shelf(b) != shelf_filter:
            continue
        out.append(b)
    return out
