from pathlib import Path

import docx
import pytest
from docx.enum.text import WD_BREAK

from scripts.importer.gdoc import parse_doc


def make_doc(tmp_path: Path, items) -> Path:
    """items: ("h", text) heading 1, ("p", text) body, ("b", text) bold body, ("pb",) page break."""
    d = docx.Document()
    for item in items:
        kind = item[0]
        if kind == "h":
            d.add_heading(item[1], level=1)
        elif kind == "p":
            d.add_paragraph(item[1])
        elif kind == "b":
            d.add_paragraph().add_run(item[1]).bold = True
        elif kind == "pb":
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    p = tmp_path / "doc.docx"
    d.save(p)
    return p


def test_split_on_book_headings_not_page_breaks(tmp_path):
    p = make_doc(tmp_path, [
        ("h", "2024"),
        ("h", "“Один”, Автор Перший"), ("p", "текст першої книги"), ("pb",), ("p", "ще текст"),
        ("h", "“Два”, Автор Другий"), ("p", "текст другої"),
    ])
    a, b = parse_doc(p)
    assert (a.index, a.title, a.author, a.year) == (0, "Один", "Автор Перший", "2024")
    assert a.text == "текст першої книги\n\nще текст" and a.words == 5
    assert (b.index, b.title) == (1, "Два")


def test_heading_variants(tmp_path):
    # Review Focus 1: odd quotes and spacing never merge a book into the previous one
    p = make_doc(tmp_path, [
        ("h", "2025"),
        ("h", "“Назва” , Автор"), ("p", "a"),
        ("h", "«Інша назва», Хтось Інший"), ("p", "b"),
        ("h", '"Straight", Some One'), ("p", "c"),
        ("h", "“Без автора”"), ("p", "d"),
        ("h", "  “Пробіли ”,   Автор  Три "), ("p", "e"),
    ])
    got = [(s.title, s.author, s.text) for s in parse_doc(p)]
    assert got == [
        ("Назва", "Автор", "a"),
        ("Інша назва", "Хтось Інший", "b"),
        ("Straight", "Some One", "c"),
        ("Без автора", None, "d"),
        ("Пробіли", "Автор Три", "e"),
    ]


def test_year_and_toc_skipped(tmp_path):
    p = make_doc(tmp_path, [
        ("p", "Зміст"), ("p", "“Один”, Автор ........ 3"),
        ("h", "2024"), ("h", "“Один”, Автор"), ("p", "x"),
        ("h", "2025"), ("h", "“Два”, Автор"), ("p", "y"),
    ])
    a, b = parse_doc(p)
    assert (a.year, a.text, b.year, b.index) == ("2024", "x", "2025", 1)


def test_bold_subheading_kept_as_own_paragraph(tmp_path):
    p = make_doc(tmp_path, [
        ("h", "2024"), ("h", "“Один”, Автор"),
        ("b", "Розділ 1"), ("p", "текст"), ("p", "   "), ("b", "Розділ 2"), ("p", "ще"),
    ])
    (a,) = parse_doc(p)
    assert a.text == "Розділ 1\n\nтекст\n\nРозділ 2\n\nще"


def test_trilogy_split(tmp_path):
    p = make_doc(tmp_path, [
        ("h", "2025"),
        ("h", "“Проблема трьох тіл”, Лю Цисінь (трилогія)"),
        ("p", "вступ"),
        ("p", "Частина Перша: Задача трьох тіл"), ("p", "один"),
        ("p", "Частина Друга: Темний ліс"), ("p", "два"),
        ("p", "Частина Третя: Вічне життя"), ("p", "три"),
        ("h", "“Інша”, Автор"), ("p", "Частина Друга не ділить інші книги"),
    ])
    s = parse_doc(p)
    assert [(x.index, x.part, x.key) for x in s] == [(0, 1, "0.1"), (0, 2, "0.2"), (0, 3, "0.3"), (1, None, "1")]
    assert s[0].text == "вступ\n\nЧастина Перша: Задача трьох тіл\n\nодин"
    assert s[1].text == "Частина Друга: Темний ліс\n\nдва"
    assert s[0].author == "Лю Цисінь" and s[3].text.startswith("Частина Друга")
    # each part is matched on its own book's title
    assert [x.title for x in s] == ["Задача трьох тіл", "Темний ліс", "Вічне життя", "Інша"]


REAL = Path(__file__).resolve().parents[2] / "imports" / "Books.docx"


@pytest.mark.realdata
def test_real_doc_counts():
    if not REAL.exists():
        pytest.skip("no Doc on this machine")
    s = parse_doc(REAL)
    assert len({x.index for x in s}) == 72 and len(s) == 74
    assert 110_000 <= sum(x.words for x in s) <= 125_000
    assert {x.year for x in s} == {"2024", "2025"}
