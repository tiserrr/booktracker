from datetime import date

from app.domain import progress
from tests.factories import make_book, make_read, make_session


def _deltas(db, user, values, unit="pages"):
    book = make_book(db, user, total_pages=400)
    read = make_read(db, user, book, unit=unit)
    ss = [make_session(db, user, read, date(2026, 12, i + 1), progress=v, text=None if v is not None else "t")
          for i, v in enumerate(values)]
    d = progress.session_deltas(read, ss)
    return [d[s.id] for s in ss]


def test_negative_delta_clamped(db, user):
    assert _deltas(db, user, [50, 40, 60]) == [50, 0, 20]


def test_session_without_progress_carries_previous(db, user):
    assert _deltas(db, user, [50, None, 70]) == [50, None, 20]


def test_start_value_used_for_first_delta(db, user):
    book = make_book(db, user, total_pages=400)
    read = make_read(db, user, book, start_value=100)
    s = make_session(db, user, read, date(2026, 12, 1), progress=130)
    assert progress.session_deltas(read, [s]) == {s.id: 30}


def test_percent_to_pages(db, user):
    assert progress.to_pages(25, "percent", make_book(db, user, total_pages=400)) == 100.0
    assert progress.to_pages(25, "percent", make_book(db, user)) is None


def test_minutes_to_pages_needs_both_totals(db, user):
    assert progress.to_pages(60, "minutes", make_book(db, user, total_pages=300, total_minutes=600)) == 30.0
    assert progress.to_pages(60, "minutes", make_book(db, user, total_minutes=600)) is None
    assert progress.to_pages(60, "minutes", make_book(db, user, total_pages=300)) is None


def test_progress_fraction_by_unit(db, user):
    b = make_book(db, user, total_pages=200)
    r = make_read(db, user, b)
    s = make_session(db, user, r, date(2026, 12, 1), progress=50)
    assert progress.progress_fraction(r, [s], b) == 0.25
    r2 = make_read(db, user, b, unit="percent")
    s2 = make_session(db, user, r2, date(2026, 12, 1), progress=130)
    assert progress.progress_fraction(r2, [s2], b) == 1.0
    b3 = make_book(db, user)
    r3 = make_read(db, user, b3)
    assert progress.progress_fraction(r3, [make_session(db, user, r3, date(2026, 12, 1), progress=5)], b3) is None


def test_pace_needs_two_sessions_and_total(db, user):
    b = make_book(db, user, total_pages=380)
    r = make_read(db, user, b)
    one = [make_session(db, user, r, date(2026, 12, 1), progress=100)]
    assert progress.pace_and_eta(r, one, b, date(2026, 12, 7)) == (None, None)
    nb = make_book(db, user)
    nr = make_read(db, user, nb)
    two = [make_session(db, user, nr, date(2026, 12, d), progress=p) for d, p in ((1, 10), (3, 30))]
    assert progress.pace_and_eta(nr, two, nb, date(2026, 12, 7)) == (None, None)


def test_pace_ignores_sessions_older_than_14_days(db, user):
    b = make_book(db, user, total_pages=380)
    r = make_read(db, user, b)
    ss = [make_session(db, user, r, date(2026, 11, 1), progress=10),
          make_session(db, user, r, date(2026, 12, 6), progress=100)]
    assert progress.pace_and_eta(r, ss, b, date(2026, 12, 7)) == (None, None)


def test_eta_example(db, user):
    book = make_book(db, user, total_pages=380)
    read = make_read(db, user, book)
    sessions = [make_session(db, user, read, date(2026, 12, 1), progress=100),
                make_session(db, user, read, date(2026, 12, 7), progress=212)]
    pace, eta = progress.pace_and_eta(read, sessions, book, date(2026, 12, 7))
    assert round(pace, 1) == 18.7 and eta == date(2026, 12, 16)
