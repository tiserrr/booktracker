import csv
from datetime import date
from pathlib import Path

import pytest

from scripts.importer.bookmory import parse_books, parse_notes

HEADER = [
    "Title", "Authors", "Translators", "Illustrators", "Narrators", "Publisher", "Publication date",
    "Language", "ISBN", "Book type", "Total pages", "Tags in use", "Collections", "Wishlist",
    "Plan to read again", "Read status",
]
for _n in range(1, 9):
    HEADER += [f"Reading log {_n} - Read period", f"Reading log {_n} - Star ratings",
               f"Reading log {_n} - Comment", f"Reading log {_n} - Read time"]

NOTES_HEADER = ["Title", "ISBN", "Date", "Page", "Note type", "Contents", "Attached images #1 - Image 1"]


def row(title="Book", **kw):
    r = {
        "Title": title, "Authors": "Ann Author", "Book type": "E-book", "Total pages": "p. 300",
        "Read status": "I've read it all!", "Reading log 1 - Read period": "1/5/2024 ~ 2/10/2024",
        "Reading log 1 - Star ratings": "5.0", "Reading log 1 - Read time": "7h 10m",
    }
    r.update(kw)
    return r


def write_csv(tmp_path: Path, rows, header=HEADER, name="Bookmory.csv") -> Path:
    p = tmp_path / name
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in header})
    return p


def test_status_and_pages_mapping(tmp_path):
    p = write_csv(tmp_path, [
        row("A", **{"Total pages": "p. 1,485"}),
        row("B", **{"Total pages": "100%", "Read status": "Reading",
                    "Reading log 1 - Read period": "3/1/2025 ~ "}),
        row("C", **{"Read status": "Pause"}),
        row("D", **{"Read status": "Gave up"}),
    ])
    a, b, c, d = parse_books(p)
    assert a.total_pages == 1485 and b.total_pages is None
    assert [x.reads[-1].status for x in (a, b, c, d)] == ["finished", "reading", "paused", "abandoned"]
    assert a.row == 2 and d.row == 5  # CSV line numbers, header is line 1


def test_two_logs_make_two_reads(tmp_path):
    p = write_csv(tmp_path, [row("A", **{
        "Read status": "Reading",
        "Reading log 2 - Read period": "6/1/2025 ~ ",
        "Reading log 2 - Star ratings": "0.0",
    })])
    (a,) = parse_books(p)
    assert [(r.log, r.status) for r in a.reads] == [(1, "finished"), (2, "reading")]
    assert a.reads[0].finished_on == date(2024, 2, 10)


def test_open_ended_period(tmp_path):
    p = write_csv(tmp_path, [row("A", **{"Read status": "Reading", "Reading log 1 - Read period": "12/31/2025 ~ "})])
    (a,) = parse_books(p)
    assert a.reads[0].started_on == date(2025, 12, 31) and a.reads[0].finished_on is None


def test_rating_zero_is_none_and_short_time_dropped(tmp_path):
    p = write_csv(tmp_path, [
        row("A", **{"Reading log 1 - Star ratings": "0.0", "Reading log 1 - Read time": "30s"}),
        row("B", **{"Reading log 1 - Star ratings": "4.5", "Reading log 1 - Read time": "2h"}),
        row("C", **{"Reading log 1 - Read time": "45m"}),
    ])
    a, b, c = parse_books(p)
    assert a.reads[0].rating is None and a.reads[0].time_seconds is None
    assert b.reads[0].rating == 4.5 and b.reads[0].time_seconds == 7200
    assert c.reads[0].time_seconds == 2700


def test_quoted_fields_and_translators(tmp_path):
    # Review Focus 2: commas, quotes and newlines inside fields
    p = write_csv(tmp_path, [
        row('Title, with "quotes"\nand a newline', Authors="Ann One, Bob Two, Tra Ns",
            Translators="Tra Ns", Publisher="Pub, Inc.", ISBN="9780000000001", Language="Ukrainian"),
        row("Next"),
    ])
    a, b = parse_books(p)
    assert a.title == 'Title, with "quotes"\nand a newline'
    assert a.authors == ["Ann One", "Bob Two"] and a.translators == ["Tra Ns"]
    assert a.publisher == "Pub, Inc." and a.isbn == "9780000000001" and a.language == "Ukrainian"
    assert b.title == "Next" and b.row == 3


def test_format_from_book_type_only(tmp_path):
    p = write_csv(tmp_path, [
        row("A", **{"Book type": "Paperback", "Tags in use": "#Audiobook #Fiction"}),
        row("B", **{"Book type": "Pocket book", "Tags in use": "#Nonfiction #Business"}),
        row("C", **{"Book type": "E-book", "Tags in use": ""}),
    ])
    a, b, c = parse_books(p)
    assert (a.format, b.format, c.format) == ("paper", "paper", "ebook")
    assert (a.kind, b.kind, c.kind) == ("fiction", "nonfiction", None)
    assert a.tags == ["Audiobook", "Fiction"]


def test_notes_link_by_title(tmp_path):
    books = parse_books(write_csv(tmp_path, [row("A"), row("B")]))
    p = write_csv(tmp_path, [
        {"Title": "B", "Date": "3/4/2024 9:05 PM", "Page": "p. 0", "Note type": "Book Content",
         "Contents": "A real thought, with a comma."},
        {"Title": "A", "Date": "3/5/2024 9:05 PM", "Page": "p. 12", "Contents": "",
         "Attached images #1 - Image 1": "notes/x.jpg"},
        {"Title": "A", "Date": "3/6/2024 10:00 AM", "Page": "p. 0", "Contents": "."},
        {"Title": "Unknown", "Date": "3/6/2024 10:00 AM", "Page": "p. 7", "Contents": "orphan"},
    ], header=NOTES_HEADER, name="Notes (Bookmory).csv")
    notes = parse_notes(p, books)
    assert [(n.title, n.book_row, n.page, n.date) for n in notes] == [
        ("B", 3, None, date(2024, 3, 4)),
        ("Unknown", None, 7, date(2024, 3, 6)),
    ]
    assert notes[0].text == "A real thought, with a comma."


REAL = Path.home() / "Downloads" / "Bookmory"


@pytest.mark.realdata
def test_real_export_counts():
    if not (REAL / "Bookmory.csv").exists():
        pytest.skip("no export on this machine")
    books = parse_books(REAL / "Bookmory.csv")
    assert len(books) == 109
    kinds = [b.kind for b in books]
    assert (kinds.count("fiction"), kinds.count("nonfiction"), kinds.count(None)) == (53, 17, 39)
    by_title = {b.title: b for b in books}
    assert len(by_title["Trading in the Zone"].reads) == 2
    assert next(b for t, b in by_title.items() if t.lower().startswith("reminiscences")).total_pages is None
    assert sum(len(b.reads) for b in books) == 110
    notes = parse_notes(REAL / "Notes (Bookmory).csv", books)
    assert len(notes) == 1 and notes[0].book_row is not None
