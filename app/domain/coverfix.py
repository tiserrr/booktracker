"""One-off: find covers for books that have none, from Open Library and Google Books.

Only clear matches are saved: same ISBN, or same title (subtitle ignored) and the author's surname.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import models
from app.domain.booksearch import search_all
from app.domain.googlebooks import MIN_COVER_BYTES
from app.domain.openlibrary import BookCandidate, download_cover


@dataclass
class CoverReport:
    found: int = 0
    skipped: list[str] = field(default_factory=list)


def _digits(isbn: str | None) -> str:
    return re.sub(r"[^\dXx]", "", isbn or "").upper()


def _title(t: str) -> str:
    return re.sub(r"[\W_]+", "", t.split(":")[0].casefold())


def is_match(book: models.Book, c: BookCandidate) -> bool:
    if book.isbn and _digits(book.isbn) == _digits(c.isbn):
        return True
    if not _title(book.title) or _title(book.title) != _title(c.title):
        return False
    first = (book.authors or "").split(",")[0].strip()
    return not first or first.split()[-1].casefold() in c.authors.casefold()


def _queries(book: models.Book) -> list[str]:
    first = (book.authors or "").split(",")[0].strip()
    return ([_digits(book.isbn)] if book.isbn else []) + [f"{book.title} {first}".strip()]


def fix_covers(db: Session, user: models.User, data_dir: Path, client: httpx.Client, api_key: str | None,
               dry_run: bool) -> CoverReport:
    rep = CoverReport()
    books = db.scalars(select(models.Book).where(models.Book.user_id == user.id, models.Book.cover_path.is_(None))
                       .order_by(models.Book.id)).all()
    for book in books:
        rel = None
        for q in _queries(book):
            for c in search_all(q, client, api_key):
                if not c.cover_url or not is_match(book, c):
                    continue
                if dry_run:
                    rel = c.cover_url
                else:
                    min_bytes = MIN_COVER_BYTES if "books.google.com" in c.cover_url else 0
                    rel = download_cover(c.cover_url, data_dir, user.id, client, min_bytes)
                if rel:
                    break
            if rel:
                break
        if rel is None:
            rep.skipped.append(f"{book.title} — {book.authors}" if book.authors else book.title)
            continue
        rep.found += 1
        if not dry_run:
            # A fetched cover is not a user edit: keep updated_at so it doesn't lock the book for imports.
            db.execute(update(models.Book).where(models.Book.id == book.id)
                       .values(cover_path=rel, updated_at=book.updated_at))
            db.commit()
    return rep
