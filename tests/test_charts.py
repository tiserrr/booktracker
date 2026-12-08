import re
from datetime import date

from app.domain.stats import MonthBooks, MonthPages
from app.ui import charts


def test_goal_ring_arc_fraction():
    svg = charts.goal_ring(25, 30, size=160)
    m = re.search(r'class="ring-arc"[^>]*stroke-dasharray="([\d.]+) ([\d.]+)"', svg)
    assert m, svg
    arc, circumference = float(m.group(1)), float(m.group(2))
    assert round(arc / circumference, 3) == 0.833
    assert 'role="img"' in svg and 'aria-label="25 of 30 books' in svg and ">25<" in svg


def test_goal_ring_without_goal_shows_count_only():
    svg = charts.goal_ring(7, None)
    assert "ring-arc" not in svg and ">7<" in svg and "books" in svg


def test_goal_ring_caps_at_full():
    svg = charts.goal_ring(40, 30)
    m = re.search(r'stroke-dasharray="([\d.]+) ([\d.]+)"', svg)
    assert float(m.group(1)) == float(m.group(2))


def test_month_bars_has_12_bars_and_aria_label():
    data = [MonthBooks(m, fiction=m % 3, nonfiction=1 if m == 2 else 0) for m in range(1, 13)]
    svg = charts.month_bars(data)
    assert svg.count('class="bar-group"') == 12
    assert 'role="img"' in svg and "aria-label=" in svg
    assert "Fiction" in svg and "Non-fiction" in svg  # legend
    assert "<title>Feb: 2 fiction, 1 non-fiction</title>" in svg


def test_month_bars_empty_has_no_nan():
    svg = charts.month_bars([MonthBooks(m) for m in range(1, 13)])
    assert "nan" not in svg.lower() and "inf" not in svg.lower()


def test_pages_bars_marks_estimated():
    data = [MonthPages(m, actual=100.0 if m == 3 else 0, estimated=206.67 if m == 1 else 0) for m in range(1, 13)]
    svg = charts.pages_bars(data)
    assert 'class="est"' in svg and "Estimated" in svg and "<title>Jan: 207 pages, estimated</title>" in svg
    assert "<title>Mar: 100 pages</title>" in svg


def test_reading_calendar_cells():
    end = date(2026, 12, 8)
    svg = charts.reading_calendar({date(2026, 12, 7), date(2026, 12, 8)}, end, weeks=12)
    assert svg.count('class="day on"') == 2
    assert 'role="img"' in svg and "2 reading days" in svg
    assert "<title>8 Dec: read</title>" in svg


def test_ratings_bars():
    svg = charts.ratings_bars({5.0: 2, 3.5: 1})
    assert svg.count('class="rating-bar"') == 10 and 'role="img"' in svg and "<title>3.5 stars: 1 book</title>" in svg
