"""Read a Bookmory CSV export (books + notes) into plain dataclasses.

Rules come from §8.1 of docs/superpowers/specs/2026-12-08-booktracker-design.md and the import spec.
"""

import csv
import re
from datetime import date, datetime
from pathlib import Path

from scripts.importer.model import BmBook, BmNote, BmRead

STATUS = {"I've read it all!": "finished", "Reading": "reading", "Pause": "paused", "Gave up": "abandoned"}
FORMAT = {"Paperback": "paper", "Pocket book": "paper", "E-book": "ebook"}
MIN_TIME_SECONDS = 60


def _rows(path: Path) -> list[tuple[int, dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        out = []
        for r in reader:
            # Record number (header = 1), not the physical line: quoted fields may span lines.
            out.append((len(out) + 2, {k: (v or "").strip() for k, v in r.items()}))
        return out


def _mdy(s: str) -> date | None:
    s = s.strip()
    return datetime.strptime(s, "%m/%d/%Y").date() if s else None


def _pages(s: str) -> int | None:
    m = re.fullmatch(r"p\.\s*([\d,]+)", s)
    if not m:
        return None
    n = int(m.group(1).replace(",", ""))
    return n or None


def _seconds(s: str) -> int | None:
    if not s:
        return None
    units = {"h": 3600, "m": 60, "s": 1}
    parts = re.findall(r"(\d+)\s*([hms])", s)
    if not parts:
        return None
    total = sum(int(n) * units[u] for n, u in parts)
    return total if total >= MIN_TIME_SECONDS else None


def _rating(s: str) -> float | None:
    if not s:
        return None
    v = float(s)
    return v or None


def _names(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def _tags(s: str) -> list[str]:
    return [t.strip() for t in s.split("#") if t.strip()]


def _kind(tags: list[str]) -> str | None:
    if "Fiction" in tags:
        return "fiction"
    if "Nonfiction" in tags:
        return "nonfiction"
    return None


def parse_books(path: Path) -> list[BmBook]:
    books = []
    for line, r in _rows(path):
        translators = _names(r.get("Translators", ""))
        authors = [a for a in _names(r.get("Authors", "")) if a not in translators]
        tags = _tags(r.get("Tags in use", ""))
        logs = []
        n = 1
        while f"Reading log {n} - Read period" in r:
            period = r[f"Reading log {n} - Read period"]
            if period:
                start, _, end = period.partition("~")
                logs.append((n, _mdy(start), _mdy(end)))
            n += 1
        row_status = STATUS[r["Read status"]]
        reads = []
        for i, (log, start, end) in enumerate(logs):
            last = i == len(logs) - 1
            reads.append(BmRead(
                log=log,
                status=row_status if last else "finished",
                started_on=start,
                finished_on=end,
                rating=_rating(r.get(f"Reading log {log} - Star ratings", "")),
                time_seconds=_seconds(r.get(f"Reading log {log} - Read time", "")),
                comment=r.get(f"Reading log {log} - Comment") or None,
            ))
        books.append(BmBook(
            row=line,
            title=r["Title"],
            authors=authors,
            translators=translators,
            publisher=r.get("Publisher") or None,
            language=r.get("Language") or None,
            isbn=r.get("ISBN") or None,
            format=FORMAT.get(r.get("Book type", "")),
            total_pages=_pages(r.get("Total pages", "")),
            tags=tags,
            kind=_kind(tags),
            reads=reads,
        ))
    return books


def _note_date(s: str) -> date:
    return datetime.strptime(s.split()[0], "%m/%d/%Y").date()


def _has_text(s: str) -> bool:
    return bool(re.search(r"\w", s))


def parse_notes(path: Path, books: list[BmBook]) -> list[BmNote]:
    by_title = {b.title: b.row for b in books}
    notes = []
    for line, r in _rows(path):
        text = r.get("Contents", "")
        if not _has_text(text):  # photo-only notes and "." are dropped (Vitalii, 2026-12-09)
            continue
        notes.append(BmNote(
            row=line,
            book_row=by_title.get(r["Title"]),
            title=r["Title"],
            date=_note_date(r["Date"]),
            page=_pages(r.get("Page", "")),
            text=text,
        ))
    return notes
