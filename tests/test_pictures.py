import re
from datetime import date, timedelta
from itertools import pairwise

import pytest

from app import models
from app.domain.insights import DayBook
from app.domain.stats import MonthPages
from app.ui import pictures as pic

TODAY = date(2026, 12, 22)
LONG = "Б" * 60


def book(i=1, pages=300, title="Harbor"):
    return models.Book(id=i, user_id=1, title=title, authors="Author A", kind="fiction", total_pages=pages, tags=[])


def books(n, pages=300):
    return [book(i + 1, pages) for i in range(n)]


def spine_widths(svg):
    return [float(w) for w in re.findall(r'<rect class="spine-book"[^>]* width="([\d.]+)"', svg)]


def size(svg):
    return tuple(float(v) for v in re.match(r'<svg[^>]* width="([\d.]+)" height="([\d.]+)"', svg).groups())


def drawn_text(svg):
    return re.findall(r"<text[^>]*>([^<]*)</text>", svg)


def test_day_levels():
    for pages, level in [(0.5, 1), (19.9, 1), (None, 1), (20, 2), (49.9, 2), (50, 3), (99, 3), (100, 4), (400, 4)]:
        assert pic.day_level(pages) == level, pages


def test_spine_colour_is_stable():
    assert pic.spine_colour(5) == pic.spine_colour(5)
    assert pic.spine_colour(1) == pic.spine_colour(9) != pic.spine_colour(2)


def _contrast(a, b):
    def lum(c):
        v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        v = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in v]
        return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def test_text_on_books_is_readable():
    for colour in pic.SPINES + pic.DAY_LEVELS:
        assert _contrast(colour, pic.text_on(colour)) >= 4.5, colour


def _shaded(colour, stops, at):
    """The colour of a spine at `at` (0 to 1 across it) under its shading."""
    (x0, c0, o0), (x1, c1, o1) = next((a, b) for a, b in pairwise(stops) if a[0] <= at <= b[0])
    t = (at - x0) / (x1 - x0)
    grey, opacity = (c0 + (c1 - c0) * t) * 255, o0 + (o1 - o0) * t
    return "#" + "".join(f"{round(int(colour[i:i + 2], 16) * (1 - opacity) + grey * opacity):02X}" for i in (1, 3, 5))


@pytest.mark.parametrize("draw", [lambda: pic.shelf(books(1), None), lambda: pic.length_spines([(2026, 300)])])
def test_titles_stay_readable_under_the_shading(draw):
    stops = [(float(x), {"#000": 0, "#fff": 1}[c], float(o)) for x, c, o in
             re.findall(r'<stop offset="([\d.]+)" stop-color="(#\w+)" stop-opacity="([\d.]+)"', draw())]
    # At the largest type for a spine's width, letters reach from 8 % to 82 % of the width.
    for colour in pic.SPINES:
        for at in range(8, 83):
            assert _contrast(_shaded(colour, stops, at / 100), pic.text_on(colour)) >= 4.5, (colour, at)


def test_only_palette_greys():
    for svg in (pic.shelf([], 24), pic.month_books([], TODAY)):
        assert "#D3D4D5" not in svg and "#A9ABAE" not in svg


def test_shelf_gap():
    svg = pic.shelf(books(8), 11)
    assert "3 to go" in drawn_text(svg)
    assert 'aria-label="8 books finished, 3 to go"' in svg
    assert sum(spine_widths(svg)) <= 346 * 8 / 11 and size(svg)[0] == 346
    for n, goal in [(24, 24), (26, 24), (18, None)]:
        assert "to go" not in pic.shelf(books(n), goal)
    assert "24 to go" in drawn_text(pic.shelf([], 24))
    assert "1 to go" in drawn_text(pic.shelf(books(23), 24))


def test_scrolling_shelf_keeps_a_gap_wide_enough_for_its_words():
    svg = pic.shelf(books(50), 56)
    assert size(svg)[0] == pytest.approx(sum(spine_widths(svg)) + 62, abs=.5)
    assert "rotate(90 " not in svg  # "6 to go" lies flat


def test_far_goal_does_not_squeeze_the_books():
    svg = pic.shelf(books(10), 100)
    assert spine_widths(svg) == spine_widths(pic.shelf(books(10), 10**6)) == [24.25] * 10 and size(svg)[0] == 346


def test_shelf_without_books_or_goal_is_just_the_board():
    svg = pic.shelf([], None)
    assert not spine_widths(svg) and not drawn_text(svg) and "to go" not in svg


def test_nearly_full_shelf_is_filled():
    for goal in (None, 8):
        svg = pic.shelf([book(i, 200 + i * 10) for i in range(1, 15)], goal)
        assert sum(spine_widths(svg)) == pytest.approx(346, abs=.5)
        assert size(svg)[0] == 346 and "overfull" not in svg


def test_few_books_leave_the_board_partly_empty():
    for width in (346, 1036):
        svg = pic.shelf(books(3), None, width)
        assert max(spine_widths(svg)) < 30 and size(svg)[0] == width


def test_shelf_many_books():
    svg = pic.shelf(books(80), 24)
    assert spine_widths(svg) == [24.25] * 80
    assert size(svg)[0] == pytest.approx(80 * 24.25, abs=.5) and 'class="shelf overfull"' in svg
    assert "max-width" not in svg  # natural size, the page scrolls it


@pytest.mark.parametrize("copies", [1, 4, 8])  # with room to spare, nearly full, scrolling
def test_longer_books_are_gently_thicker(copies):
    widths = spine_widths(pic.shelf([book(i, p) for i, p in enumerate([150, 300, 600] * copies, 1)], None))
    assert [w / widths[0] for w in widths[:3]] == pytest.approx([1, 2 ** .5, 2], abs=.01)


@pytest.mark.parametrize("copies", [1, 40])
def test_even_the_longest_book_looks_like_a_book(copies):
    svg = pic.shelf([book(i, p) for i, p in enumerate([900, 1300, 5000] * copies, 1)], None)
    heights = [float(h) for h in re.findall(r'class="spine-book"[^>]* height="([\d.]+)"', svg)]
    assert max(spine_widths(svg)) == 42
    assert all(h >= w * 2.5 - .1 for w, h in zip(spine_widths(svg), heights, strict=True))


def test_name_never_changes_the_width():
    short, long = (spine_widths(pic.shelf([book(i, 300, t) for i in range(30)], None)) for t in ("It", "Long name " * 9))
    assert short == long


def test_thinnest_books_keep_room_for_a_name():
    svg = pic.shelf([book(i, p, "Emma") for i, p in enumerate([1, 90, 140, 500] * 10)], None)
    assert spine_widths(svg)[:4] == [15, 15, 16.57, 31.3]
    assert drawn_text(svg) == ["Emma"] * 40


def type_sizes(svg):
    return [float(v) for v in re.findall(r'font-size="([\d.]+)"', svg)]


def test_every_book_shows_its_name():
    svg = pic.shelf([book(i, 300, "The Hound of the Baskervilles") for i in range(50)], None)
    assert "The Hound of the Baskervilles" in " ".join(drawn_text(svg)) and "…" not in svg
    assert min(type_sizes(svg)) >= 8.5


def test_long_name_makes_a_book_taller_before_it_is_cut():
    def heights(title):
        svg = pic.shelf([book(i, 300, title) for i in range(1, 30)], None)
        return [float(h) for h in re.findall(r'class="spine-book"[^>]* height="([\d.]+)"', svg)], svg
    normal, plain = heights("Emma")
    tall, svg = heights("Twenty Thousand Leagues Under the Seas")
    assert min(tall) > min(normal) and max(tall) <= 140 and "…" not in svg
    assert size(svg)[1] > size(plain)[1]  # nothing is clipped at the top


@pytest.mark.parametrize("title", [LONG, "Дуже довга назва " * 20, "", "   "])
@pytest.mark.parametrize("pages", [1, 300, 3000])
def test_names_stay_inside_their_books(title, pages):
    svg = pic.shelf([book(i, pages, title) for i in range(1, 60)], None)
    for text, type_size in zip(drawn_text(svg), type_sizes(svg), strict=True):
        assert type_size >= 8.5 and pic._text_width(text, type_size) <= 140 - 12 + .1


def test_thicker_book_is_wider():
    thin, thick = spine_widths(pic.shelf([book(1, 200), book(2, 800)], None))
    assert thick > thin
    none, middle, zero = spine_widths(pic.shelf([book(1, None), book(2, 300), book(3, 0)], 24))
    assert none == middle == zero


def test_titles_are_escaped_and_cut():
    for draw in (lambda b: pic.shelf([b], None), pic.drawn_cover):
        svg = draw(book(title="<b>A&B</b>"))
        assert "&lt;b&gt;A&amp;B&lt;/b&gt;" in svg and "<b>" not in svg and "A&B" not in svg
        svg = draw(book(title=LONG))
        assert any(t.endswith("…") for t in drawn_text(svg))
        assert LONG not in drawn_text(svg)


def test_month_books():
    days = [DayBook(date(2026, 12, 3), True, 34.4), DayBook(date(2026, 12, 4), True, None),
            DayBook(date(2026, 12, 5), True, .2), DayBook(date(2026, 12, 25), True, 60),
            DayBook(date(2026, 11, 30), True, 99)]
    svg = pic.month_books(days, TODAY)
    cells = {int(d): g for g, d in re.findall(r'(<g class="(?:day|today)"><title>(\d+) .*?</g>)', svg)}
    assert sorted(cells) == list(range(1, 32))
    assert drawn_text(cells[3]) == ["34"] and pic.DAY_LEVELS[1] in cells[3]
    assert drawn_text(cells[4]) == [] and pic.DAY_LEVELS[0] in cells[4]
    assert drawn_text(cells[5]) == ["1"]
    assert 'class="today"' in cells[22] and svg.count('class="today"') == 1
    for d in range(23, 32):
        assert drawn_text(cells[d]) == [str(d)] and 'fill="none"' in cells[d]
    read_today = pic.month_books([DayBook(TODAY, True, 10)], TODAY)
    assert 'class="today"' not in read_today


def test_month_books_of_a_past_month():
    svg = pic.month_books([DayBook(date(2026, 11, 30), True, 99)], TODAY, date(2026, 11, 1))
    assert svg.count("<title>") == 30 and 'class="today"' not in svg
    assert 'aria-label="November 2026: 1 day with reading"' in svg and "<title>30 November: 99 pages</title>" in svg


def test_estimated_days_are_drawn_apart():
    days = [DayBook(date(2026, 12, 3), True, None, 12.5, True), DayBook(date(2026, 12, 4), False, None, 130),
            DayBook(date(2026, 12, 5), True, 40)]
    svg = pic.month_books(days, TODAY)
    assert "<title>3 December: about 12 pages, estimated</title>" in svg and {"12", "130"} <= set(drawn_text(svg))
    assert svg.count("stroke-dasharray") == 2
    assert 'aria-label="December 2026: 2 days with reading, some days estimated"' in svg


def test_page_numbers_never_contradict_their_colour():
    days = [DayBook(date(2026, 12, 3), True, 19.6), DayBook(date(2026, 12, 4), True, .7)]
    svg = pic.month_books(days, TODAY)
    assert "19" in drawn_text(svg) and "20" not in re.findall(r'font-weight="600">(\d+)<', svg)
    for picture in (svg, pic.week_books(days, TODAY)):
        assert "<title>3 December: 19 pages</title>" in picture and "<title>4 December: 1 page</title>" in picture


def test_day_legend():
    svg = pic.day_legend()
    assert drawn_text(svg) == ["Few pages", "100 or more"]
    assert all(svg.count(f'fill="{c}"') == 1 for c in pic.DAY_LEVELS)


def test_month_books_starts_on_monday_and_keeps_its_height():
    five, six, four = (pic.month_books([], d) for d in (TODAY, date(2026, 8, 20), date(2027, 2, 3)))
    assert size(five) == size(six) == size(four)
    first = [float(re.search(r'<g class="day">.*?<rect x="([\d.]+)"', s).group(1)) for s in (four, five)]
    assert first[0] < 2 < first[1]  # 1 February 2027 is a Monday, 1 December 2026 a Tuesday


def test_week_books():
    start = TODAY - timedelta(days=97)
    days = [DayBook(start + timedelta(days=i), i % 2 == 0, 30 if i % 2 == 0 else None) for i in range(98)]
    svg = pic.week_books(days, TODAY)
    assert svg.count("<title>") == 98 and svg.count('class="today"') == 1
    assert "49 of 98 days" in svg


def test_week_books_ahead_of_today_are_outlines():
    days = [DayBook(TODAY - timedelta(days=1), True, None, 3, True), DayBook(TODAY, True, 40),
            DayBook(TODAY + timedelta(days=1), False, None)]
    svg = pic.week_books(days, TODAY)
    assert svg.count("stroke-dasharray") == 1 and "21 December: filled in" in svg
    assert "Read on 2 of 2 days, 21 December to 22 December 2026" in svg and "<title>23 December</title>" in svg


def test_filled_in_day_without_pages_is_still_apart():
    svg = pic.month_books([DayBook(date(2026, 12, 3), True, None, None, True)], TODAY)
    assert svg.count("stroke-dasharray") == 1 and "<title>3 December: filled in</title>" in svg


def test_year_pages():
    svg = pic.year_pages([(2024, 18000.4), (2025, 9000), (2026, .3)], 2025)
    assert drawn_text(svg) == ["2024", "18\u202f000", "2025", "9\u202f000", "2026", "1"]
    widths = [float(w) for w in re.findall(r'<rect [^>]*?width="([\d.]+)"', svg)]
    assert widths[0] == pytest.approx(2 * widths[1], rel=.01) and widths[2] > 0
    assert svg.count(pic.DAY_LEVELS[3]) == 1
    assert pic.year_pages([], None)


def test_piles_hold_any_number_of_books():
    small = pic.piles([(m, books(2)) for m in "JFMAMJJASOND"])
    assert small.count('class="lying"') == 24
    for groups in ([("2026", books(150))], [(str(y), books(30, 900)) for y in range(1990, 2027)]):
        svg = pic.piles(groups)
        ys = [float(y) for y in re.findall(r'class="lying" x="[\d.-]+" y="([\d.-]+)"', svg)]
        assert min(ys) >= 0 and size(svg)[1] <= 160


def test_piles_can_print_only_first_letters():
    svg = pic.piles([("January", books(1)), ("February", books(2))], letters=True)
    assert drawn_text(svg) == ["J", "F"] and "Books finished: January 1, February 2" in svg


def test_rows_of_books_share_a_scale():
    a, b = pic.row_of_books(60, "#23415F"), pic.row_of_books(3, "#8CA3B8")
    assert size(a)[0] == size(b)[0]
    assert a.count('fill="#23415F"') == 60
    a, b = pic.row_of_books(400, "#23415F"), pic.row_of_books(3, "#8CA3B8", most=400)
    assert size(a)[0] == size(b)[0]


def test_speed_columns():
    svg = pic.speed_columns([(31, False), (39.9, True), (40, False)])
    assert svg.count(f'fill="{pic.DAY_LEVELS[3]}"') == 2 and svg.count(f'fill="{pic.DAY_LEVELS[1]}"') == 1
    assert {"30", "40"} <= set(drawn_text(svg))
    assert size(pic.speed_columns([(52, False)] * 200))[1] <= 190
    assert drawn_text(pic.speed_columns([(5, False), (150, False)])) == [str(k) for k in range(0, 160, 20)]


def test_author_and_length_spines():
    svg = pic.author_spines([book(i, 900) for i in range(1, 40)])
    assert len(spine_widths(svg)) == 39 and sum(spine_widths(svg)) <= 346
    svg = pic.length_spines([(2024, 320), (2025, 360), (2026, 1430)])
    w = spine_widths(svg)
    assert w[0] < w[1] < w[2] and "1\u202f430 pages" in drawn_text(svg)


def test_month_pages_darkens_the_biggest_month():
    data = [MonthPages(m, actual=100.0 * m) for m in range(1, 12)] + [MonthPages(12, 10, 40)]
    svg = pic.month_pages(data)
    assert svg.count(f'fill="{pic.DAY_LEVELS[3]}"') == 1
    assert "<title>Nov: 1\u202f100 pages</title>" in svg and "<title>Dec: 50 pages, some estimated</title>" in svg


def test_month_pages_never_says_zero_when_something_was_read():
    svg = pic.month_pages([MonthPages(m, .3 if m == 1 else 0) for m in range(1, 13)])
    assert "Pages each month, 1 in total" in svg


def test_written_book():
    svg = pic.written_book("<Reader>", "2024 to 2026", 200, title="Перекази")
    assert {"Перекази", "&lt;Reader&gt;", "2024 to 2026"} <= set(drawn_text(svg))
    assert "Retellings" in drawn_text(pic.written_book("Reader", "2026", 200))


def test_written_book_gets_thicker_with_its_pages():
    svgs = [pic.written_book("Reader", "2026", pages) for pages in (10, 20, 200, 2000, 10**7)]
    thickness = [float(re.search(r'd="M100 7L([\d.]+) ', svg)[1]) - 100 for svg in svgs]
    assert thickness == sorted(set(thickness)) and thickness[0] >= pic.BOOK_THIN
    assert thickness[-1] <= pic.BOOK_THICK
    assert len({size(svg) for svg in svgs}) == 1 and 100 + pic.BOOK_THICK < size(svgs[0])[0]  # never clipped


PICTURES = {
    "shelf": lambda: [pic.shelf([], None), pic.shelf([], 24), pic.shelf(books(1), 1000), pic.shelf(books(90), 100)],
    "month_books": lambda: [pic.month_books([], TODAY)],
    "week_books": lambda: [pic.week_books([], TODAY), pic.week_books([DayBook(TODAY, False, None)], TODAY)],
    "day_legend": lambda: [pic.day_legend()],
    "piles": lambda: [pic.piles([]), pic.piles([("2026", [])]), pic.piles([("2026", [book(1, None)])])],
    "row_of_books": lambda: [pic.row_of_books(0, "#23415F"), pic.row_of_books(1, "#23415F")],
    "speed_columns": lambda: [pic.speed_columns([]), pic.speed_columns([(5, True), (150, False)])],
    "author_spines": lambda: [pic.author_spines([]), pic.author_spines([book(1, None)])],
    "length_spines": lambda: [pic.length_spines([]), pic.length_spines([(2026, 0)])],
    "month_pages": lambda: [pic.month_pages([]), pic.month_pages([MonthPages(m) for m in range(1, 13)])],
    "drawn_cover": lambda: [pic.drawn_cover(book(title="")), pic.drawn_cover(book())],
    "written_book": lambda: [pic.written_book("", "", 10), pic.written_book(LONG, "2026", 10**6)],
}


@pytest.mark.parametrize("name", PICTURES)
def test_every_picture_is_labelled(name):
    for svg in PICTURES[name]():
        assert 'role="img"' in svg and re.search(r'aria-label="[^"]+"', svg)
        assert not re.search(r"\b(nan|inf)\b", svg)
        assert not re.search(r'(width|height)="-', svg)


def test_shading_ids_do_not_clash():
    svgs = [pic.shelf(books(2), None), pic.shelf(books(2), None), pic.drawn_cover(book()), pic.written_book("A", "2026", 10)]
    ids = [i for s in svgs for i in re.findall(r' id="([^"]+)"', s)]
    assert len(ids) == len(set(ids)) >= 4
