import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from html import unescape

import pytest

from app.domain import library, preferences
from app.ui import stats_pages
from tests.factories import make_book, make_read, make_series, make_session


def test_home_and_stats_render_for_empty_user(auth_client):
    for url in ("/", "/stats", "/stats?year=all", "/stats?year=2019"):
        r = auth_client.get(url)
        assert r.status_code == 200, url
        low = r.text.lower()
        assert "nan" not in low.replace("non-fiction", "") and ">none<" not in low and "none " not in low
        assert "0 pages/hour" not in r.text and "0 pages an hour" not in r.text


def _at(monkeypatch, *when):
    monkeypatch.setattr(preferences, "_now", lambda: datetime(*when, tzinfo=UTC))


def test_home_shelf_and_goal(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    preferences.get_prefs(db, user).yearly_goals = {"2026": 30}
    make_read(db, user, make_book(db, user, title="Dune", total_pages=412), status="finished",
              finished_on=date(2026, 3, 1))
    db.commit()
    html = auth_client.get("/").text
    assert ">2026</h1>" in html and ">1 of 30 books<" in html and "29 to go" in html
    assert 'href="/library?shelf=finished"' in html and 'class="shelf"' in html

    preferences.get_prefs(db, user).yearly_goals = {}
    db.commit()
    html = auth_client.get("/").text
    assert ">1 book<" in html and "to go" not in html


def test_home_shelf_before_the_first_finished_book(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 1, 1, 12)
    assert "0 book" not in auth_client.get("/").text
    preferences.get_prefs(db, user).yearly_goals = {"2026": 24}
    db.commit()
    html = auth_client.get("/").text
    assert ">0 of 24 books<" in html and "24 to go" in html


def test_home_numbers_only_when_real(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    captions = ("pages\nin 2026", "in a row", "pages a day\nin 2026")

    def numbers():
        html = auth_client.get("/").text
        return [c for c in captions if c in html], html

    found, html = numbers()
    assert found == [] and "home-month full" in html

    r = make_read(db, user, make_book(db, user, total_pages=400), started_on=date(2026, 12, 1))
    make_session(db, user, r, date(2026, 12, 8), progress=3)
    db.commit()
    found, html = numbers()
    assert found == ["pages\nin 2026", "pages a day\nin 2026"] and "home-month full" not in html
    for caption in ("pages\nin 2026", "pages a day\nin 2026"):
        assert f'<b>3</b> <span class="muted">{caption}</span>' in html
    assert "pages each day, <b>3</b> on average" in html

    make_session(db, user, r, date(2026, 12, 7), progress=2)
    db.commit()
    found, html = numbers()
    assert found == list(captions) and "<b>2</b>" in html


def test_home_month_average_apart_from_the_year(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 10, 18)
    r = make_read(db, user, make_book(db, user, total_pages=900), started_on=date(2026, 11, 1))
    make_session(db, user, r, date(2026, 11, 1), progress=300)
    make_session(db, user, r, date(2026, 12, 4), progress=350)
    db.commit()
    html = auth_client.get("/").text
    assert "pages each day, <b>5</b> on average" in html  # 50 pages in 10 days
    assert '<b>8.8</b> <span class="muted">pages a day\nin 2026</span>' in html  # 350 pages in 40 days


def test_home_pages_a_day_under_one_is_not_zero(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 10, 18)
    r = make_read(db, user, make_book(db, user, total_pages=400), started_on=date(2026, 12, 1))
    make_session(db, user, r, date(2026, 12, 1), progress=3)
    db.commit()
    assert "<b>0.3</b>" in auth_client.get("/").text


def test_home_current_book(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    html = auth_client.get("/").text
    assert 'href="/library?shelf=want"' in html

    b = make_book(db, user, title="Dune", total_pages=412)
    r = make_read(db, user, b, started_on=date(2026, 12, 1))
    db.commit()
    html = auth_client.get("/").text
    assert "Started 1 December" in html and 'class="progress"' not in html and "Page " not in html
    assert 'class="drawn-cover"' in html and 'href="/library?shelf=want"' not in html

    make_session(db, user, r, date(2026, 12, 2), progress=60)
    make_session(db, user, r, date(2026, 12, 7), progress=160)
    db.commit()
    html = auth_client.get("/").text
    assert "Page 160 of 412" in html and "Done around 21 December" in html and 'class="progress"' in html


@pytest.mark.parametrize(("unit", "totals", "progress", "line"), [
    ("pages", {}, 160, "Page 160<"),
    ("percent", {}, 45, "45% read"),
    ("minutes", {"total_minutes": 540}, 130, "2h 10m of 9h<"),
    ("minutes", {}, 45, ">45m<"),
])
def test_home_current_book_units(auth_client, db, user, unit, totals, progress, line):
    r = make_read(db, user, make_book(db, user, **totals), unit=unit)
    make_session(db, user, r, date(2026, 12, 2), progress=progress)
    db.commit()
    assert line in auth_client.get("/").text


@pytest.mark.parametrize(("unit", "totals", "progress"), [
    ("pages", {"total_pages": 412}, 0),
    ("percent", {}, 0.4),
    ("minutes", {"total_minutes": 540}, 0.4),
])
def test_home_progress_that_rounds_to_zero_is_no_progress(auth_client, db, user, monkeypatch, unit, totals,
                                                          progress):
    _at(monkeypatch, 2026, 12, 8, 18)
    r = make_read(db, user, make_book(db, user, **totals), unit=unit, started_on=date(2026, 12, 1))
    make_session(db, user, r, date(2026, 12, 2), progress=0)
    make_session(db, user, r, date(2026, 12, 7), progress=progress)
    db.commit()
    html = auth_client.get("/").text
    assert 'class="now-position"' not in html and 'class="progress"' not in html
    assert "Started 1 December" in html and "Done around" not in html


def test_home_several_current_books_and_years_on_dates(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 22, 18)
    make_read(db, user, make_book(db, user, title="Old one"), started_on=date(2025, 3, 3))
    r = make_read(db, user, make_book(db, user, title="New one", total_pages=300), started_on=date(2026, 12, 20))
    make_session(db, user, r, date(2026, 12, 20), progress=50)
    make_session(db, user, r, date(2026, 12, 22), progress=90)
    db.commit()
    html = auth_client.get("/").text
    assert html.count('class="now"') == 2 and html.index("New one") < html.index("Old one")
    assert "Started 3 March 2025" in html  # long ago: the year is said
    assert "Done around 2 January<" in html  # just after New Year: it needs none


def test_home_shelf_link_says_where_it_goes(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    preferences.get_prefs(db, user).yearly_goals = {"2026": 30}
    make_read(db, user, make_book(db, user), status="finished", finished_on=date(2026, 3, 1))
    db.commit()
    html = auth_client.get("/").text
    assert html.count('aria-label="1 book finished, 29 to go. Open finished books"') == 2


def test_home_overfull_shelf_in_both_widths(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 18)
    for _ in range(50):  # more than fit even across a computer screen
        make_read(db, user, make_book(db, user), status="finished", finished_on=date(2026, 3, 1))
    db.commit()
    assert auth_client.get("/").text.count('class="shelf overfull"') == 2


def _months(html):
    return re.findall(r'<a id="month-(earlier|later)"[^>]*href="/\?month=([\d-]+)#month"', html)


def test_home_goes_back_through_the_months(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2027, 1, 1, 12)
    r = make_read(db, user, make_book(db, user, total_pages=900), started_on=date(2026, 11, 29))
    for day, at in ((date(2026, 11, 29), 20), (date(2026, 11, 30), 40), (date(2026, 12, 31), 350)):
        make_session(db, user, r, day, progress=at)
    db.commit()
    html = auth_client.get("/").text
    assert ">January</h2>" in html and _months(html) == [("earlier", "2026-12")]
    html = auth_client.get("/?month=2026-12").text
    assert ">December 2026</h2>" in html and _months(html) == [("earlier", "2026-11"), ("later", "2027-01")]
    assert '<b>310</b> <span class="muted">pages\nin December</span>' in html
    assert '<b>1</b> <span class="muted">day\nwith reading</span>' in html
    assert "<b>10</b> on average" in html and "in a row" not in html and "Dashed" not in html
    html = auth_client.get("/?month=2026-11").text
    assert _months(html) == [("later", "2026-12")] and "days\nwith reading" in html
    assert 'aria-label="Show December 2026"' in html


@pytest.mark.parametrize(("month", "shown"), [
    ("2026-13", "January"), ("x", "January"), ("", "January"), ("2030-01", "January"), ("2027-01", "January"),
    ("0000-01", "January"), ("2026-1", "January"), ("1900-01", "December 2026"),
])
def test_home_month_is_always_a_real_one(auth_client, db, user, monkeypatch, month, shown):
    _at(monkeypatch, 2027, 1, 1, 12)
    r = make_read(db, user, make_book(db, user, total_pages=900), started_on=date(2026, 12, 30))
    make_session(db, user, r, date(2026, 12, 30), progress=20)
    db.commit()
    r = auth_client.get("/", params={"month": month})
    assert r.status_code == 200 and f">{shown}</h2>" in r.text


def test_home_marks_estimated_days(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 12)
    make_read(db, user, make_book(db, user, total_pages=300), status="finished", started_on=date(2026, 10, 1),
              finished_on=date(2026, 10, 10), source="bookmory")
    db.commit()
    html = auth_client.get("/?month=2026-10").text
    assert "Dashed days are estimated" in html and "with reading</span>" not in html
    assert "1 October: about 30 pages, estimated" in html
    assert "Dashed" not in auth_client.get("/").text


def test_home_explains_a_filled_in_day_without_pages(auth_client, db, user, monkeypatch):
    _at(monkeypatch, 2026, 12, 8, 12)
    r = make_read(db, user, make_book(db, user), unit="percent", started_on=date(2026, 12, 1))  # length unknown
    make_session(db, user, r, date(2026, 12, 3), progress=20, source="backfill")
    db.commit()
    html = auth_client.get("/").text
    assert "3 December: filled in" in html and "Dashed days are estimated" in html and "pages each day" not in html


def test_home_empty_account(auth_client, monkeypatch):
    _at(monkeypatch, 2026, 1, 1, 12)
    r = auth_client.get("/")
    assert r.status_code == 200
    assert 'class="month-books"' in r.text and 'class="shelf"' in r.text
    assert "nan" not in r.text.lower() and "pages each day" not in r.text


# --- Stats --------------------------------------------------------------------

NEW_LINE = "Finish a book or log a few days, and your stats appear here."


@pytest.fixture
def page(auth_client, db, user, monkeypatch):
    """The Stats page on 8 December 2026: its text on one line with plain spaces, and its section headings."""
    _at(monkeypatch, 2026, 12, 8, 18)

    def _page(year=None, timed=True, retellings=True):
        prefs = preferences.get_prefs(db, user)
        prefs.track_reading_time, prefs.retellings_enabled = timed, retellings
        db.commit()
        r = auth_client.get("/stats" + (f"?year={year}" if year else ""))
        assert r.status_code == 200
        main = r.text[r.text.index("<main"):r.text.index("</main>")]
        text = " ".join(unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<svg.*?</svg>", "", main, flags=re.DOTALL))).split())
        return main, text, [unescape(h) for h in re.findall(r"<h2[^>]*>(.*?)</h2>", main)]
    return _page


@pytest.fixture
def finish(db, user):
    """Add imported finished books, one a month from January, each read over ten days."""
    def _finish(n=1, year=2026, pages=300, kind="fiction", authors="", rating=None, hours=None, days=10, **kw):
        for i in range(n):
            start = date(year, 1 + i % 12, 1)
            make_read(db, user, make_book(db, user, title=f"Book {i}", kind=kind, total_pages=pages, authors=authors, **kw),
                      status="finished", started_on=start, finished_on=start + timedelta(days=days - 1), rating=rating,
                      source="bookmory", imported_time_seconds=round(hours * 3600) if hours else None)
    return _finish


@pytest.fixture
def log(db, user):
    """Log running page numbers, one a day, in a new unfinished book."""
    def _log(*pages, start=date(2026, 12, 1), minutes=None, words=0):
        r = make_read(db, user, make_book(db, user, total_pages=900), started_on=start)
        for i, p in enumerate(pages):
            make_session(db, user, r, start + timedelta(days=i), progress=p, duration=minutes and minutes * 60,
                         text="слово " * words or None)
    return _log


@pytest.mark.parametrize("year", [None, "all", "2025", "2019"])
def test_new_account_sees_one_line(page, year):
    html, text, headings = page(year)
    assert text == f"Stats {NEW_LINE}" and headings == []
    assert "<h3" not in html and "<svg" not in html


def test_an_empty_year_keeps_the_other_years_in_reach(page, finish):
    finish(year=2025)
    html, text, headings = page()
    assert headings == [] and NEW_LINE in text and 'href="/stats?year=2025"' in html


ALL_HEADINGS = [
    "14 books finished", "4\u202f290 pages in 2026", "Reading days", "How fast you read", "Books you couldn’t put down",
    "Your biggest reading days",
    "Your books are getting longer", "The book you’ve written", "Authors you lived with", "Fiction and non-fiction",
    "Your five-star books", "Series", "All your pages, stacked",
]


def test_every_section_in_order(page, db, user, finish, log):
    finish(3, year=2025, pages=200)
    finish(12, authors="A", rating=5, hours=6)
    finish(2, kind="nonfiction", series=make_series(db, user, "Saga"), series_number=1)
    log(30, 60, 90, minutes=60, words=1000)
    assert page()[2] == ALL_HEADINGS


@pytest.mark.parametrize("missing", ALL_HEADINGS[2:])
def test_each_section_only_with_data(page, finish, missing):
    finish()  # imported, unrated, untimed
    _, text, headings = page()
    assert headings == ["1 book finished", "300 pages in 2026"] and missing not in text
    assert NEW_LINE not in text


def test_speed_hidden_when_tracking_off(page, finish):
    finish(5, hours=6)
    assert "How fast you read" in page()[2] and "30 hours of reading." in page()[1]
    _, text, headings = page(timed=False)
    assert "How fast you read" not in headings and "Reading time" not in headings and "hour" not in text
    assert "How fast you read" in page()[2]


def test_written_book_hidden_when_retellings_off(page, log):
    log(10, 20, 30, words=1000)
    assert "The book you’ve written" in page()[2]
    _, text, headings = page(retellings=False)
    assert "The book you’ve written" not in headings and "retelling" not in text and "words" not in text
    assert "The book you’ve written" in page()[2]


# 1. books finished

@pytest.mark.parametrize(("books", "pages", "line"), [
    (-2, 900, "2 fewer than last year, but 900 more pages"),
    (2, 900, "2 more than last year, and 900 more pages"),
    (2, -1, "2 more than last year, but 1 fewer page"),
    (-1, -1200, "1 fewer than last year, and 1\u202f200 fewer pages"),
    (1, 0, "1 more than last year, but the same number of pages"),
    (1, None, "1 more than last year"),
    (0, None, "As many as last year"),
    (0, 1, "As many as last year, but 1 more page"),
    (0, -40, "As many as last year, but 40 fewer pages"),
    (0, 0, "As many books and pages as last year"),
])
def test_comparison_reads_naturally(books, pages, line):
    assert stats_pages.comparison(books, pages, "last year") == line


def test_comparison_names_the_year_before(page, finish):
    finish(3, year=2024)
    finish(2, year=2025)
    assert "2 books finished 1 fewer than in 2024, and 300 fewer pages" in page("2025")[1]
    finish(3, year=2026)
    assert "1 more than last year, and 300 more pages" in page()[1]
    assert "than" not in page("2024")[1]


def test_all_time_piles_by_year(page, finish):
    finish(1, year=2023)
    finish(2, year=2025)
    html, text, headings = page("all")
    assert "3 books finished" in headings and "Since 2023" in text
    assert "Books finished: 2023 1, 2025 2" in html
    assert "900 pages read" in headings and "Pages each month" not in html


def test_months_are_read_out_by_name(page, finish):
    finish(2)
    assert "Books finished: January 1, February 1" in page()[0]


# 2. reading days

def test_reading_days_and_streak(page, log):
    log(10, start=date(2026, 3, 1))  # long before the 14 weeks of the picture
    html, text, _ = page()
    assert "You read on 1 day in 2026" in text and "The last 14 weeks" in text and "in a row" not in text
    log(10, 25, start=date(2026, 12, 7))
    html, text, _ = page()
    assert "2 days in a row" in text and "You read on 3 days in 2026" in text
    assert html.count('class="day-legend"') == 1 and "2 days in a row" in page("all")[1]
    log(10, start=date(2025, 5, 1))
    assert "You read on 4 days 2 days in a row The last 14 weeks" in page("all")[1]


def test_reading_days_of_a_past_year(page, log):
    log(10, 20, start=date(2025, 12, 30))
    log(10, 20, start=date(2026, 12, 7))
    html, text, _ = page("2025")
    assert "You read on 2 days in 2025" in text and "The last 14 weeks of 2025" in text and "in a row" not in text
    assert "to 31 December 2025" in html


def test_new_year_shows_only_its_own_days(page, db, user, log, monkeypatch):
    """A book read a page a day all last year, added in one go on 31 December."""
    library.start_read_backfilled(db, user, make_book(db, user, total_pages=365).id, date(2026, 1, 1), 364,
                                  date(2026, 12, 31))
    log(40, 80, start=date(2026, 12, 30))
    _at(monkeypatch, 2027, 1, 1, 12)
    html, text, _ = page()
    assert "2 days in a row" in text and "You read on" not in text and "The last 14 weeks" not in text
    grid = re.search(r'<svg class="week-books".*?</svg>', html, re.DOTALL)[0]
    assert "<title>1 January" in grid and "31 December" not in grid and "2027" in grid
    assert int(re.search(r'width="(\d+)', grid)[1]) > 300  # always as wide as 14 weeks, or it would be blown up
    html, text, _ = page("2026")
    assert "You read on 365 days in 2026" in text and "Dashed days were filled in, not logged." in text
    assert "365 days in a row" not in page("all")[1]
    log(12, start=date(2027, 1, 1))
    text = page()[1]
    assert "3 days in a row" in text and "You read on 1 day in 2027" in text and "Dashed" not in text


def test_no_colour_legend_without_page_numbers(page, db, user):
    r = make_read(db, user, make_book(db, user), unit="percent", started_on=date(2026, 12, 1))
    make_session(db, user, r, date(2026, 12, 8), progress=20)
    html, _, headings = page()
    assert headings == ["Reading days"] and "day-legend" not in html


# 3. speed and hours

def test_speed_parts(page, finish):
    finish(3, year=2025, hours=10)
    finish(4, hours=5)
    _, text, _ = page()
    assert "60 pages an hour" in text and "30 in 2025" in text and "20 hours of reading." in text
    assert "Each book" not in text and "Light ones" not in text and "left out" not in text
    finish(1, hours=5)
    assert "Each book sits at its pages an hour" in page()[1] and "Light ones" not in page()[1]
    finish(3, hours=10, kind="nonfiction")
    finish(1)
    _, text, _ = page()
    assert "Light ones are non-fiction." in text and "60 fiction 30 non-fiction" in text
    assert "1 finished book has no usable speed and is left out." in text
    finish(1)
    assert "2 finished books have no usable speed and are left out." in page()[1]


def test_hours_alone(page, finish):
    finish(2, hours=6)
    _, text, headings = page()
    assert "How fast you read" not in headings and "Reading time 12 hours this year" in text
    finish(1, year=2025, hours=1)
    assert "Reading time 1 hour in 2025" in page("2025")[1]


@pytest.mark.parametrize(("hours", "text"), [
    (.01, ("1", "minute")), (.75, ("45", "minutes")), (.999, ("1", "hour")), (1.5, ("1.5", "hours")),
    (9.97, ("10", "hours")), (120.4, ("120", "hours")), (1200, ("1\u202f200", "hours")),
])
def test_hours_are_never_zero(hours, text):
    assert stats_pages.reading_time(hours) == text


# 4. pages

def test_estimated_months_say_so(page, finish, log):
    log(40, 90)
    assert "estimated" not in page()[1] and "estimated" not in page("all")[1]
    finish()
    _, text, _ = page()
    assert "January includes estimated pages" in text and "import" not in text.lower()
    assert "Some of these pages are estimated" in page("all")[1]


@pytest.mark.parametrize(("actual", "estimated", "line"), [
    ({1: 9}, {}, None),
    ({}, {1: 9, 2: 9}, "These pages are estimated: they weren’t logged day by day."),
    ({1: 9}, {1: 9}, "Some of these pages are estimated: they weren’t logged day by day."),
    ({1: 9, 2: 9}, {1: 9, 2: 9}, "Some of these pages are estimated: they weren’t logged day by day."),
    ({4: 9}, {1: 9, 2: 9, 3: 9}, "January, February and March include estimated pages that weren’t logged day by day."),
    ({5: 9}, {1: 9, 2: 9, 3: 9, 4: 9}, "4 of the months include estimated pages that weren’t logged day by day."),
])
def test_estimates_line(actual, estimated, line):
    months = [stats_pages.stats.MonthPages(m, actual.get(m, 0), estimated.get(m, 0)) for m in range(1, 13)]
    assert stats_pages.estimates(months) == line


def test_biggest_month(page, log):
    log(40)
    assert "40 pages in 2026" in page()[2] and "biggest" not in page()[1]
    log(41, start=date(2026, 11, 1))
    assert "November was the biggest month." in page()[1]
    log(9)
    assert "December is the biggest month so far." in page()[1]
    log(8, start=date(2026, 11, 1))
    assert "biggest" not in page()[1]  # two equal months


def test_small_page_numbers(page, log):
    log(1)
    assert "1 page in 2026" in page()[2] and "0.1 pages a day." in page()[1]
    log(7, start=date(2026, 12, 8))
    assert "1 page a day." in page()[1]


def test_pages_of_every_year(page, log, finish):
    log(40)
    assert "Each year" not in page()[1]  # nothing to compare with
    finish(2, year=2024)
    finish(3, year=2025)
    for year in (None, "2025", "2024", "all"):
        html, text, _ = page(year)
        assert "Each year" in text and "Pages each year: 2024 600, 2025 900, 2026 40" in html
    html, text, headings = page("2019")  # a year without pages, as every 1 January is
    assert headings == ["Pages by year", "All your pages, stacked"] and "2025 900" in html and NEW_LINE not in text


# 5 to 12

def test_page_turners_without_logs(page, finish):
    finish(2, days=3)
    assert "Books you couldn’t put down" not in page()[2]
    finish(1, days=400, pages=100, year=2025)
    section = page("all")[1].split("Books you couldn’t put down")[1]
    assert "Book 0 300 pages in 3 days" in section and "100 pages in 400 days" in section
    assert "a day" not in section and "best day" not in section and "Without daily logs" not in section


def test_best_days(page, db, user, finish):
    r = make_read(db, user, make_book(db, user, title="Harbor", total_pages=320), status="finished",
                  started_on=date(2026, 12, 1), finished_on=date(2026, 12, 4))
    for day, at in ((1, 10), (2, 165), (4, 320)):
        make_session(db, user, r, date(2026, 12, day), progress=at)
    finish(3, days=3)
    text = page()[1]
    section = text.split("Books you couldn’t put down")[1].split("Your biggest reading days")
    assert "Harbor Read on 3 days 155 pages best day" in section[0]
    assert "Without daily logs" in section[0] and "300 pages in 3 days" in section[0] and "a day" not in section[0]
    assert "4 December Harbor 155 pages 2 December Harbor 155 pages 1 December Harbor 10 pages" in section[1]
    assert "4 December 2026 Harbor" in page("all")[1]
    assert "Your biggest reading days" not in page("2025")[2]


@pytest.mark.parametrize(("averages", "heading"), [
    ((300, 400), "Your books are getting longer"),
    ((400, 300), "Your books are getting shorter"),
    ((300, 315), "Your books are about the same length"),
    ((315, 300), "Your books are about the same length"),
    ((300, 316), "Your books are getting longer"),
    ((300, 500, 400), "Your books are longer than in 2024"),
    ((400, 200, 300), "Your books are shorter than in 2024"),
    ((300, 500, 300), "Your books are about the same length as in 2024"),
])
def test_longer_shorter_same(page, finish, averages, heading):
    for i, pages in enumerate(averages):
        finish(3, year=2027 - len(averages) + i, pages=pages)
    html, _, headings = page()
    assert heading in headings and f"{averages[-1]} pages in 2026" in html
    assert heading in page("all")[2]


def test_lengths_of_a_past_year(page, finish):
    finish(3, year=2024, pages=300)
    finish(3, year=2025, pages=400)
    assert "Your books were getting longer" in page("2025")[2]


def test_written_book(page, db, user, log):
    log(10, 20, 30, words=1000)
    html, text, _ = page()
    assert "10 pages, if your retellings were printed" in text and "3 000 words, all of them this year" in text
    assert "Перекази by" in html and "2026" in html
    log(10, words=500, start=date(2025, 5, 1))
    html, text, _ = page()
    assert "3 500 words, 3 000 of them this year" in text and "2025 to 2026" in html
    assert "3 500 words, 500 of them in 2025" in page("2025")[1]
    assert "3 500 words" in page("2024")[1] and "of them" not in page("2024")[1] + page("all")[1]
    preferences.get_prefs(db, user).retelling_language = "en"
    assert "Retellings by" in page()[0]


@pytest.mark.parametrize(("share", "text"), [
    (1, "All"), (.997, "99% of"), (.51, "About half of"), (.34, "About a third of"), (.42, "42% of"), (.001, "1% of"),
])
def test_share_of_pages(share, text):
    assert stats_pages.share_of(share) == text


def test_authors(page, finish):
    finish(3, authors="Ann Lee, Translator")
    finish(2, authors="Bo", pages=450)
    _, text, _ = page()
    assert "About half of the pages you finished this year were by" in text
    assert "Ann Lee 3 books, 900 pages" in text and "Translator" not in text
    finish(1, authors="Cy", pages=1)
    assert "Cy 1 book, 1 page" in page()[1]


def test_kinds_and_five_stars(page, finish):
    finish(2, rating=5)
    finish(1, rating=5, kind="nonfiction")
    html, text, _ = page()
    assert "Fiction 2 Non-fiction 1" in text and "3 this year" in text
    assert 'aria-label="Book 0"' in html
    assert "Your five-star books 3 so far" in page("all")[1]


def test_series(page, db, user, finish):
    saga = make_series(db, user, "Saga & Co")
    finish(1, series=saga, series_number=1)
    assert "Saga & Co Read: 1. Number 2 isn’t in your library." in page()[1]
    b = make_book(db, user, title="The <second>", series=saga, series_number=2)
    html, text, _ = page()
    assert "Read: 1. Next: The <second>" in text and f'href="/books/{b.id}"' in html and "<second>" not in html
    half = make_series(db, user, "Half")
    finish(1, series=half, series_number=2.5)
    assert "Half Read: 2.5." in page()[1] and "3.5" not in page()[1]


def test_stacked(page, finish):
    finish(3, year=2024)
    assert "stacked" not in page("2024")[1]
    finish(1)
    for year in (None, "all", "2025"):
        assert "All your pages, stacked Everything since 2024, about 6 centimetres." in page(year)[1]


@pytest.mark.parametrize(("metres", "text"), [
    (.05, "5 centimetres"), (.994, "99 centimetres"), (.996, "1 metre"), (1.04, "1 metre"), (1.36, "1.4 metres"),
    (12.4, "12 metres"),
])
def test_height(metres, text):
    assert stats_pages.height(metres) == text


def test_stats_without_page_counts(page, finish):
    finish(6, pages=None, year=2025)
    finish(6, pages=None)
    _, text, headings = page()
    assert headings == ["6 books finished"] and "As many as last year" in text and "page" not in text


def test_stats_year_selector(auth_client, db, user):
    b = make_book(db, user)
    make_read(db, user, b, status="finished", started_on=date(2024, 3, 1), finished_on=date(2024, 3, 9))
    db.commit()
    html = auth_client.get("/stats?year=2024").text
    assert 'href="/stats?year=2024" aria-current="page"' in html and 'href="/stats?year=all"' in html
    assert "All time" in html


@pytest.mark.parametrize("year", ["abc", "0000", "²²²²", "9999", "1000"])
def test_stats_bad_year_falls_back(auth_client, year):
    assert auth_client.get("/stats", params={"year": year}).status_code == 200


def test_seed_demo_refuses_production_db(monkeypatch, capsys):
    from app import cli
    monkeypatch.setenv("BT_DATABASE_URL", "sqlite:////data/books.db")
    monkeypatch.setenv("BT_SECRET_KEY", "x")
    assert cli.main(["seed-demo", "vitalii"]) == 1
    assert "refus" in capsys.readouterr().err.lower()


def test_seed_demo_creates_a_year_of_reading(db, user):
    from app import models
    from app.demo import seed_demo
    seed_demo(db, user, date(2026, 12, 8))
    finished = db.query(models.Read).filter_by(user_id=user.id, status="finished").all()
    assert 20 <= sum(r.finished_on.year == 2026 for r in finished) <= 30
    assert {r.finished_on.year for r in finished} == {2024, 2025, 2026}
    assert all(r.rating for r in finished)
    assert db.query(models.Read).filter_by(user_id=user.id, status="reading").count() >= 2
    assert db.query(models.ReadingSession).filter_by(user_id=user.id).count() > 30


@pytest.mark.parametrize("today", [date(2027, 1, 1), date(2027, 1, 5), date(2027, 1, 31), date(2028, 2, 29),
                                   date(2027, 6, 30), date(2026, 12, 22)])
def test_seed_demo_is_believable_any_day_of_the_year(auth_client, db, user, monkeypatch, today):
    from app import models
    from app.demo import seed_demo
    from app.domain import stats
    seed_demo(db, user, today)
    d = stats.load_stats_data(db, user)
    pages, seconds = defaultdict(float), defaultdict(int)
    for r in d.reads:
        assert r.started_on <= today and (r.finished_on is None or r.started_on <= r.finished_on <= today)
        before = 0
        for s in sorted(d.sessions.get(r.id, []), key=lambda s: (s.date, s.id)):
            assert r.started_on <= s.date <= today
            pages[s.date] += s.progress_end - before
            if s.duration_seconds:
                seconds[s.date] += s.duration_seconds
                assert 15 <= (s.progress_end - before) * 3600 / s.duration_seconds <= 80
            before = s.progress_end
    assert max(pages.values()) <= 300 and max(seconds.values()) <= 6 * 3600
    finished = db.query(models.Read).filter_by(user_id=user.id, status="finished").all()
    this_year = sum(r.finished_on.year == today.year for r in finished)
    assert this_year <= (today - date(today.year, 1, 1)).days // 8
    assert len(finished) == 36  # what doesn't fit this year was read the year before
    monkeypatch.setattr(preferences, "_now", lambda: datetime(today.year, today.month, today.day, 15, tzinfo=UTC))
    assert auth_client.get("/").status_code == 200 and auth_client.get("/stats").status_code == 200


def test_seed_demo_fills_stats_in_december(db, user):
    from app.demo import seed_demo
    from app.domain import insights, stats
    today = date(2026, 12, 22)
    seed_demo(db, user, today)
    d = stats.load_stats_data(db, user)
    assert len(insights.finished_books(d, today.year)) == 24
    assert insights.speed(d, today.year).books and insights.speed(d, today.year).earlier
    assert insights.days_in_row(d, today) and insights.pages_a_day(d, today.year, today)
    assert insights.logged_turners(d, today.year) and insights.biggest_days(d, today.year)
    assert insights.book_lengths(d, today.year)
    assert insights.written_pages(d) and insights.top_authors(d, today.year)
    assert insights.kinds(d, today.year) and insights.five_stars(d, today.year)
    assert insights.compared(d, today.year) and insights.stack_metres(d)
