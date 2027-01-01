"""Each statistic just below its minimum (absent) and exactly at it (shown)."""
from datetime import date, timedelta

import pytest

from app.domain import insights, stats
from app.domain.preferences import get_prefs
from tests.factories import make_book, make_read, make_series, make_session

Y = 2026
TODAY = date(Y, 12, 8)


@pytest.fixture
def load(db, user):
    def _load(timed=True, retellings=True):
        prefs = get_prefs(db, user)
        prefs.track_reading_time, prefs.retellings_enabled = timed, retellings
        db.commit()
        return stats.load_stats_data(db, user)
    return _load


@pytest.fixture
def finish(db, user):
    """Add n finished books. With hours, each is an imported read holding that much reading time."""
    def _finish(n=1, year=Y, pages=300, kind="fiction", authors="", rating=None, hours=None, days=10,
                source="app", book=None):
        out = []
        for i in range(n):
            b = book or make_book(db, user, title=f"Book {i}", kind=kind, total_pages=pages, authors=authors)
            start = date(year, 1 + i % 12, 1)
            out.append(make_read(
                db, user, b, status="finished", started_on=start, finished_on=start + timedelta(days=days - 1),
                rating=rating, source="bookmory" if hours else source,
                imported_time_seconds=round(hours * 3600) if hours else None))
        return out
    return _finish


@pytest.fixture
def log(db, user):
    """Log running progress, one session a day, in a new unfinished read of a 5 000 page book."""
    def _log(*progress, start=date(Y, 6, 1), hours=None, source="app", unit="pages", pages=5000, kind="fiction"):
        r = make_read(db, user, make_book(db, user, total_pages=pages, kind=kind), unit=unit, started_on=start)
        for i, p in enumerate(progress):
            make_session(db, user, r, start + timedelta(days=i), progress=p, source=source,
                         duration=round(hours * 3600) if hours else None)
        return r
    return _log


# --- books finished -----------------------------------------------------------

def test_finished_books_minimum(load, finish, log):
    log(10)
    finish(year=Y - 1)
    assert insights.finished_books(load(), Y) == []
    (r,) = finish()
    assert insights.finished_books(load(), Y) == [r]


def test_finished_books_by_finish_date(load, finish):
    late = finish(days=20)[0]
    early = finish(days=5)[0]
    old = finish(year=Y - 1)[0]
    assert insights.finished_books(load(), Y) == [early, late]
    assert insights.finished_books(load(), None) == [old, early, late]


def test_comparison_needs_a_book_in_both_years(load, finish):
    finish(2, pages=300)
    assert insights.compared(load(), Y) is None
    assert insights.compared(load(), Y + 1) is None
    finish(1, year=Y - 1, pages=1000)
    assert insights.compared(load(), Y) == (1, -400)
    assert insights.compared(load(), None) is None


def test_comparison_leaves_out_unknown_pages(load, finish):
    finish(2)
    finish(1, year=Y - 1, pages=None)
    assert insights.compared(load(), Y) == (1, None)
    finish(1, year=Y - 1, pages=200)
    assert insights.compared(load(), Y) == (0, 400)


# --- reading days -------------------------------------------------------------

def test_day_books_minimum(load, finish, log):
    start, end = date(Y, 6, 1), date(Y, 6, 3)
    assert not any(b.read for b in insights.day_books(load(), start, end))
    log(30, start=date(Y, 6, 2))
    assert insights.day_books(load(), start, end) == [
        insights.DayBook(date(Y, 6, 1), False, None),
        insights.DayBook(date(Y, 6, 2), True, 30),
        insights.DayBook(date(Y, 6, 3), False, None),
    ]


def test_day_books_tell_logs_from_estimates(db, user, load, finish, log):
    imported = finish(source="bookmory", days=3)[0]
    make_session(db, user, imported, date(Y, 1, 3), text="words", source="gdoc", retelling_source="imported")
    january = insights.day_books(load(), date(Y, 1, 1), date(Y, 1, 31))
    assert not any(b.read for b in january)
    assert [b.estimated for b in january[:4]] == [100, 100, 100, None]
    log(20, 40, source="backfill")
    log(15)  # a real log on a filled-in day: only its own pages show
    log(10, start=date(Y, 6, 3))
    days = insights.day_books(load(), date(Y, 6, 1), date(Y, 6, 3))
    assert [(b.read, b.pages, b.estimated, b.filled) for b in days] == [
        (True, 15, None, False), (True, None, 20, True), (True, 10, None, False)]


def test_day_books_without_usable_pages_have_no_number(load, log):
    log(None)                                                # logged without a page
    log(20, 20, start=date(Y, 6, 2))                         # the second day made no progress
    log(50, start=date(Y, 6, 4), unit="percent", pages=None)  # can't be converted
    log(50, start=date(Y, 6, 5), unit="percent", pages=200)
    log(7, start=date(Y, 6, 5))
    days = insights.day_books(load(), date(Y, 6, 1), date(Y, 6, 5))
    assert [(b.read, b.pages) for b in days] == [(True, None), (True, 20), (True, None), (True, None), (True, 107)]


def test_day_books_catch_up_has_no_number(db, user, load, log):
    r = log(250, 280)
    r.source = "bookmory"  # imported while being read, then continued here
    days = insights.day_books(load(), date(Y, 6, 1), date(Y, 6, 2))
    assert [(b.read, b.pages, b.estimated, b.filled) for b in days] == [(True, None, 250, False), (True, 30, None, False)]
    log(15)                # another book on the catch-up day
    assert insights.day_books(load(), date(Y, 6, 1), date(Y, 6, 1))[0].pages == 15


def test_day_books_book_logged_only_when_finished_has_no_number(db, user, load, finish):
    r = finish(days=3)[0]
    make_session(db, user, r, date(Y, 1, 3), progress=300)
    days = insights.day_books(load(), date(Y, 1, 2), date(Y, 1, 3))
    assert [(b.read, b.pages) for b in days] == [(False, None), (True, None)]


def test_days_in_row_minimum(load, log):
    log(10, start=TODAY)
    assert insights.days_in_row(load(), TODAY) is None
    log(10, start=TODAY - timedelta(days=1))
    assert insights.days_in_row(load(), TODAY) == 2


def test_filled_in_days_are_reading_but_no_streak(db, user, load, log):
    """A book read a page a day all year, added in one go on 31 December."""
    log(*range(1, 365), start=date(Y, 1, 1), source="backfill")
    log(30, 60, 90, start=date(Y, 12, 29))
    d, new_year = load(), date(Y + 1, 1, 1)
    assert insights.days_in_row(d, new_year) == 3
    assert insights.reading_day_count(d, Y, new_year) == 365
    assert insights.reading_day_count(d, Y + 1, new_year) == 0
    assert insights.reading_day_count(d, None, new_year) == 365
    assert insights.reading_day_count(d, Y, date(Y, 1, 10)) == 10
    december = insights.day_books(d, date(Y, 12, 28), date(Y, 12, 31))
    assert [b.pages for b in december] == [None, 30, 30, 30]


def test_filled_in_day_does_not_bridge_a_gap(load, log):
    log(10, start=TODAY - timedelta(days=2))
    log(10, start=TODAY - timedelta(days=1), source="backfill")
    log(10, start=TODAY)
    assert stats.streak(load(), TODAY) == 1


# --- speed and hours ----------------------------------------------------------

def test_speed_minimum(load, log):
    log(30, 70, hours=1)
    log(40, start=date(Y - 1, 6, 1), hours=1)  # another year's entry doesn't help this year
    assert insights.speed(load(), Y) is None
    log(50, hours=1)
    s = insights.speed(load(), Y)
    assert s.overall == 40.0
    assert (s.earlier, s.fiction, s.nonfiction, s.books, s.left_out) == ([], None, None, [], 0)


def test_speed_column_of_books_minimum(load, finish):
    finish(3, pages=300, hours=5)
    finish(1, pages=300, hours=10, kind="nonfiction")
    assert insights.speed(load(), Y).books == []
    finish(1, pages=300, hours=4)
    assert sorted(insights.speed(load(), Y).books) == [(30, True), (60, False), (60, False), (60, False), (75, False)]


def test_a_book_speed_is_timed_pages_over_timed_hours(db, user, load, finish):
    finish(4, pages=300, hours=5)
    r = make_read(db, user, make_book(db, user, total_pages=400), status="finished",
                  started_on=date(Y - 1, 12, 30), finished_on=date(Y, 1, 2))
    for on, page, hours in ((date(Y - 1, 12, 30), 100, 1), (date(Y - 1, 12, 31), 200, None), (date(Y, 1, 1), 260, 3)):
        make_session(db, user, r, on, progress=page, duration=hours * 3600 if hours else None)
    s = insights.speed(load(), Y)
    assert (40, False) in s.books and s.left_out == 0  # 160 timed pages in 4 hours, over both years


def test_speed_earlier_years_minimum(load, finish):
    finish(3, hours=5)
    finish(2, year=Y - 1, hours=6)
    finish(3, year=Y - 2, hours=10)
    finish(3, year=Y + 1, hours=10)
    assert insights.speed(load(), Y).earlier == [(Y - 2, 30.0)]
    finish(1, year=Y - 1, hours=6)
    assert insights.speed(load(), Y).earlier == [(Y - 2, 30.0), (Y - 1, 50.0)]
    assert insights.speed(load(), None).earlier == []


def test_speed_by_kind_minimum(load, finish):
    finish(3, hours=5)
    finish(2, hours=10, kind="nonfiction")
    s = insights.speed(load(), Y)
    assert s.fiction is None and s.nonfiction is None
    finish(1, hours=10, kind="nonfiction")
    s = insights.speed(load(), Y)
    assert (s.fiction, s.nonfiction) == (60.0, 30.0)


def test_speed_ignores_impossible(load, finish):
    finish(3, hours=5)
    finish(1, pages=438, hours=1)
    finish(1)  # no time at all
    s = insights.speed(load(), Y)
    assert s.overall == 60.0 and s.left_out == 2 and s.books == []


def test_hours_minimum(load, finish, log):
    finish()
    log(10)
    assert insights.hours(load(), Y) is None
    log(500, hours=0.5)  # no believable speed, but the time is real
    assert insights.hours(load(), Y) == 0.5
    assert insights.speed(load(), Y) is None
    finish(year=Y - 1, hours=2)
    assert insights.hours(load(), Y) == 0.5 and insights.hours(load(), None) == 2.5


def test_speed_and_hours_need_tracking_on(load, finish):
    finish(5, hours=5)
    d = load(timed=False)
    assert insights.speed(d, Y) is None and insights.hours(d, Y) is None
    d = load(timed=True)
    assert insights.speed(d, Y) is not None and insights.hours(d, Y) == 25


# --- pages --------------------------------------------------------------------

def test_pages_minimum(load, log):
    log(None)
    log(80, start=date(Y - 1, 6, 1))
    d = load()
    assert insights.pages_read(d, Y) is None and insights.pages_a_day(d, Y, TODAY) is None
    log(1, start=TODAY)
    d = load()
    assert insights.pages_read(d, Y) == 1 and insights.pages_a_day(d, Y, TODAY) == 1
    assert insights.pages_read(d, None) == 81 and insights.pages_a_day(d, None, TODAY) is None


def test_pages_a_day_in_the_current_month(load, log):
    assert insights.pages_a_day_in_month(load(), TODAY, TODAY) is None
    first = TODAY.replace(day=1)
    begun = TODAY - timedelta(days=1)
    log(10, 20, start=begun)
    assert insights.pages_a_day_in_month(load(), TODAY, TODAY) == 10  # began mid-month: two days, not the whole month
    log(400, start=first - timedelta(days=3))
    assert insights.pages_a_day_in_month(load(), TODAY, TODAY) == pytest.approx(20 / TODAY.day)


def test_pages_a_day_in_a_past_month(load, log):
    log(300, start=date(Y, 11, 1))
    assert insights.pages_a_day_in_month(load(), date(Y, 11, 1), TODAY) == 10  # all 30 days
    log(40, start=date(Y, 10, 30))
    assert insights.pages_a_day_in_month(load(), date(Y, 10, 1), TODAY) == 20  # from the first reading day
    assert insights.pages_a_day_in_month(load(), date(Y, 9, 1), TODAY) is None


def test_first_month_of_pages(load, log, finish):
    assert insights.first_month_of_pages(load()) is None
    log(10, start=date(Y, 6, 20))
    assert insights.first_month_of_pages(load()) == date(Y, 6, 1)
    finish(year=Y - 1, source="bookmory")
    assert insights.first_month_of_pages(load()) == date(Y - 1, 1, 1)


def test_stack_minimum(load, log, finish):
    log(299)
    finish(1, pages=700, days=9, source="bookmory")
    assert insights.stack_metres(load()) is None
    log(1)
    assert insights.stack_metres(load()) == pytest.approx(0.05)


@pytest.mark.parametrize("pages, shown", [(999.6, False), (999.99, False), (1000 - 1e-9, True)])
def test_stack_absorbs_only_float_error(load, log, pages, shown):
    log(pages)
    assert (insights.stack_metres(load()) is not None) == shown


def test_page_sources(load, log, finish):
    assert insights.page_sources(load()) == (False, False)
    log(10)
    assert insights.page_sources(load()) == (True, False)
    finish(source="bookmory")
    assert insights.page_sources(load()) == (True, True)


def test_page_sources_all_estimated(load, finish):
    finish(source="bookmory")
    assert insights.page_sources(load()) == (False, True)


def test_first_year_of_pages(load, log, finish):
    finish(year=Y - 3)  # neither logged nor imported: no pages to count
    assert insights.first_year_of_pages(load()) is None
    log(10)
    assert insights.first_year_of_pages(load()) == Y
    finish(year=Y - 2, source="bookmory")
    assert insights.first_year_of_pages(load()) == Y - 2


# --- books you couldn't put down ----------------------------------------------

def test_page_turners_minimum(load, finish):
    finish(1, days=2)
    finish(1, days=10)
    finish(1, pages=None)
    assert insights.page_turners(load(), Y) == []
    finish(1, days=3)
    assert [days for _, days in insights.page_turners(load(), Y)] == [2, 3, 10]


def test_page_turners_at_most_four(load, finish):
    for days in (2, 3, 4, 5, 6):
        finish(1, days=days)
    assert [days for _, days in insights.page_turners(load(), Y)] == [2, 3, 4, 5]


def test_page_turners_are_different_books(load, finish):
    book = finish(1, days=6)[0].book
    fastest = finish(1, days=3, book=book)[0]
    finish(1, days=5)
    assert insights.page_turners(load(), Y) == []  # three reads, two books
    finish(1, days=4)
    turners = insights.page_turners(load(), Y)
    assert [days for _, days in turners] == [3, 4, 5] and turners[0][0] == fastest


def test_page_turners_skip_bad_dates(load, finish):
    good = finish(3, days=5)
    finish(1, days=1)
    finish(1, days=-3)
    finish(1)[0].started_on = None
    assert {r.id for r, _ in insights.page_turners(load(), Y)} == {r.id for r in good}


@pytest.fixture
def read_logged(db, user):
    """A finished book logged in the app: {days from 1 June: page reached}."""
    def _read(logs, pages=None, book=None, source="app", **kw):
        pages = pages or max(logs.values())
        b = book or make_book(db, user, total_pages=pages)
        days = [date(Y, 6, 1) + timedelta(days=i) for i in logs]
        r = make_read(db, user, b, status="finished", started_on=date(Y, 6, 1), finished_on=days[-1], **kw)
        for day, at in zip(days, logs.values(), strict=True):
            make_session(db, user, r, day, progress=at, source=source)
        return r
    return _read


def test_best_day_comes_from_the_logs(load, db, user, read_logged):
    r = read_logged({0: 10, 1: 100, 3: 320})
    make_session(db, user, r, date(Y, 6, 2), progress=165)  # a second log that day
    [t] = insights.logged_turners(load(), Y)
    assert (t.read, t.days, t.best, t.best_day) == (r, 3, 155, date(Y, 6, 4))
    assert insights.logged_turners(load(), Y - 1) == [] and len(insights.logged_turners(load(), None)) == 1


def test_logged_turners_order_by_best_day_not_average(load, read_logged):
    steady = read_logged({0: 120, 1: 240})
    peak = read_logged({0: 5, 1: 205, 2: 210, 3: 215})
    assert [t.read for t in insights.logged_turners(load(), Y)] == [peak, steady]
    for _ in range(4):
        read_logged({0: 50, 1: 100})
    assert len(insights.logged_turners(load(), Y)) == 4


def test_no_best_day_without_full_logs(load, db, user, read_logged, finish):
    read_logged({0: 100, 1: 200}, source="backfill")
    read_logged({0: 100, 1: 200}).source = "bookmory"
    read_logged({0: 100, 1: 200}, start_value=50)
    read_logged({0: 300})                                    # in one sitting
    half = read_logged({0: 20, 1: 40}, source="backfill")    # added mid-read, then logged
    make_session(db, user, half, date(Y, 6, 3), progress=200)
    assert insights.logged_turners(load(), Y) == []
    assert len(insights.page_turners(load(), Y)) == 4


def test_a_book_is_in_one_list_only(load, read_logged, finish):
    r = read_logged({0: 100, 1: 300})
    read_logged({0: 50, 1: 300}, book=r.book)  # the better reread stands for the book
    finish(3, days=5)
    finish(1, days=2, book=r.book)
    assert [t.best for t in insights.logged_turners(load(), Y)] == [250]
    simple = insights.page_turners(load(), Y)
    assert len(simple) == 3 and r.book_id not in {x.book_id for x, _ in simple}


def test_biggest_days(load, log, finish):
    finish(3, source="bookmory", days=2)       # estimated: 150 a day
    log(400, 800, start=date(Y, 2, 1), source="backfill")
    a = log(30, 100, start=date(Y, 6, 1))
    assert insights.biggest_days(load(), Y) == []
    b = log(50, start=date(Y, 6, 1))
    log(60, start=date(Y, 6, 9))
    days = insights.biggest_days(load(), Y)
    assert [(x.day, x.pages) for x in days] == [(date(Y, 6, 1), 80), (date(Y, 6, 2), 70), (date(Y, 6, 9), 60)]
    assert days[0].books == [b.book, a.book]  # most pages first
    log(1, 2, 90, start=date(Y, 7, 1))
    assert len(insights.biggest_days(load(), Y)) == 4 and insights.biggest_days(load(), Y - 1) == []


# --- book lengths -------------------------------------------------------------

def test_book_lengths_minimum(load, finish):
    finish(3, pages=400)
    finish(2, year=Y - 1, pages=300)
    finish(1, year=Y - 1, pages=None)
    assert insights.book_lengths(load(), Y) == []
    assert insights.book_lengths(load(), None) == []
    finish(1, year=Y - 1, pages=360)
    assert insights.book_lengths(load(), Y) == [(Y - 1, 320), (Y, 400)]


def test_book_lengths_years(load, finish):
    for ago, pages in ((4, 100), (3, 200), (2, 300), (1, 400)):
        finish(3, year=Y - ago, pages=pages)
    assert insights.book_lengths(load(), Y) == []  # the viewed year has nothing itself
    assert insights.book_lengths(load(), Y - 1) == [(Y - 3, 200), (Y - 2, 300), (Y - 1, 400)]
    assert insights.book_lengths(load(), None) == [(Y - 3, 200), (Y - 2, 300), (Y - 1, 400)]


# --- the book you've written --------------------------------------------------

def test_written_pages_minimum(db, user, load, log):
    r = log(10)
    make_session(db, user, r, date(Y - 1, 1, 1), text="word " * 1500)
    make_session(db, user, r, date(Y, 1, 2), text="word " * 1499)
    assert insights.written_pages(load()) is None
    make_session(db, user, r, date(Y, 1, 3), text="word")
    assert insights.written_pages(load()) == (3000, 10)


def test_written_pages_needs_retellings_on(db, user, load, log):
    make_session(db, user, log(10), date(Y, 1, 1), text="word " * 3299)
    assert insights.written_pages(load(retellings=False)) is None
    assert insights.written_pages(load(retellings=True)) == (3299, 10)


# --- authors ------------------------------------------------------------------

def test_top_authors_needs_five_books(load, finish):
    finish(2, authors="A. Writer")
    finish(2, authors="B. Writer")
    finish(1, authors="C. Writer", pages=None)
    finish(1, authors="")
    assert insights.top_authors(load(), Y) == []
    finish(1, authors="C. Writer", pages=700)
    assert [(name, len(books), pages) for name, books, pages in insights.top_authors(load(), Y)] == [
        ("C. Writer", 1, 700), ("A. Writer", 2, 600), ("B. Writer", 2, 600)]


def test_top_authors_needs_one_read_twice(load, finish):
    for name in "ABCDE":
        finish(1, authors=f"{name}. Writer")
    assert insights.top_authors(load(), Y) == []
    finish(1, authors="E. Writer")
    top = insights.top_authors(load(), Y)
    assert len(top) == 4 and top[0][0] == "E. Writer" and top[0][2] == 600


def test_first_author_only(load, finish):
    finish(1, authors="A. Writer, T. Translator")
    finish(1, authors="A. Writer")
    finish(3, authors="B. Writer,T. Translator")
    assert [(name, pages) for name, _, pages in insights.top_authors(load(), Y)] == [
        ("B. Writer", 900), ("A. Writer", 600)]


# --- kinds, stars, series -----------------------------------------------------

def test_kinds_minimum(load, finish):
    finish(2)
    finish(1, year=Y - 1, kind="nonfiction")
    assert insights.kinds(load(), Y) is None
    assert insights.kinds(load(), None) == (2, 1)
    finish(1, kind="nonfiction")
    assert insights.kinds(load(), Y) == (2, 1)


def test_five_stars_minimum(load, finish):
    first = finish(2, rating=5)
    finish(1, rating=4.5)
    finish(1)
    assert insights.five_stars(load(), Y) == []
    third = finish(1, rating=5, days=20)
    assert insights.five_stars(load(), Y) == [first[0].book, third[0].book, first[1].book]


def test_reread_counts_twice_in_pages_once_in_five_stars(load, finish):
    book = finish(1, rating=5)[0].book
    finish(1, rating=5, book=book)
    finish(1, rating=5)
    finish(1, year=Y - 1)
    d = load()
    assert insights.compared(d, Y) == (2, 600)
    assert insights.five_stars(d, Y) == []  # three five-star reads, two books
    finish(1, rating=5)
    assert len(insights.five_stars(load(), Y)) == 3


def test_series_minimum(db, user, load):
    """The series list stays in stats.py; it already starts at one series with a finished book."""
    b = make_book(db, user, series=make_series(db, user, "Saga"), series_number=1)
    r = make_read(db, user, b, started_on=date(Y, 1, 1))
    assert stats.series_tracker(load()) == []
    r.status, r.finished_on = "finished", date(Y, 1, 5)
    assert len(stats.series_tracker(load())) == 1


# --- nobody's data ------------------------------------------------------------

@pytest.mark.parametrize("year", [Y, None])
def test_new_account_has_no_statistics(load, year):
    d = load()
    for f in (insights.compared, insights.speed, insights.hours, insights.kinds, insights.pages_read):
        assert f(d, year) is None, f.__name__
    for f in (insights.finished_books, insights.page_turners, insights.logged_turners, insights.biggest_days, insights.book_lengths, insights.top_authors,
              insights.five_stars):
        assert f(d, year) == [], f.__name__
    assert insights.pages_a_day(d, year, TODAY) is None and insights.days_in_row(d, TODAY) is None
    assert insights.written_pages(d) is None and insights.stack_metres(d) is None
