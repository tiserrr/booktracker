"""Build the proposal: every guess the review page asks Vitalii to confirm.

Usage:
    python -m scripts.importer.propose --bookmory ~/Downloads/Bookmory --doc imports/Books.docx \
        --out imports/work/proposal.json

Prints counts only; the proposal file holds private text and lives in git-ignored imports/.
"""

import argparse
import json
import re
from dataclasses import asdict
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from scripts.importer.bookmory import parse_books, parse_notes
from scripts.importer.gdoc import parse_doc
from scripts.importer.model import BmBook, BmNote, DocSection
from scripts.importer.text import key, similarity, surname

SKIP_UNDER_WORDS = 40
CONFIDENT = 0.85
CONFIDENT_GAP = 0.1
YEAR_BONUS = 0.05
PREVIEW_CHARS = 300

FICTION_TAGS = {"Fantasy", "ScienceFiction", "SciFi", "Romance", "Thriller", "Mystery", "Novels", "Classics",
                "Horror", "Dystopia"}
NONFICTION_TAGS = {"Business", "Psychology", "Economics", "History", "Finance", "Trading", "SelfHelp", "Science",
                   "Biography", "Philosophy", "Productivity"}

SERIES_PATTERN = re.compile(r"\((?P<name>[^()#]+?),?\s*#(?P<n>[\d.]+)\)")
# name, title keywords, author keywords — matched on the transliterated key; an empty list matches anything
SERIES_GROUPS = [
    ("Foundation", ["foundation", "fundatsiia", "osnova"], []),
    ("Dune", ["dune", "diuna"], []),
    ("A Court of Thorns and Roses", ["court of", "dvir"], ["maas"]),
    ("Crescent City", ["crescent city", "house of earth", "house of sky", "house of flame", "misto pivmisiatsia"], []),
    ("Harry Potter", ["harry potter", "harri potter", "garri potter"], []),
    ("Three-Body", ["three body", "trokh til", "dark forest", "temnyi lis", "deaths end"], []),
    ("Arc of a Scythe", ["scythe", "thunderhead", "the toll"], []),
    ("Murderbot", [], ["martha wells"]),
    ("Cowperwood", ["financier", "titan", "stoic", "finansyst", "tytan", "stoik"], ["dreiser", "draizer"]),
]


def _has(text: str, words: list[str]) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", text) for w in words)


def guess_kind(b: BmBook) -> dict:
    if b.kind:
        return {"value": b.kind, "confidence": 1.0, "reason": "tag"}
    for tag in b.tags:
        if tag in FICTION_TAGS:
            return {"value": "fiction", "confidence": 0.8, "reason": f"genre tag {tag}"}
        if tag in NONFICTION_TAGS:
            return {"value": "nonfiction", "confidence": 0.8, "reason": f"genre tag {tag}"}
    return {"value": "fiction", "confidence": 0.4, "reason": "no tags"}


def guess_series(b: BmBook) -> dict | None:
    m = SERIES_PATTERN.search(b.title)
    if m:
        return {"name": m.group("name").strip(), "number": float(m.group("n")), "confidence": 0.9}
    title, authors = key(b.title), key(" ".join(b.authors))
    for name, title_words, author_words in SERIES_GROUPS:
        title_ok = _has(title, title_words) if title_words else True
        author_ok = _has(authors, author_words) if author_words else True
        if title_ok and author_ok:
            return {"name": name, "number": None, "confidence": 0.6}
    return None


def _main_title(title: str) -> str:
    return re.split(r"[:(]", title, maxsplit=1)[0]


def _score(s: DocSection, b: BmBook) -> float:
    title = max(similarity(s.title, b.title), similarity(s.title, _main_title(b.title)))
    if s.author:
        author = max((SequenceMatcher(None, surname(s.author), surname(a)).ratio() for a in b.authors), default=0.0)
        score = 0.7 * title + 0.3 * author
    else:
        score = title
    if s.year and any(r.finished_on and str(r.finished_on.year) == s.year for r in b.reads):
        score += YEAR_BONUS
    return score


def match_section(s: DocSection, books: list[BmBook]) -> dict:
    ranked = sorted(((_score(s, b), b.row) for b in books), key=lambda x: -x[0])
    if not ranked:
        return {"book_row": None, "confidence": 0.0, "confident": False, "alternatives": []}
    best, row = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    confident = best >= CONFIDENT and best - second >= CONFIDENT_GAP
    return {
        "book_row": row if confident else None,
        "confidence": round(best, 3),
        "confident": confident,
        "alternatives": [r for _, r in ranked[:3]],
    }


def _jsonable(obj):
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_jsonable(v) for v in obj]
    return obj


def _unclaim_duplicates(matches: list[dict]) -> None:
    """Two retellings confidently claiming one book means at least one is wrong: Vitalii decides both."""
    claimed = [m["book_row"] for m in matches if m["confident"]]
    for m in matches:
        if m["confident"] and claimed.count(m["book_row"]) > 1:
            m["confident"], m["book_row"] = False, None


def build_proposal(books: list[BmBook], notes: list[BmNote], sections: list[DocSection]) -> dict:
    matches = [match_section(s, books) for s in sections]
    _unclaim_duplicates(matches)
    return _jsonable({
        "books": [{**asdict(b), "kind_guess": guess_kind(b), "series_guess": guess_series(b)} for b in books],
        "notes": [asdict(n) for n in notes],
        "sections": [{
            "key": s.key, "index": s.index, "part": s.part, "title": s.title, "author": s.author,
            "year": s.year, "words": s.words, "preview": s.text[:PREVIEW_CHARS],
            "match": m, "skip": s.words < SKIP_UNDER_WORDS,
        } for s, m in zip(sections, matches)],
        "sections_text": {s.key: s.text for s in sections},
        "stats": {
            "books": len(books), "reads": sum(len(b.reads) for b in books), "notes": len(notes),
            "sections": len(sections), "words": sum(s.words for s in sections),
        },
    })


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bookmory", type=Path, required=True, help="folder with Bookmory.csv and Notes (Bookmory).csv")
    ap.add_argument("--doc", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    books = parse_books(a.bookmory / "Bookmory.csv")
    notes = parse_notes(a.bookmory / "Notes (Bookmory).csv", books)
    p = build_proposal(books, notes, parse_doc(a.doc))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")
    a.out.chmod(0o600)
    sec = p["sections"]
    print(json.dumps({
        **p["stats"],
        "confident_matches": sum(s["match"]["confident"] for s in sec),
        "to_check": sum(not s["match"]["confident"] and not s["skip"] for s in sec),
        "proposed_skip": sum(s["skip"] for s in sec),
        "kind_to_check": sum(b["kind_guess"]["confidence"] < 1 for b in p["books"]),
        "series_guesses": sum(b["series_guess"] is not None for b in p["books"]),
    }))


if __name__ == "__main__":
    main()
