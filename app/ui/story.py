"""The book page's Story view: a read's retellings as one text, oldest first."""
from collections import Counter
from dataclasses import dataclass
from datetime import date

from app import models
from app.domain.progress import ordered

VIEWS = ("story", "sessions")


@dataclass
class StoryRead:
    read: models.Read
    label: str
    paragraphs: list[str]


def _label_date(read: models.Read) -> date:
    return read.started_on or read.finished_on or read.created_at.date()


def story_reads(reads: list[models.Read]) -> list[StoryRead]:
    """Reads that have retellings, newest first, each labelled by its start year (month too if years clash)."""
    found = []
    for r in reads:
        paragraphs = [s.retelling_text.strip() for s in ordered(r.sessions)
                      if s.retelling_text and s.retelling_text.strip()]
        if paragraphs:
            found.append((r, paragraphs))
    found.sort(key=lambda rp: (_label_date(rp[0]), rp[0].created_at, rp[0].id), reverse=True)
    years = Counter(_label_date(r).year for r, _ in found)
    return [StoryRead(r, _label_date(r).strftime("%b %Y" if years[_label_date(r).year] > 1 else "%Y"), p)
            for r, p in found]


def choose(story: list[StoryRead], latest: models.Read | None, view: str | None,
           read_id: str | None) -> tuple[str, StoryRead | None]:
    """Which view to show and which read's story; bad or foreign query values fall back to the defaults."""
    if not story:
        return "sessions", None
    if view not in VIEWS:
        view = "story" if latest is not None and latest.status == "finished" else "sessions"
    wanted = int(read_id) if read_id and read_id.isascii() and read_id.isdigit() else None
    chosen = next((s for s in story if s.read.id == wanted), story[0])
    return view, chosen
