from datetime import date

from app.ui.story import choose, story_reads
from tests.factories import make_book, make_read, make_session


def _reads(db, book):
    db.commit()
    db.refresh(book)
    return book.reads


def test_paragraphs_oldest_first_and_blank_skipped(db, user):
    b = make_book(db, user)
    r = make_read(db, user, b, started_on=date(2025, 1, 1))
    make_session(db, user, r, date(2025, 12, 3), text="C")
    make_session(db, user, r, date(2025, 12, 1), text="A")
    make_session(db, user, r, date(2025, 12, 2), text="  ")
    make_session(db, user, r, date(2025, 12, 4), progress=10)
    [s] = story_reads(_reads(db, b))
    assert s.paragraphs == ["A", "C"]


def test_reads_without_retellings_left_out(db, user):
    b = make_book(db, user)
    blank = make_read(db, user, b, status="finished", started_on=date(2024, 1, 1))
    make_session(db, user, blank, date(2024, 1, 2), text=" \n ")
    make_session(db, user, blank, date(2024, 1, 3), progress=5)
    assert story_reads(_reads(db, b)) == []


def test_newest_read_first_and_year_labels(db, user):
    b = make_book(db, user)
    old = make_read(db, user, b, status="finished", started_on=date(2023, 5, 1))
    new = make_read(db, user, b, status="finished", started_on=date(2025, 3, 2))
    make_session(db, user, old, date(2023, 5, 2), text="old")
    make_session(db, user, new, date(2025, 3, 3), text="new")
    story = story_reads(_reads(db, b))
    assert [s.label for s in story] == ["2025", "2023"]
    assert story[0].read.id == new.id


def test_same_year_labels_get_month(db, user):
    b = make_book(db, user)
    a = make_read(db, user, b, status="finished", started_on=date(2025, 3, 2))
    c = make_read(db, user, b, status="finished", started_on=date(2025, 11, 10))
    make_session(db, user, a, date(2025, 3, 3), text="a")
    make_session(db, user, c, date(2025, 11, 11), text="c")
    assert [s.label for s in story_reads(_reads(db, b))] == ["Nov 2025", "Mar 2025"]


def test_label_without_start_date(db, user):
    b = make_book(db, user)
    r = make_read(db, user, b, status="finished", started_on=None, finished_on=date(2024, 6, 1))
    make_session(db, user, r, date(2024, 6, 1), text="x")
    assert story_reads(_reads(db, b))[0].label == "2024"


def test_choose_defaults(db, user):
    b = make_book(db, user)
    r = make_read(db, user, b, status="finished", started_on=date(2025, 1, 1))
    make_session(db, user, r, date(2025, 1, 2), text="x")
    story = story_reads(_reads(db, b))
    assert choose(story, r, None, None) == ("story", story[0])
    r.status = "reading"
    assert choose(story, r, None, None) == ("sessions", story[0])
    assert choose([], r, "story", None) == ("sessions", None)


def test_choose_read_and_bad_params(db, user):
    b = make_book(db, user)
    older = make_read(db, user, b, status="finished", started_on=date(2023, 1, 1))
    newer = make_read(db, user, b, status="finished", started_on=date(2025, 1, 1))
    make_session(db, user, older, date(2023, 1, 2), text="o")
    make_session(db, user, newer, date(2025, 1, 2), text="n")
    story = story_reads(_reads(db, b))
    assert choose(story, newer, "story", str(older.id))[1].read.id == older.id
    for bad in ("abc", "999999", None, "²", "-1"):
        assert choose(story, newer, "story", bad)[1] is story[0]
    assert choose(story, newer, "xyz", None)[0] == "story"
    newer.status = "reading"
    assert choose(story, newer, "xyz", None)[0] == "sessions"
