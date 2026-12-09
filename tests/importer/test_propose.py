from datetime import date

from scripts.importer.model import BmBook, BmRead, DocSection
from scripts.importer.propose import build_proposal, guess_kind, guess_series, match_section
from scripts.importer.text import norm, similarity, translit


def book(row, title, authors=("Ann Author",), tags=(), kind=None, finished=date(2024, 5, 1)):
    return BmBook(row=row, title=title, authors=list(authors), translators=[], publisher=None, language=None,
                  isbn=None, format="ebook", total_pages=300, tags=list(tags), kind=kind,
                  reads=[BmRead(1, "finished", date(2024, 4, 1), finished, 5.0, None, None)])


def section(index, title, author=None, words=200, year="2024", part=None):
    text = " ".join(["слово"] * words)
    return DocSection(index=index, year=year, title=title, author=author, text=text, words=words, part=part)


def test_translit_and_norm():
    assert norm("«Дюна», ") == "дюна"
    assert norm("  The  Hobbit: or There and Back Again!") == "the hobbit or there and back again"
    assert translit("Дюна") == "diuna"
    assert translit("Їжак Щастя") == "yizhak shchastia"
    assert similarity("Дюна", "Diuna") == 1.0


def test_exact_cyrillic_match_confident():
    books = [book(2, "Дюна", ["Френк Герберт"]), book(3, "Дюна. Месія", ["Френк Герберт"]), book(4, "Тінь вітру")]
    m = match_section(section(0, "Дюна", "Френк Герберт"), books)
    assert m["book_row"] == 2 and m["confident"] is True and m["confidence"] >= 0.85
    assert m["alternatives"][0] == 2 and len(m["alternatives"]) == 3


def test_cross_language_match_unconfident_with_alternatives():
    books = [book(2, "House of Earth and Blood", ["Sarah J. Maas"]),
             book(3, "House of Sky and Breath", ["Sarah J. Maas"]),
             book(4, "Project Hail Mary", ["Andy Weir"])]
    m = match_section(section(0, "Місто Півмісяця", "Сара Маас"), books)
    assert m["confident"] is False and m["book_row"] is None
    assert set(m["alternatives"][:2]) == {2, 3}  # the author's books come first


def test_year_bonus_breaks_ties():
    books = [book(2, "Дюна", ["Френк Герберт"], finished=date(2024, 5, 1)),
             book(3, "Дюна", ["Френк Герберт"], finished=date(2025, 5, 1))]
    assert match_section(section(0, "Дюна", "Френк Герберт", year="2025"), books)["alternatives"][0] == 3


def test_short_section_proposed_skip():
    p = build_proposal([book(2, "Дюна", ["Френк Герберт"])], [],
                       [section(0, "Дюна", "Френк Герберт", words=39), section(1, "Дюна", "Френк Герберт", words=40)])
    assert [s["skip"] for s in p["sections"]] == [True, False]
    assert "sections_text" in p and set(p["sections_text"]) == {"0", "1"}
    assert len(p["sections"][0]["preview"]) <= 300 and "text" not in p["sections"][0]


def test_series_from_title_pattern():
    assert guess_series(book(2, "The Well of Ascension (Mistborn, #2)")) == {
        "name": "Mistborn", "number": 2.0, "confidence": 0.9}
    assert guess_series(book(2, "Thunderhead", ["Neal Shusterman"]))["name"] == "Arc of a Scythe"
    assert guess_series(book(2, "A Quiet Book")) is None


def test_kind_guess_from_genre_tags():
    assert guess_kind(book(2, "x", tags=["Fiction"], kind="fiction")) == {
        "value": "fiction", "confidence": 1.0, "reason": "tag"}
    assert guess_kind(book(2, "x", tags=["Fantasy"]))["value"] == "fiction"
    assert guess_kind(book(2, "x", tags=["Psychology"])) == {
        "value": "nonfiction", "confidence": 0.8, "reason": "genre tag Psychology"}
    assert guess_kind(book(2, "x"))["confidence"] == 0.4


def test_proposal_is_json_ready_and_counts():
    import json
    p = build_proposal([book(2, "Дюна", ["Френк Герберт"])], [], [section(0, "Дюна", "Френк Герберт")])
    json.dumps(p)
    assert p["stats"] == {"books": 1, "reads": 1, "notes": 0, "sections": 1, "words": 200}
    assert p["books"][0]["reads"][0]["finished_on"] == "2024-05-01"


def test_two_sections_claiming_one_book_are_both_unconfident():
    books = [book(2, "Дюна", ["Френк Герберт"]), book(3, "Тінь вітру", ["Карлос Руїс Сафон"])]
    p = build_proposal(books, [], [section(0, "Дюна", "Френк Герберт"), section(1, "Дюна", "Френк Герберт")])
    assert [(s["match"]["confident"], s["match"]["book_row"]) for s in p["sections"]] == [(False, None), (False, None)]
    assert all(s["match"]["alternatives"][0] == 2 for s in p["sections"])
