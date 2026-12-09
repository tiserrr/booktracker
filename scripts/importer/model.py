"""Plain data the importer passes between steps. Nothing here touches the app's database."""

from dataclasses import dataclass, field
from datetime import date


@dataclass
class BmRead:
    log: int
    status: str  # finished | reading | paused | abandoned
    started_on: date | None
    finished_on: date | None
    rating: float | None
    time_seconds: int | None
    comment: str | None


@dataclass
class BmBook:
    row: int  # CSV line number (header = 1); the stable id for import keys
    title: str
    authors: list[str]
    translators: list[str]
    publisher: str | None
    language: str | None
    isbn: str | None
    format: str | None  # paper | ebook
    total_pages: int | None
    tags: list[str]
    kind: str | None  # fiction | nonfiction | None (to be guessed)
    reads: list[BmRead] = field(default_factory=list)


@dataclass
class BmNote:
    row: int
    book_row: int | None
    title: str
    date: date
    page: int | None
    text: str


@dataclass
class DocSection:
    index: int  # position among the Doc's book headings, from 0
    year: str | None
    title: str
    author: str | None
    text: str
    words: int
    part: int | None = None  # 1–3 for the split Three-Body section

    @property
    def key(self) -> str:
        return f"{self.index}" if self.part is None else f"{self.index}.{self.part}"
