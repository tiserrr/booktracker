"""Load a one-time import bundle (made on the Mac by scripts/importer) into one user's account.

Rules (docs/superpowers/specs/2026-12-09-booktracker-import-design.md):
- never touches source="app" rows; --replace removes only this user's imported rows, except locked books;
- a bundle book with the same title + first author as an app-created book stops the load before any write;
- after `import_final`, loading needs force.
"""

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import models
from app.domain.activity import log_event
from app.domain.openlibrary import download_cover, search_openlibrary

IMPORTED = ("bookmory", "gdoc")
EDIT_GRACE = timedelta(minutes=1)
ISBN_COVER = "https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg?default=false"


class ImportBlocked(Exception):
    def __init__(self, reason: str, clashes: list[str] | None = None):
        super().__init__(reason)
        self.reason = reason
        self.clashes = clashes or []


@dataclass
class LoadReport:
    books: int = 0
    reads: int = 0
    notes: int = 0
    retellings: int = 0
    covers: int = 0
    locked: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _norm(s: str) -> str:  # keep in step with scripts/importer/text.norm (app/ can't import scripts/)
    s = unicodedata.normalize("NFKC", s).lower()
    s = re.sub(r"['’ʼ`]", "", s)
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]|_", " ", s)).strip()


def _first_author(authors: str | list[str]) -> str:
    if isinstance(authors, list):
        return _norm(authors[0]) if authors else ""
    return _norm(authors.split(",")[0])


def _target(user: models.User) -> str:
    return f"user {user.id}"


def is_final(db: Session, user: models.User) -> bool:
    return db.scalar(select(models.ActivityEvent.id).where(
        models.ActivityEvent.action == "import_final", models.ActivityEvent.target == _target(user))) is not None


def finalize(db: Session, user: models.User) -> None:
    log_event(db, "import_final", actor=user, target=_target(user))
    db.commit()


def _imported_books(db: Session, user: models.User) -> list[models.Book]:
    return list(db.scalars(select(models.Book).where(
        models.Book.user_id == user.id, models.Book.source.in_(IMPORTED))))


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)  # SQLite hands timestamps back without a zone


def _edited(row) -> bool:
    return bool(row.updated_at and row.created_at and _utc(row.updated_at) > _utc(row.created_at) + EDIT_GRACE)


def locked_book_ids(db: Session, user: models.User) -> set[int]:
    """Imported books Vitalii has since worked on in the app: a re-import must leave them alone.

    Worked on = the book edited; a read added, finished, paused or re-rated; a session logged or a
    retelling edited; a note added; or a timer running on one of its reads.
    """
    timed = set(db.scalars(select(models.Timer.read_id).where(models.Timer.user_id == user.id)))
    locked = set()
    for b in _imported_books(db, user):
        if _edited(b) or any(n.source == "app" for n in b.notes) or any(
                r.source == "app" or _edited(r) or r.id in timed
                or any(s.source == "app" or _edited(s) for s in r.sessions)
                for r in b.reads):
            locked.add(b.id)
    return locked


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def _series(db: Session, user: models.User, name: str, cache: dict[str, models.Series]) -> models.Series:
    if name not in cache:
        s = db.scalar(select(models.Series).where(models.Series.user_id == user.id, models.Series.name == name))
        if s is None:
            s = models.Series(user_id=user.id, name=name)
            db.add(s)
            db.flush()
        cache[name] = s
    return cache[name]


def _read_bundle(bundle: Path | dict) -> dict:
    if isinstance(bundle, dict):
        data = bundle
    else:
        path = bundle if bundle.is_file() else bundle / "bundle.json"
        data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ImportBlocked("unsupported bundle version")
    return data


def load_bundle(db: Session, user: models.User, bundle_dir: Path | dict, data_dir: Path, client: httpx.Client,
                replace: bool, force: bool, covers: bool = True) -> LoadReport:
    """bundle_dir: the bundle folder, its bundle.json, or the already-parsed bundle."""
    data = _read_bundle(bundle_dir if isinstance(bundle_dir, dict) else Path(bundle_dir))

    if is_final(db, user) and not force:
        raise ImportBlocked("the import was marked final; use --force to load again")
    existing = _imported_books(db, user)
    if existing and not replace:
        raise ImportBlocked("this account already has imported books; use --replace")

    app_books = db.scalars(select(models.Book).where(models.Book.user_id == user.id,
                                                     or_(models.Book.source == "app", models.Book.source.is_(None))))
    taken = {(_norm(b.title), _first_author(b.authors)) for b in app_books}
    clashes = [b["key"] for b in data["books"] if (_norm(b["title"]), _first_author(b["authors"])) in taken]
    if clashes:
        raise ImportBlocked("some books were already added in the app", clashes)

    report = LoadReport()
    locked = locked_book_ids(db, user)
    locked_keys = {b.import_key for b in existing if b.id in locked}
    report.locked = sorted(locked)
    for b in existing:
        if b.id not in locked:
            db.delete(b)
    db.flush()

    series_cache: dict[str, models.Series] = {}
    books_by_key: dict[str, models.Book] = {}
    reads_by_key: dict[str, models.Read] = {}
    for key in sorted(locked_keys):
        report.warnings.append(f"{key}: kept as it is (changed in the app since the last import)")
    for b in data["books"]:
        if b["key"] in locked_keys:
            continue
        series = _series(db, user, b["series"]["name"], series_cache) if b.get("series") else None
        book = models.Book(
            user_id=user.id, title=b["title"], authors=", ".join(b["authors"]),
            translators=", ".join(b["translators"]) or None, kind=b["kind"],
            series_id=series.id if series else None,
            series_number=b["series"].get("number") if b.get("series") else None,
            total_pages=b["total_pages"], format=b["format"], isbn=b["isbn"], publisher=b["publisher"],
            language=b["language"], tags=b["tags"], source="bookmory", import_key=b["key"])
        db.add(book)
        db.flush()
        books_by_key[b["key"]] = book
        report.books += 1
        for r in b["reads"]:
            read = models.Read(
                user_id=user.id, book_id=book.id, status=r["status"], progress_unit="pages",
                started_on=_d(r["started_on"]), finished_on=_d(r["finished_on"]), rating=r["rating"],
                imported_time_seconds=r["time_seconds"], source="bookmory", import_key=r["key"])
            db.add(read)
            reads_by_key[r["key"]] = read
            report.reads += 1
    db.flush()

    for n in data["notes"]:
        book = books_by_key.get(n["book_key"])
        if book is None:
            report.warnings.append(f"{n['key']}: not loaded, its book {n['book_key']} is kept as it is")
            continue
        db.add(models.Note(user_id=user.id, book_id=book.id, date=_d(n["date"]), page=n["page"], text=n["text"],
                           source="bookmory", import_key=n["key"]))
        report.notes += 1

    for t in data["retellings"]:
        read = reads_by_key.get(t["read_key"])
        if read is None:
            report.warnings.append(f"{t['key']}: not loaded, its book {t['book_key']} is kept as it is")
            continue
        db.add(models.ReadingSession(
            user_id=user.id, read_id=read.id, date=_d(t["date"]), progress_end=None,
            retelling_text=t["text"], retelling_source="imported", source="gdoc", import_key=t["key"]))
        report.retellings += 1

    log_event(db, "import_loaded", actor=user, target=_target(user), detail=json.dumps(
        {"books": report.books, "reads": report.reads, "notes": report.notes, "retellings": report.retellings,
         "locked": len(report.locked)}))
    db.commit()

    if covers:
        for key, book in books_by_key.items():
            if _fetch_cover(db, user, book, data_dir, client):
                report.covers += 1
            else:
                report.warnings.append(f"{key}: no cover found")
    return report


def _fetch_cover(db: Session, user: models.User, book: models.Book, data_dir: Path, client: httpx.Client) -> bool:
    rel = None
    if book.isbn:
        rel = download_cover(ISBN_COVER.format(isbn=book.isbn), data_dir, user.id, client)
    if rel is None:
        first = book.authors.split(",")[0].strip()
        for c in search_openlibrary(f"{book.title} {first}".strip(), client):
            if c.cover_url:
                rel = download_cover(c.cover_url, data_dir, user.id, client)
                break
    if rel is None:
        return False
    book.cover_path = rel
    book.updated_at = book.created_at  # a fetched cover is not a user edit: it must not lock the book
    db.commit()
    return True
