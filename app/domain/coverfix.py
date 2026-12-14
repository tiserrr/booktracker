"""One-off: find covers for books that have none, from Open Library and Google Books.

Only clear matches are saved: same ISBN, or nearly the same title (series and subtitle ignored) and a
matching author surname, compared across Cyrillic and Latin letters.
"""
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import models
from app.domain.booksearch import search_all
from app.domain.googlebooks import MIN_COVER_BYTES, search_googlebooks
from app.domain.openlibrary import BookCandidate, download_cover, search_openlibrary


@dataclass
class CoverReport:
    found: int = 0
    skipped: list[str] = field(default_factory=list)


# Ukrainian letters in Latin, so "Бакман" can be compared with "Backman".
_UK = dict(zip("абвгґдеєжзиіїйклмнопрстуфхцчшщьюяыэёъ",
               ["a", "b", "v", "h", "g", "d", "e", "ie", "zh", "z", "y", "i", "i", "i", "k", "l", "m", "n", "o", "p",
                "r", "s", "t", "u", "f", "kh", "ts", "ch", "sh", "shch", "", "iu", "ia", "y", "e", "e", ""]))
TITLE_SIMILARITY = 0.85
SURNAME_SIMILARITY = 0.65


def _digits(isbn: str | None) -> str:
    return re.sub(r"[^\dXx]", "", isbn or "").upper()


def main_title(t: str) -> str:
    """The title without series brackets, subtitle (after ":" or ". ") or a trailing "..."."""
    t = re.sub(r"\([^)]*\)", " ", t).replace("...", " ").replace("…", " ")
    return re.split(r":|\.\s", t)[0].strip()


def _norm(t: str) -> str:
    return re.sub(r"[\W_]+", "", t.casefold())


def _latin(word: str) -> str:
    w = "".join(_UK.get(ch, ch) for ch in word.casefold())
    return re.sub(r"[^a-z]", "", w.replace("c", "k").replace("q", "k").replace("x", "ks").replace("w", "v"))


def _surnames(authors: str) -> set[str]:
    return {_latin(a.split()[-1]) for a in authors.split(",") if a.split()} - {""}


def _authors_match(book_authors: str, cand_authors: str) -> bool:
    mine = _surnames(book_authors)
    if not mine:
        return True
    theirs = {_latin(w) for w in re.split(r"[\s,.]+", cand_authors)} - {""}
    return any(SequenceMatcher(None, a, b).ratio() >= SURNAME_SIMILARITY for a in mine for b in theirs)


def is_match(book: models.Book, c: BookCandidate) -> bool:
    if book.isbn and _digits(book.isbn) == _digits(c.isbn):
        return True
    a, b = _norm(main_title(book.title)), _norm(main_title(c.title))
    if not a or not b or SequenceMatcher(None, a, b).ratio() < TITLE_SIMILARITY:
        return False
    return _authors_match(book.authors or "", c.authors)


def _candidates(book: models.Book, client: httpx.Client, api_key: str | None):
    """ISBN first, then Google by exact title words (finds Ukrainian editions), then Open Library by title and author."""
    title = main_title(book.title)
    first = (book.authors or "").split(",")[0].strip()
    if book.isbn:
        yield from search_all(_digits(book.isbn), client, api_key)
    if title:
        yield from search_googlebooks(f'intitle:"{title}"', client, api_key)
        yield from search_openlibrary(f"{title} {first}".strip(), client)


def fix_covers(db: Session, user: models.User, data_dir: Path, client: httpx.Client, api_key: str | None,
               dry_run: bool) -> CoverReport:
    rep = CoverReport()
    books = db.scalars(select(models.Book).where(models.Book.user_id == user.id, models.Book.cover_path.is_(None))
                       .order_by(models.Book.id)).all()
    for book in books:
        rel = None
        for c in _candidates(book, client, api_key):
            if not c.cover_url or not is_match(book, c):
                continue
            if dry_run:
                rel = c.cover_url
            else:
                min_bytes = MIN_COVER_BYTES if "books.google.com" in c.cover_url else 0
                rel = download_cover(c.cover_url, data_dir, user.id, client, min_bytes)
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
