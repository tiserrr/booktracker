"""Combine the proposal and Vitalii's decisions into one checked bundle for the server.

Usage:
    python -m scripts.importer.bundle --out imports/work/bundle

Refuses to write anything while a check fails. Prints counts and problems only (problems name
section keys and book rows, never text).
"""

import argparse
import json
import os
from pathlib import Path

from scripts.importer.review import apply_defaults

KINDS = {"fiction", "nonfiction"}


class BundleError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _pick_read(book: dict, year: str | None) -> dict | None:
    reads = book["reads"]
    if not reads:
        return None
    for r in reads:
        if year and r["finished_on"] and r["finished_on"][:4] == year:
            return r
    return reads[-1]


def make_bundle(proposal: dict, decisions: dict, out_dir: Path) -> dict:
    d = apply_defaults(proposal, decisions)
    problems: list[str] = []
    books = {b["row"]: b for b in proposal["books"]}

    out_books = []
    for b in proposal["books"]:
        row = b["row"]
        kind = d["kind"][str(row)]
        if kind not in KINDS:
            problems.append(f"book row {row}: kind must be fiction or nonfiction")
        out_books.append({
            "key": f"bm:{row}",
            **{k: b[k] for k in ("title", "authors", "translators", "publisher", "language", "isbn", "format",
                                 "total_pages", "tags")},
            "kind": kind,
            "series": d["series"][str(row)],
            "reads": [{"key": f"bm:{row}:{r['log']}", **{k: r[k] for k in (
                "status", "started_on", "finished_on", "rating", "time_seconds", "comment")}} for r in b["reads"]],
        })

    notes = []
    for n in proposal["notes"]:
        if n["book_row"] not in books:
            problems.append(f"note row {n['row']}: no matching book")
            continue
        notes.append({"key": f"bmn:{n['row']}", "book_key": f"bm:{n['book_row']}", "date": n["date"],
                      "page": n["page"], "text": n["text"]})

    retellings, used, skipped_words = [], {}, 0
    for s in proposal["sections"]:
        k = s["key"]
        if d["skip"][k]:
            skipped_words += s["words"]
            continue
        row = d["match"][k]
        if row is None:
            problems.append(f"section {k}: needs a book or Skip")
            continue
        if row not in books:
            problems.append(f"section {k}: book row {row} doesn't exist")
            continue
        if row in used:
            problems.append(f"book row {row}: two retellings (sections {used[row]} and {k})")
            continue
        used[row] = k
        r = _pick_read(books[row], s["year"])
        date = r and (r["finished_on"] or r["started_on"])
        if not date:
            problems.append(f"section {k}: book row {row} has no read date to put the retelling on")
            continue
        retellings.append({"key": f"gd:{k}", "book_key": f"bm:{row}", "read_key": f"bm:{row}:{r['log']}",
                           "date": date, "text": proposal["sections_text"][k]})

    words = sum(len(r["text"].split()) for r in retellings)
    if not problems and words != proposal["stats"]["words"] - skipped_words:
        problems.append(f"retelling words {words} != proposal words {proposal['stats']['words']} - skipped "
                        f"{skipped_words}")

    keys = [b["key"] for b in out_books] + [r["key"] for b in out_books for r in b["reads"]] + \
        [n["key"] for n in notes] + [r["key"] for r in retellings]
    if len(keys) != len(set(keys)):
        problems.append("duplicate import keys")

    if problems:
        raise BundleError(problems)

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "bundle.json"
    tmp = out_dir / ".bundle.json.tmp"
    tmp.write_text(json.dumps({"version": 1, "books": out_books, "notes": notes, "retellings": retellings},
                              ensure_ascii=False), encoding="utf-8")
    tmp.chmod(0o600)
    os.replace(tmp, path)
    return {"books": len(out_books), "reads": sum(len(b["reads"]) for b in out_books), "notes": len(notes),
            "retellings": len(retellings), "retelling_words": words,
            "skipped_sections": sum(1 for s in proposal["sections"] if d["skip"][s["key"]])}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--proposal", type=Path, default=Path("imports/work/proposal.json"))
    ap.add_argument("--decisions", type=Path, default=Path("imports/work/decisions.json"))
    ap.add_argument("--out", type=Path, default=Path("imports/work/bundle"))
    a = ap.parse_args(argv)
    proposal = json.loads(a.proposal.read_text(encoding="utf-8"))
    decisions = json.loads(a.decisions.read_text(encoding="utf-8")) if a.decisions.exists() else {}
    try:
        stats = make_bundle(proposal, decisions, a.out)
    except BundleError as e:
        print(f"Not bundled: {len(e.problems)} problem(s)")
        for p in e.problems:
            print(f"- {p}")
        raise SystemExit(1) from None
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
