import copy
import json

import pytest

from scripts.importer.bundle import BundleError, make_bundle


def read(log, status="finished", started="2024-01-05", finished="2024-02-01"):
    return {"log": log, "status": status, "started_on": started, "finished_on": finished, "rating": 5.0,
            "time_seconds": None, "comment": None}


def bk(row, kind="fiction", reads=None, series=None):
    return {"row": row, "title": f"T{row}", "authors": ["A"], "translators": [], "publisher": None, "language": None,
            "isbn": None, "format": "ebook", "total_pages": 300, "tags": [], "kind": kind,
            "kind_guess": {"value": kind or "fiction", "confidence": 1.0 if kind else 0.4},
            "series_guess": series, "reads": reads if reads is not None else [read(1)]}


def sec(key, row, words=50, skip=False, confident=True, year="2024"):
    return {"key": key, "index": int(key.split(".")[0]), "part": None, "title": "x", "author": None, "year": year,
            "words": words, "preview": "", "skip": skip,
            "match": {"book_row": row if confident else None, "confident": confident, "alternatives": [row]}}


def proposal():
    return {
        "books": [bk(2, series={"name": "Dune", "number": 1.0, "confidence": 0.9}), bk(3, kind=None)],
        "notes": [{"row": 2, "book_row": 2, "title": "T2", "date": "2024-03-04", "page": None, "text": "note"}],
        "sections": [sec("0", 2), sec("1", 3, words=10, skip=True)],
        "sections_text": {"0": " ".join(["w"] * 50), "1": " ".join(["w"] * 10)},
        "stats": {"words": 60},
    }


def test_bundle_ok(tmp_path):
    stats = make_bundle(proposal(), {}, tmp_path)
    b = json.loads((tmp_path / "bundle.json").read_text())
    assert (tmp_path / "bundle.json").stat().st_mode & 0o777 == 0o600
    assert stats == {"books": 2, "reads": 2, "notes": 1, "retellings": 1, "retelling_words": 50, "skipped_sections": 1}
    assert b["version"] == 1
    assert [x["key"] for x in b["books"]] == ["bm:2", "bm:3"]
    assert b["books"][0]["series"] == {"name": "Dune", "number": 1.0} and b["books"][1]["kind"] == "fiction"
    assert b["books"][0]["reads"][0]["key"] == "bm:2:1"
    assert b["notes"] == [{"key": "bmn:2", "book_key": "bm:2", "date": "2024-03-04", "page": None, "text": "note"}]
    assert b["retellings"] == [{"key": "gd:0", "book_key": "bm:2", "read_key": "bm:2:1", "date": "2024-02-01",
                                "text": " ".join(["w"] * 50)}]


def test_unresolved_section_fails(tmp_path):
    p = proposal()
    p["sections"][0] = sec("0", 2, confident=False)
    with pytest.raises(BundleError) as e:
        make_bundle(p, {}, tmp_path)
    assert any("section 0" in x for x in e.value.problems)
    assert not (tmp_path / "bundle.json").exists()
    assert make_bundle(p, {"match": {"0": 2}}, tmp_path)["retellings"] == 1


def test_two_sections_one_book_fails(tmp_path):
    p = proposal()
    p["sections"][1] = sec("1", 2, words=10)
    with pytest.raises(BundleError) as e:
        make_bundle(p, {}, tmp_path)
    assert any("two retellings" in x for x in e.value.problems)


def test_reading_book_uses_started_on(tmp_path):
    p = proposal()
    p["books"][0]["reads"] = [read(1, status="reading", started="2025-03-01", finished=None)]
    make_bundle(p, {}, tmp_path)
    assert json.loads((tmp_path / "bundle.json").read_text())["retellings"][0]["date"] == "2025-03-01"


def test_retelling_picks_read_finished_in_heading_year(tmp_path):
    p = proposal()
    p["books"][0]["reads"] = [read(1, finished="2024-02-01"), read(2, started="2025-01-01", finished="2025-02-01")]
    p["sections"][0]["year"] = "2024"
    make_bundle(p, {}, tmp_path)
    r = json.loads((tmp_path / "bundle.json").read_text())["retellings"][0]
    assert (r["read_key"], r["date"]) == ("bm:2:1", "2024-02-01")


def test_no_dates_fails_with_section(tmp_path):
    # Review Focus 3
    p = proposal()
    p["books"][0]["reads"] = [read(1, status="reading", started=None, finished=None)]
    with pytest.raises(BundleError) as e:
        make_bundle(p, {}, tmp_path)
    assert any("section 0" in x and "date" in x for x in e.value.problems)
    p["books"][0]["reads"] = []
    with pytest.raises(BundleError):
        make_bundle(p, {}, tmp_path)


def test_word_total_check(tmp_path):
    p = proposal()
    p["stats"]["words"] = 61
    with pytest.raises(BundleError) as e:
        make_bundle(p, {}, tmp_path)
    assert any("words" in x for x in e.value.problems)


def test_bad_kind_and_unknown_book_fail(tmp_path):
    p = copy.deepcopy(proposal())
    with pytest.raises(BundleError) as e:
        make_bundle(p, {"kind": {"2": "poetry"}, "match": {"0": 99}}, tmp_path)
    assert len(e.value.problems) == 2


def test_note_for_unknown_book_fails(tmp_path):
    p = proposal()
    p["notes"][0]["book_row"] = None
    with pytest.raises(BundleError) as e:
        make_bundle(p, {}, tmp_path)
    assert any("note" in x for x in e.value.problems)
