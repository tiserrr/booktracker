from datetime import date

import pytest

from app.domain import stats
from app.domain.preferences import get_prefs
from tests.factories import make_book, make_read, make_series, make_session

Y = 2026
TODAY = date(2026, 12, 8)


def data(db, user):
    db.commit()
    return stats.load_stats_data(db, user)


def finished(db, user, title, kind, started, ended, pages=300, rating=None, source="app", series=None, num=None):
    b = make_book(db, user, title=title, kind=kind, total_pages=pages, series=series, series_number=num, source=source)
    r = make_read(db, user, b, status="finished", started_on=started, finished_on=ended, rating=rating, source=source)
    return b, r


def test_books_per_month_split(db, user):
    finished(db, user, "A", "fiction", date(Y, 1, 1), date(Y, 1, 10))
    finished(db, user, "B", "nonfiction", date(Y, 1, 5), date(Y, 1, 20))
    finished(db, user, "C", "fiction", date(Y, 3, 1), date(Y, 3, 2))
    finished(db, user, "Old", "fiction", date(2025, 3, 1), date(2025, 3, 2))
    months = stats.books_per_month(data(db, user), Y)
    assert len(months) == 12
    assert (months[0].fiction, months[0].nonfiction) == (1, 1)
    assert (months[2].fiction, months[2].nonfiction) == (1, 0)
    assert sum(m.fiction + m.nonfiction for m in months) == 3


def test_estimated_pages_spread_across_months(db, user):
    finished(db, user, "Imp", "fiction", date(Y, 1, 30), date(Y, 2, 1), pages=310, source="bookmory")
    m = stats.pages_per_month(data(db, user), Y)
    assert round(m[0].estimated, 2) == 206.67 and round(m[1].estimated, 2) == 103.33
    assert m[0].actual == 0


def test_estimated_not_used_when_read_has_progress_sessions(db, user):
    _, r = finished(db, user, "Imp", "fiction", date(Y, 1, 1), date(Y, 1, 31), pages=300, source="bookmory")
    make_session(db, user, r, date(Y, 1, 15), progress=120, source="app")
    make_session(db, user, r, date(Y, 1, 16), progress=150, source="app")
    m = stats.pages_per_month(data(db, user), Y)
    # Not the book's 300: only the 120 before the first log here are an estimate.
    assert round(m[0].estimated, 6) == 120 and m[0].actual == 30


def test_estimated_still_used_when_only_retelling_sessions(db, user):
    _, r = finished(db, user, "Imp", "fiction", date(Y, 1, 1), date(Y, 1, 31), pages=310, source="bookmory")
    make_session(db, user, r, date(Y, 1, 31), text="переказ", source="gdoc", retelling_source="imported")
    assert round(stats.pages_per_month(data(db, user), Y)[0].estimated) == 310


def continued_import(db, user, started=date(Y, 1, 30), logs=((date(Y, 2, 2), 200), (date(Y, 2, 3), 230)), **kw):
    """A book imported while being read, then logged here."""
    r = make_read(db, user, make_book(db, user, total_pages=400), started_on=started, source="bookmory", **kw)
    for on, page in logs:
        make_session(db, user, r, on, progress=page, duration=3600)
    return r


def test_first_log_of_a_continued_import_is_spread(db, user):
    continued_import(db, user)  # 200 pages over 30 January to 2 February, then 30 real ones
    m = stats.pages_per_month(data(db, user), Y)
    assert (m[0].estimated, m[0].actual) == (100, 0) and (m[1].estimated, m[1].actual) == (100, 30)


def test_page_zero_is_not_the_catch_up_of_a_continued_import(db, user):
    continued_import(db, user, logs=((date(Y, 1, 31), 0), (date(Y, 2, 2), 200), (date(Y, 2, 3), 230)))
    d = data(db, user)
    m = stats.pages_per_month(d, Y)
    assert (m[0].estimated, m[0].actual) == (100, 0) and (m[1].estimated, m[1].actual) == (100, 30)
    assert [pages for _, _, pages, _ in stats._timed_entries(d)] == [30]


@pytest.mark.parametrize("started", [None, date(Y, 5, 1)])
def test_catch_up_without_a_valid_start_is_estimated_on_its_day(db, user, started):
    continued_import(db, user, started=started)
    m = stats.pages_per_month(data(db, user), Y)
    assert (m[1].estimated, m[1].actual) == (200, 30) and stats.total_pages(data(db, user), Y) == 230


def test_known_start_page_is_not_a_catch_up(db, user):
    continued_import(db, user, start_value=180)
    m = stats.pages_per_month(data(db, user), Y)
    assert (m[1].estimated, m[1].actual) == (0, 50)


def test_book_logged_only_when_finished_is_spread(db, user):
    _, r = finished(db, user, "A", "fiction", date(Y, 1, 31), date(Y, 2, 1), pages=300)
    make_session(db, user, r, date(Y, 2, 1), progress=300)
    m = stats.pages_per_month(data(db, user), Y)
    assert (m[0].estimated, m[1].estimated) == (150, 150) and m[1].actual == 0


@pytest.mark.parametrize("started, status, logs", [
    (date(Y, 2, 1), "finished", ((1, 300),)),             # read in one day
    (date(Y, 1, 1), "reading", ((1, 300),)),              # not finished
    (date(Y, 1, 1), "finished", ((1, 100), (2, 300))),    # logged along the way
])
def test_other_first_logs_are_real(db, user, started, status, logs):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b, status=status, started_on=started,
                  finished_on=date(Y, 2, logs[-1][0]) if status == "finished" else None)
    for day, page in logs:
        make_session(db, user, r, date(Y, 2, day), progress=page)
    m = stats.pages_per_month(data(db, user), Y)
    assert m[1].actual == 300 and sum(x.estimated for x in m) == 0


def test_backfilled_pages_are_estimated(db, user):
    r = make_read(db, user, make_book(db, user, total_pages=300), started_on=date(Y, 2, 1))
    make_session(db, user, r, date(Y, 2, 1), progress=40, source="backfill")
    make_session(db, user, r, date(Y, 2, 2), progress=55)
    m = stats.pages_per_month(data(db, user), Y)[1]
    assert (m.estimated, m.actual) == (40, 15)


def test_abandoned_reads_count_only_actual(db, user):
    b = make_book(db, user, total_pages=400)
    make_read(db, user, b, status="abandoned", started_on=date(Y, 2, 1), finished_on=date(Y, 2, 10), source="bookmory")
    assert sum(m.estimated for m in stats.pages_per_month(data(db, user), Y)) == 0


def test_actual_pages_from_percent_unit(db, user):
    b = make_book(db, user, total_pages=200)
    r = make_read(db, user, b, unit="percent", started_on=date(Y, 4, 1))
    make_session(db, user, r, date(Y, 4, 2), progress=25)
    assert stats.pages_per_month(data(db, user), Y)[3].actual == 50


def test_goal_ahead_behind(db, user):
    get_prefs(db, user).yearly_goals = {"2026": 30}
    for i in range(25):
        finished(db, user, f"B{i}", "fiction", date(Y, 1, 1), date(Y, 1 + i % 11, 1))
    g = stats.goal_progress(data(db, user), Y, TODAY)
    assert g.finished == 25 and g.goal == 30
    assert round(g.ahead_by, 2) == round(25 - 30 * 342 / 365, 2)


def test_goal_none_without_goal(db, user):
    g = stats.goal_progress(data(db, user), Y, TODAY)
    assert g.goal is None and g.ahead_by is None and g.finished == 0


def test_streak_counts_app_sessions_only(db, user):
    b = make_book(db, user)
    r = make_read(db, user, b)
    for d in (5, 6, 7):
        make_session(db, user, r, date(Y, 12, d), text="x", source="gdoc")
    assert stats.streak(data(db, user), TODAY) == 0
    assert stats.reading_days(data(db, user), date(Y, 12, 1), TODAY) == set()


def test_streak_uses_user_today(db, user):
    b = make_book(db, user)
    r = make_read(db, user, b)
    for d in (5, 6, 7):
        make_session(db, user, r, date(Y, 12, d), progress=d)
    assert stats.streak(data(db, user), date(Y, 12, 8)) == 3
    assert stats.streak(data(db, user), date(Y, 12, 7)) == 3
    assert stats.streak(data(db, user), date(Y, 12, 9)) == 0


def test_current_reads_with_eta(db, user):
    b = make_book(db, user, total_pages=380)
    r = make_read(db, user, b, started_on=date(Y, 11, 30))
    make_session(db, user, r, date(Y, 12, 1), progress=100)
    make_session(db, user, r, date(Y, 12, 7), progress=212)
    (cur,) = stats.current_reads(data(db, user), date(Y, 12, 7))
    assert cur.book.id == b.id and round(cur.fraction, 3) == round(212 / 380, 3) and cur.eta == date(Y, 12, 16)


def test_days_per_book(db, user):
    finished(db, user, "A", "fiction", date(Y, 1, 1), date(Y, 1, 10), pages=300)
    finished(db, user, "B", "fiction", date(Y, 2, 1), date(Y, 2, 2), pages=100)
    assert stats.days_per_book(data(db, user), Y) == (6.0, 200.0)


def test_kind_split(db, user):
    finished(db, user, "A", "fiction", date(Y, 1, 1), date(Y, 1, 10), pages=300, source="bookmory")
    finished(db, user, "B", "nonfiction", date(Y, 2, 1), date(Y, 2, 2), pages=100, source="bookmory")
    s = stats.kind_split(data(db, user), Y)
    assert s["fiction"]["books"] == 1 and round(s["fiction"]["pages"]) == 300
    assert s["nonfiction"]["books"] == 1 and round(s["nonfiction"]["pages"]) == 100


def test_ratings(db, user):
    finished(db, user, "A", "fiction", date(Y, 1, 1), date(Y, 1, 10), rating=5)
    finished(db, user, "B", "fiction", date(Y, 1, 1), date(Y, 2, 10), rating=5)
    finished(db, user, "C", "fiction", date(Y, 1, 1), date(Y, 3, 10), rating=3.5)
    finished(db, user, "D", "fiction", date(Y, 1, 1), date(Y, 3, 10))
    r = stats.ratings(data(db, user), Y)
    assert r.distribution == {5.0: 2, 3.5: 1}
    assert [b.title for b in r.top] == ["B", "A", "C"]


def test_series_next_book(db, user):
    dune = make_series(db, user, "Dune")
    finished(db, user, "Dune", "fiction", date(Y, 1, 1), date(Y, 1, 5), series=dune, num=1)
    finished(db, user, "Messiah", "fiction", date(Y, 1, 6), date(Y, 1, 9), series=dune, num=2)
    children = make_book(db, user, title="Children", series=dune, series_number=3)
    fnd = make_series(db, user, "Foundation")
    finished(db, user, "Foundation", "fiction", date(Y, 1, 1), date(Y, 1, 5), series=fnd, num=1)
    by_name = {s.series.name: s for s in stats.series_tracker(data(db, user))}
    assert by_name["Dune"].finished_numbers == [1, 2] and by_name["Dune"].next_book.id == children.id
    assert by_name["Foundation"].next_number == 2 and by_name["Foundation"].next_book is None


def test_retelling_stats(db, user):
    _, r = finished(db, user, "A", "fiction", date(Y, 1, 1), date(Y, 1, 10))
    make_session(db, user, r, date(Y, 1, 2), progress=10, text="один два три")
    make_session(db, user, r, date(Y, 1, 3), progress=20)
    finished(db, user, "B", "fiction", date(Y, 1, 1), date(Y, 1, 10))
    rs = stats.retelling_stats(data(db, user), Y)
    assert rs.words_per_month[0] == 3 and rs.with_retelling == 1 and rs.without_retelling == 1
    assert [x.title for x in rs.books_without] == ["B"]


def _timed(db, user, values):
    b = make_book(db, user, total_pages=1000)
    r = make_read(db, user, b, started_on=date(Y, 6, 1))
    for i, (p, dur) in enumerate(values):
        make_session(db, user, r, date(Y, 6, 2 + i), progress=p, duration=dur)


def test_pages_per_hour_ignores_untimed_and_implausible(db, user):
    _timed(db, user, [(30, 3600), (70, 3600), (570, 3600), (590, None)])
    assert stats.time_stats(data(db, user), Y).pages_per_hour is None
    b = make_book(db, user, total_pages=1000)
    r = make_read(db, user, b, started_on=date(Y, 7, 1))
    make_session(db, user, r, date(Y, 7, 2), progress=35, duration=3600)
    assert stats.time_stats(data(db, user), Y).pages_per_hour == 35.0


def test_catch_up_never_gives_speed(db, user):
    continued_import(db, user, logs=((date(Y, 2, 2), 100), (date(Y, 2, 3), 130)))
    assert stats._speed_entries(data(db, user), Y) == [(30, 1)]


def test_duration_of_a_book_logged_only_when_finished_gives_speed(db, user):
    _, r = finished(db, user, "A", "fiction", date(Y, 1, 1), date(Y, 2, 1), pages=300)
    make_session(db, user, r, date(Y, 2, 1), progress=300, duration=5 * 3600)
    assert stats._speed_entries(data(db, user), Y) == [(300, 5)]


@pytest.mark.parametrize("progress, duration, entries", [
    (None, None, [(300, 5)]), (300, None, []), (None, 3600, [])])
def test_imported_time_gives_speed_only_without_logs(db, user, progress, duration, entries):
    r = make_read(db, user, make_book(db, user, total_pages=300), status="finished", started_on=date(Y, 1, 1),
                  finished_on=date(Y, 2, 1), source="bookmory", imported_time_seconds=5 * 3600)
    make_session(db, user, r, date(Y, 1, 20), progress=progress, duration=duration, text="words")
    assert stats._speed_entries(data(db, user), Y) == entries


def test_backfilled_sessions_never_give_speed(db, user):
    r = make_read(db, user, make_book(db, user, total_pages=300), started_on=date(Y, 2, 1))
    make_session(db, user, r, date(Y, 2, 1), progress=40, duration=3600, source="backfill")
    make_session(db, user, r, date(Y, 2, 2), progress=75, duration=3600)
    assert stats._speed_entries(data(db, user), Y) == [(35, 1)]


@pytest.mark.parametrize("pages, counted", [(4.9, False), (5, True), (150, True), (150.1, False)])
def test_speed_limits(db, user, pages, counted):
    _timed(db, user, [(pages, 3600)])
    assert stats._speed_entries(data(db, user), Y) == ([(pages, 1)] if counted else [])


def test_audio_reads_never_give_speed(db, user):
    b = make_book(db, user, total_pages=300, total_minutes=600, fmt="audio")
    r = make_read(db, user, b, unit="minutes", started_on=date(Y, 6, 1))
    for i in range(4):
        make_session(db, user, r, date(Y, 6, 2 + i), progress=60 * (i + 1), duration=3600)
    assert stats.time_stats(data(db, user), Y).pages_per_hour is None


def test_time_stats_hours_and_avg(db, user):
    _timed(db, user, [(30, 3600), (60, 1800)])
    ts = stats.time_stats(data(db, user), Y)
    assert ts.hours_per_month[5] == 1.5 and ts.avg_session_minutes == 45.0


def test_hours_include_imported_time(db, user):
    _timed(db, user, [(30, 3600)])
    b = make_book(db, user, total_pages=100, source="bookmory")
    make_read(db, user, b, status="finished", started_on=date(Y, 2, 20), finished_on=date(Y, 3, 5),
              source="bookmory", imported_time_seconds=7200)
    d = data(db, user)
    ts = stats.time_stats(d, Y)
    assert ts.hours_per_month[2] == 2.0 and ts.hours_per_month[5] == 1.0 and ts.hours_total == 3.0
    assert ts.avg_session_minutes == 60.0  # an imported total is not a session
    assert stats.time_stats(d, None).hours_total == 3.0
    assert stats.time_stats(d, Y - 1).hours_total == 0


def test_imported_time_of_unfinished_reads_is_not_counted(db, user):
    b = make_book(db, user, total_pages=100, source="bookmory")
    make_read(db, user, b, started_on=date(Y, 2, 20), source="bookmory", imported_time_seconds=7200)
    make_read(db, user, b, status="finished", source="bookmory", imported_time_seconds=7200)  # no finish date
    assert stats.time_stats(data(db, user), None).hours_total == 0


def test_all_stats_empty_dataset(db, user):
    d = data(db, user)
    assert sum(m.fiction + m.nonfiction for m in stats.books_per_month(d, Y)) == 0
    assert all(m.actual == 0 and m.estimated == 0 for m in stats.pages_per_month(d, Y))
    assert stats.pages_per_day_avg(d, Y, TODAY) is None
    assert stats.streak(d, TODAY) == 0 and stats.current_reads(d, TODAY) == []
    assert stats.days_per_book(d, Y) == (None, None)
    assert stats.kind_split(d, Y) == {"fiction": {"books": 0, "pages": 0}, "nonfiction": {"books": 0, "pages": 0}}
    assert stats.ratings(d, Y).top == [] and stats.series_tracker(d) == []
    assert stats.retelling_stats(d, Y).with_retelling == 0
    ts = stats.time_stats(d, Y)
    assert ts.avg_session_minutes is None and ts.pages_per_hour is None
    assert stats.books_per_year(d) == []


@pytest.mark.parametrize("year", ["2026", "all"])
def test_api_hides_time_and_retellings_when_off(auth_client, year):
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False, "track_reading_time": False})
    body = auth_client.get("/api/v1/stats", params={"year": year}).json()
    assert "time" not in body and "retellings" not in body
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": True, "track_reading_time": True})
    body = auth_client.get("/api/v1/stats", params={"year": year}).json()
    assert "time" in body and "retellings" in body
