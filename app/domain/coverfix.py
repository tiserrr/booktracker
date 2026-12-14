"""One-off: find covers for books that have none, from Open Library and Google Books.

Only clear matches are saved: same ISBN, or nearly the same title (series and subtitle ignored) and a
matching author surname, compared across Cyrillic and Latin letters. A translation with no cover of its own
gets the original edition's cover, when Wikidata links the Ukrainian title to the original.
"""
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import models
from app.domain.booksearch import search_all
from app.domain.googlebooks import MIN_COVER_BYTES, search_googlebooks
from app.domain.openlibrary import BookCandidate, download_cover, search_openlibrary
from app.domain.titlematch import authors_match, digits, main_title, titles_match
from app.domain.wikidata import original_works


@dataclass
class CoverReport:
    found: int = 0
    skipped: list[str] = field(default_factory=list)
    originals: list[str] = field(default_factory=list)  # "Тінь вітру → The Shadow of the Wind"


def is_match(book: models.Book, c: BookCandidate) -> bool:
    if book.isbn and digits(book.isbn) == digits(c.isbn):
        return True
    return titles_match(book.title, c.title) and authors_match(book.authors or "", c.authors)


def _candidates(book: models.Book, client: httpx.Client, api_key: str | None):
    """Matching (candidate, original title or None) pairs, cheapest searches first.

    ISBN, then Google by exact title words (finds Ukrainian editions), then Open Library by title and author.
    Last, for translations nobody has a cover of: the original edition, found through Wikidata.
    """
    title = main_title(book.title)
    first = (book.authors or "").split(",")[0].strip()
    direct = []
    if book.isbn:
        direct.append(lambda: search_all(digits(book.isbn), client, api_key))
    if title:
        direct.append(lambda: search_googlebooks(f'intitle:"{title}"', client, api_key))
        direct.append(lambda: search_openlibrary(f"{title} {first}".strip(), client))
    for search in direct:
        for c in search():
            if is_match(book, c):
                yield c, None
    if not title:
        return
    for work in original_works(book.title, book.authors or "", client):
        for t in work.titles:
            for c in search_all(f"{t} {work.author}".strip(), client, api_key):
                if titles_match(t, c.title) and authors_match(work.author, c.authors):
                    yield c, work.titles[0]


def fix_covers(db: Session, user: models.User, data_dir: Path, client: httpx.Client, api_key: str | None,
               dry_run: bool) -> CoverReport:
    rep = CoverReport()
    books = db.scalars(select(models.Book).where(models.Book.user_id == user.id, models.Book.cover_path.is_(None))
                       .order_by(models.Book.id)).all()
    for book in books:
        rel = via = None
        for c, via in _candidates(book, client, api_key):
            if not c.cover_url:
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
        if via:
            rep.originals.append(f"{book.title} → {via}")
        if not dry_run:
            # A fetched cover is not a user edit: keep updated_at so it doesn't lock the book for imports.
            db.execute(update(models.Book).where(models.Book.id == book.id)
                       .values(cover_path=rel, updated_at=book.updated_at))
            db.commit()
    return rep
