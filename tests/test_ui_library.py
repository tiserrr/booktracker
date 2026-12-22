import re
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app import models
from app.domain import preferences
from app.ui.format import fmt_duration, progress_label
from tests.factories import make_book, make_read, make_series, make_session


def _commit(db):
    db.commit()


def test_library_tabs_filter_by_shelf(auth_client, db, user):
    reading = make_book(db, user, title="Reading One")
    make_read(db, user, reading)
    make_book(db, user, title="Wanted One")
    done = make_book(db, user, title="Finished One")
    make_read(db, user, done, status="finished", started_on=date(2026, 1, 1), finished_on=date(2026, 1, 5))
    paused = make_book(db, user, title="Paused One")
    make_read(db, user, paused, status="paused")
    _commit(db)
    html = auth_client.get("/library").text  # default tab: reading
    assert "Reading One" in html and "Wanted One" not in html
    html = auth_client.get("/library?shelf=want").text
    assert "Wanted One" in html and "Reading One" not in html
    html = auth_client.get("/library?shelf=finished").text
    assert "Finished One" in html and "Paused One" not in html
    html = auth_client.get("/library?shelf=paused_abandoned").text
    assert "Paused One" in html and "Finished One" not in html


def test_library_search_spans_shelves(auth_client, db, user):
    make_book(db, user, title="Dune")
    b = make_book(db, user, title="Dune Messiah")
    make_read(db, user, b)
    make_book(db, user, title="Solaris")
    _commit(db)
    html = auth_client.get("/library?q=dune").text
    assert "Dune Messiah" in html and ">Dune<" in html and "Solaris" not in html


def test_library_requires_login(client):
    r = client.get("/library", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_add_book_manual(auth_client, db):
    r = auth_client.post("/books/new", data={
        "title": "Кобзар", "authors": "Тарас Шевченко", "kind": "fiction", "total_pages": "320",
        "format": "paper", "series_name": "", "series_number": "", "isbn": "", "cover_url": "", "shelf": "want",
    }, follow_redirects=False)
    assert r.status_code == 303
    book = db.query(models.Book).filter_by(title="Кобзар").one()
    assert r.headers["location"] == f"/books/{book.id}"
    assert book.total_pages == 320 and book.series_id is None
    assert "Кобзар" in auth_client.get(r.headers["location"]).text


def test_add_book_invalid_rerenders_form(auth_client):
    r = auth_client.post("/books/new", data={"title": "", "kind": "fiction"})
    assert r.status_code == 422 and "Add a title" in r.text


def test_edit_book(auth_client, db, user):
    b = make_book(db, user, title="Dun")
    _commit(db)
    assert 'value="Dun"' in auth_client.get(f"/books/{b.id}/edit").text
    r = auth_client.post(f"/books/{b.id}/edit", data={"title": "Dune", "kind": "fiction", "series_name": "Dune",
                                                     "series_number": "1"}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(b)
    assert b.title == "Dune" and b.series.name == "Dune" and b.series_number == 1


def test_delete_book(auth_client, db, user):
    b = make_book(db, user)
    _commit(db)
    r = auth_client.post(f"/books/{b.id}/delete", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/library"
    bid = b.id
    db.expire_all()
    assert db.get(models.Book, bid) is None


def test_lookup_partial(auth_client, app, monkeypatch):
    from app.domain import booksearch, openlibrary
    monkeypatch.setattr(booksearch, "search_openlibrary", lambda q, client: [
        openlibrary.BookCandidate("Dune", "Frank Herbert", 412, "9780441013593",
                                  "https://covers.openlibrary.org/b/id/1-M.jpg", "Ace")])
    html = auth_client.get("/books/lookup?q=dune").text
    assert "Dune" in html and "Use this" in html and "412" in html


def test_other_users_book_is_404(other_client, db, user):
    b = make_book(db, user)
    _commit(db)
    assert other_client.get(f"/books/{b.id}").status_code == 404
    assert other_client.post(f"/books/{b.id}/delete").status_code == 404


def test_book_page_hides_retelling_text_when_off(auth_client, db, user):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    s = make_session(db, user, r, date(2026, 12, 1), progress=20, text="Пол прибуває на Арракіс")
    _commit(db)
    assert "Пол прибуває на Арракіс" in auth_client.get(f"/books/{b.id}").text
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False})
    html = auth_client.get(f"/books/{b.id}").text
    assert "Пол прибуває на Арракіс" not in html and "p. 0–20" in html
    db.refresh(s)
    assert s.retelling_text == "Пол прибуває на Арракіс"


def test_book_page_hides_duration_when_tracking_off(auth_client, db, user):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    make_session(db, user, r, date(2026, 12, 1), progress=20, duration=45 * 60)
    _commit(db)
    assert "45 min" not in auth_client.get(f"/books/{b.id}").text
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    assert "45 min" in auth_client.get(f"/books/{b.id}").text


@pytest.mark.parametrize(("unit", "start", "end", "label"), [
    ("pages", 189, 212, "p. 189–212"),
    ("percent", 45, 60, "45–60 %"),
    ("minutes", 130, 185, "2h 10m–3h 05m"),
    ("pages", None, 12, "p. 0–12"),
])
def test_progress_label_by_unit(unit, start, end, label):
    assert progress_label(start, end, unit) == label


def test_progress_labels_on_book_page(auth_client, db, user):
    b = make_book(db, user, total_pages=400)
    r = make_read(db, user, b)
    make_session(db, user, r, date(2026, 12, 1), progress=189)
    make_session(db, user, r, date(2026, 12, 2), progress=212)
    _commit(db)
    html = auth_client.get(f"/books/{b.id}").text
    assert "p. 189–212" in html and "p. 0–189" in html
    assert html.index("p. 189–212") < html.index("p. 0–189")  # newest first


def test_fmt_duration():
    assert fmt_duration(45 * 60) == "45 min" and fmt_duration(3900) == "1h 05m" and fmt_duration(30) == "1 min"


def test_finish_with_rating_flow(auth_client, db, user):
    b = make_book(db, user)
    _commit(db)
    r = auth_client.post(f"/books/{b.id}/start", follow_redirects=False)
    assert r.status_code == 303
    read = db.query(models.Read).filter_by(book_id=b.id).one()
    assert read.status == "reading"
    assert "Finish" in auth_client.get(f"/books/{b.id}").text
    r = auth_client.post(f"/reads/{read.id}/finish", data={"rating": "4.5"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/books/{b.id}"
    db.refresh(read)
    assert read.status == "finished" and read.rating == 4.5 and read.finished_on is not None
    html = auth_client.get(f"/books/{b.id}").text
    assert "Read again" in html and "Start reading" not in html


def test_finish_without_rating(auth_client, db, user):
    b = make_book(db, user)
    read = make_read(db, user, b)
    _commit(db)
    auth_client.post(f"/reads/{read.id}/finish", data={"rating": ""})
    db.refresh(read)
    assert read.status == "finished" and read.rating is None


def test_invalid_transition_is_409(auth_client, db, user):
    b = make_book(db, user)
    read = make_read(db, user, b, status="finished")
    _commit(db)
    assert auth_client.post(f"/reads/{read.id}/pause").status_code == 409


def test_edit_and_delete_session(auth_client, db, user):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    s = make_session(db, user, r, date(2026, 12, 1), progress=20, text="old")
    _commit(db)
    assert "old" in auth_client.get(f"/sessions/{s.id}/edit").text
    resp = auth_client.post(f"/sessions/{s.id}/edit", data={"date": "2026-12-02", "progress_end": "40",
                                                          "retelling_text": "new"}, follow_redirects=False)
    assert resp.status_code == 303 and resp.headers["location"] == f"/books/{b.id}"
    db.refresh(s)
    assert (s.date, s.progress_end, s.retelling_text) == (date(2026, 12, 2), 40, "new")
    resp = auth_client.post(f"/sessions/{s.id}/delete", follow_redirects=False)
    assert resp.status_code == 303
    sid = s.id
    db.expire_all()
    assert db.get(models.ReadingSession, sid) is None


def test_edit_session_keeps_hidden_retelling(auth_client, db, user):
    """Editing with retellings off must not wipe the stored retelling."""
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    s = make_session(db, user, r, date(2026, 12, 1), progress=20, text="keep me")
    _commit(db)
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False})
    assert "keep me" not in auth_client.get(f"/sessions/{s.id}/edit").text
    auth_client.post(f"/sessions/{s.id}/edit", data={"date": "2026-12-01", "progress_end": "25"})
    db.refresh(s)
    assert s.progress_end == 25 and s.retelling_text == "keep me"


def test_book_page_notes_section(auth_client, db, user):
    b = make_book(db, user)
    db.add(models.Note(user_id=user.id, book_id=b.id, date=date(2026, 3, 1), page=12, text="A quote", source="bookmory"))
    _commit(db)
    html = auth_client.get(f"/books/{b.id}").text
    assert "Notes" in html and "A quote" in html


# ---- Story view ----------------------------------------------------------------------

def _finished(db, user, book, year, *texts):
    r = make_read(db, user, book, status="finished", started_on=date(year, 1, 1), finished_on=date(year, 2, 1))
    for i, t in enumerate(texts):
        make_session(db, user, r, date(year, 1, 2 + i), progress=10 * (i + 1), text=t)
    return r


def test_finished_book_opens_on_story(auth_client, db, user):
    b = make_book(db, user, total_pages=300)
    _finished(db, user, b, 2025, "Перше", "Друге")
    _commit(db)
    html = auth_client.get(f"/books/{b.id}").text
    assert 'class="story"' in html and html.index("Перше") < html.index("Друге")
    assert "/sessions/" not in html


def test_reading_book_opens_on_sessions_with_switch(auth_client, db, user):
    b = make_book(db, user, total_pages=300)
    r = make_read(db, user, b)
    make_session(db, user, r, date(2026, 12, 1), progress=20, text="Початок")
    _commit(db)
    html = auth_client.get(f"/books/{b.id}").text
    assert "/sessions/" in html and "?view=story" in html and 'class="story"' not in html
    assert 'class="story"' in auth_client.get(f"/books/{b.id}?view=story").text


def test_no_switch_without_retellings_or_when_off(auth_client, db, user):
    plain = make_book(db, user, title="Plain")
    _finished(db, user, plain, 2025)
    told = make_book(db, user, title="Told")
    _finished(db, user, told, 2025, "Таємниця")
    _commit(db)
    assert "view-switch" not in auth_client.get(f"/books/{plain.id}").text
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False})
    html = auth_client.get(f"/books/{told.id}?view=story").text
    assert "view-switch" not in html and "Таємниця" not in html


def test_read_picker_shows_one_read(auth_client, db, user):
    b = make_book(db, user)
    old = _finished(db, user, b, 2023, "Old")
    _finished(db, user, b, 2025, "New")
    _commit(db)
    html = auth_client.get(f"/books/{b.id}").text
    assert "read-picker" in html and "New" in html and "Old" not in html
    html = auth_client.get(f"/books/{b.id}?view=story&read={old.id}").text
    assert "Old" in html and "New" not in html


def test_story_bad_params_and_foreign_read(auth_client, db, user):
    b = make_book(db, user)
    _finished(db, user, b, 2025, "Свій")
    other = make_book(db, user, title="Other")
    foreign = _finished(db, user, other, 2024, "Чужий")
    _commit(db)
    r = auth_client.get(f"/books/{b.id}?view=xyz&read=abc")
    assert r.status_code == 200 and "Свій" in r.text
    r = auth_client.get(f"/books/{b.id}?view=story&read={foreign.id}")
    assert r.status_code == 200 and "Чужий" not in r.text and "Свій" in r.text


def test_story_escapes_html(auth_client, db, user):
    b = make_book(db, user)
    _finished(db, user, b, 2025, "<b>bold</b>")
    _commit(db)
    assert "&lt;b&gt;bold&lt;/b&gt;" in auth_client.get(f"/books/{b.id}").text


# ---- library grid and book page ----------------------------------------------------------

def _cards(html):
    """The grid's cards, by book title."""
    cards = re.findall(r'<li class="card">.*?</li>', html, re.DOTALL)
    return {re.search(r'class="visually-hidden card-title">(.*?)</span>', c, re.DOTALL)[1]: c for c in cards}


def _caption(card):
    """The visible words under a cover."""
    under = card.split('<div class="caption">', 1)[1]
    under = re.sub(r'<span class="visually-hidden[^"]*">.*?</span>', "", under, flags=re.DOTALL)
    return " ".join(re.sub(r"<[^>]+>", " ", under).split())


def test_library_captions(auth_client, db, user):
    year = date.today().year
    for title, on, rating in [("Rated", date(2024, 6, 3), 4.5), ("Unrated", date(year, 1, 15), None),
                              ("Whole", date(year, 1, 16), 4.0)]:
        make_read(db, user, make_book(db, user, title=title), status="finished", finished_on=on, rating=rating)
    make_read(db, user, make_book(db, user, title="Undated"), status="finished")
    half = make_book(db, user, title="Half", total_pages=400)
    make_session(db, user, make_read(db, user, half), date(year, 1, 2), progress=160)
    make_read(db, user, make_book(db, user, title="Fresh", total_pages=400))
    wanted = make_book(db, user, title="Wanted")
    make_read(db, user, make_book(db, user, title="Shelved"), status="paused")
    make_read(db, user, make_book(db, user, title="Dropped"), status="abandoned")
    make_book(db, user, title="Numbered", series=make_series(db, user, "Dune"), series_number=2)
    _commit(db)

    finished = _cards(auth_client.get("/library?shelf=finished").text)
    assert _caption(finished["Rated"]) == "Jun 2024 4.5 ★"
    assert _caption(finished["Unrated"]) == "January"
    assert _caption(finished["Whole"]) == "January 4 ★"
    assert _caption(finished["Undated"]) == ""

    reading = _cards(auth_client.get("/library?shelf=reading").text)
    assert _caption(reading["Half"]) == "40%"
    assert _caption(reading["Fresh"]) == ""

    want = _cards(auth_client.get("/library?shelf=want").text)
    assert _caption(want["Wanted"]) == "Start"
    assert f'href="/books/{wanted.id}/start"' in want["Wanted"]
    assert 'aria-label="Start reading Wanted"' in want["Wanted"]
    assert _caption(want["Numbered"]) == "Dune #2 Start"

    paused = _cards(auth_client.get("/library?shelf=paused_abandoned").text)
    assert _caption(paused["Shelved"]) == "Paused"
    assert _caption(paused["Dropped"]) == "Abandoned"


def test_library_tab_labels_and_counts(auth_client, db, user):
    make_book(db, user, title="Wanted")
    _commit(db)
    html = auth_client.get("/library").text
    tabs = re.search(r'aria-label="Shelves">(.*?)</nav>', html, re.DOTALL)[1]
    assert " ".join(re.sub(r"<[^>]+>", " ", tabs).split()) == "Reading 0 Want 1 Finished 0 Paused 0"


def test_finished_newest_first(auth_client, db, user):
    for title, on in [("Old", date(2024, 3, 1)), ("Undated", None), ("New", date(2026, 5, 1)),
                      ("Middle", date(2025, 8, 1))]:
        make_read(db, user, make_book(db, user, title=title), status="finished", finished_on=on)
    _commit(db)
    assert list(_cards(auth_client.get("/library?shelf=finished").text)) == ["New", "Middle", "Old", "Undated"]


def test_book_without_image_gets_drawn_cover(auth_client, db, user):
    drawn = make_book(db, user, title="<b>A&B</b>")
    pictured = make_book(db, user, title="Pictured")
    pictured.cover_path = "covers/1.jpg"
    _commit(db)
    for url in ("/library?shelf=want", f"/books/{drawn.id}"):
        html = auth_client.get(url).text
        assert 'class="drawn-cover"' in html and "<b>A&B</b>" not in html
        assert 'aria-label="Cover of &lt;b&gt;A&amp;B&lt;/b&gt;"' in html
    card = _cards(auth_client.get("/library?shelf=want").text)["Pictured"]
    assert 'src="/covers/1.jpg"' in card and "drawn-cover" not in card


def test_book_page_rating_and_nothing_without_data(auth_client, db, user):
    rated, unrated, fresh = (make_book(db, user, title=t) for t in ("Rated", "Unrated", "Fresh"))
    make_read(db, user, rated, status="finished", finished_on=date(2025, 6, 3), rating=4.5)
    make_read(db, user, unrated, status="finished", finished_on=date(2025, 6, 3))
    make_read(db, user, fresh)
    _commit(db)
    assert "4.5 ★" in auth_client.get(f"/books/{rated.id}").text
    assert "stars-inline" not in auth_client.get(f"/books/{unrated.id}").text
    html = auth_client.get(f"/books/{fresh.id}").text
    assert 'class="progress' not in html and "finish around" not in html and "% read" not in html


def _status(client, book) -> str:
    """The book page's status section, down to its buttons."""
    html = client.get(f"/books/{book.id}").text
    status = html.split('class="status"', 1)[1].split("</section>", 1)[0].split('class="actions"', 1)[0]
    return " ".join(status.split())


def test_no_progress_is_said_only_when_nothing_is_logged(auth_client, db, user):
    zero = make_book(db, user, title="Zero", total_pages=300)
    make_session(db, user, make_read(db, user, zero), date(2026, 12, 2), progress=0)
    fresh = make_book(db, user, title="Fresh", total_pages=300)
    make_read(db, user, fresh)
    _commit(db)
    assert _caption(_cards(auth_client.get("/library").text)["Zero"]) == ""
    for book in (zero, fresh):
        status = _status(auth_client, book)
        assert "no progress logged yet" in status
        for absent in ("0%", "p. ", 'class="progress', "a day", "finish around"):
            assert absent not in status
    assert "p. 0–0" not in auth_client.get(f"/books/{zero.id}").text


@pytest.mark.parametrize(("totals", "progress"), [({"total_pages": 1084}, 4), ({}, 57)])
def test_position_without_a_percentage(auth_client, db, user, totals, progress):
    book = make_book(db, user, title="Long", **totals)
    read = make_read(db, user, book, started_on=date(2026, 12, 1))
    make_session(db, user, read, date(2026, 12, 2), progress=progress)
    _commit(db)
    assert _caption(_cards(auth_client.get("/library").text)["Long"]) == ""
    status = _status(auth_client, book)
    assert f"<p>p. {progress}</p>" in status
    for absent in ("no progress", "%", 'class="progress'):
        assert absent not in status
    read.status = "paused"
    _commit(db)
    status = _status(auth_client, book)
    assert f"p. {progress} <span" in status and "· Paused" in status


def test_slow_start_keeps_pace_and_finish_date(auth_client, db, user, monkeypatch):
    monkeypatch.setattr(preferences, "_now", lambda: datetime(2026, 12, 8, 18, tzinfo=UTC))
    book = make_book(db, user, total_pages=1084)
    read = make_read(db, user, book, started_on=date(2026, 12, 1))
    make_session(db, user, read, date(2026, 12, 2), progress=2)
    make_session(db, user, read, date(2026, 12, 7), progress=4)
    _commit(db)
    status = _status(auth_client, book)
    assert "<p>p. 4</p>" in status and "0.4 pages a day · finish around" in status


@pytest.mark.parametrize(("unit", "totals", "progress", "line"), [
    ("pages", {"total_pages": 400}, 100, "25% read · p. 100"),
    ("percent", {}, 45, "45% read"),
    ("minutes", {"total_minutes": 520}, 130, "25% read · 2h 10m"),
    ("minutes", {}, 130, "2h 10m"),
])
def test_position_in_each_unit(auth_client, db, user, unit, totals, progress, line):
    book = make_book(db, user, **totals)
    make_session(db, user, make_read(db, user, book, unit=unit), date(2026, 12, 2), progress=progress)
    _commit(db)
    assert f"<p>{line}</p>" in _status(auth_client, book)


@pytest.mark.parametrize(("started", "line"), [
    (date(2026, 12, 1), ">3 days, from"), (date(2026, 12, 3), ">1 day, from"), (date(2026, 12, 9), None)])
def test_days_a_finished_book_took(auth_client, db, user, started, line):
    book = make_book(db, user)
    make_read(db, user, book, status="finished", started_on=started, finished_on=date(2026, 12, 3))
    _commit(db)
    status = _status(auth_client, book)
    if line:
        assert line in status
    else:
        assert ", from" not in status


def test_library_queries_do_not_grow_with_books(auth_client, db, user):
    def add(n):
        for i in range(n):
            book = make_book(db, user, title=f"Book {i}", total_pages=300)
            make_session(db, user, make_read(db, user, book), date(2026, 12, 2), progress=30)
        _commit(db)

    def queries():
        seen = []

        def listen(*args):
            seen.append(args[2])

        event.listen(Engine, "before_cursor_execute", listen)
        try:
            assert "10%" in auth_client.get("/library").text
        finally:
            event.remove(Engine, "before_cursor_execute", listen)
        return len(seen)

    add(1)
    one = queries()
    add(9)
    assert queries() == one


def test_book_page_one_filled_button(auth_client, db, user):
    """Record, Resume or Start is the filled one; the forms that open under it are outlined."""
    reading, done = make_book(db, user, title="Reading"), make_book(db, user, title="Done")
    make_read(db, user, reading)
    make_read(db, user, done, status="finished", finished_on=date(2025, 6, 3))
    _commit(db)
    html = auth_client.get(f"/books/{reading.id}").text
    assert html.count("btn-primary") == 1 and "Mark as finished" in html
    html = auth_client.get(f"/books/{done.id}").text
    assert html.count("btn-primary") == 1 and "Edit finish" in html and "Read again" in html


def test_book_page_finish_or_abandon_without_a_date(auth_client, db, user):
    done, dropped = make_book(db, user, title="Done"), make_book(db, user, title="Dropped")
    make_read(db, user, done, status="finished", rating=4.5)
    make_read(db, user, dropped, status="abandoned")
    _commit(db)
    words = {}
    for book in (done, dropped):
        html = auth_client.get(f"/books/{book.id}").text
        status = html.split('class="status"', 1)[1].split("<details", 1)[0].split("</section>", 1)[0]
        words[book.title] = " ".join(re.sub(r"<[^>]+>", " ", status.split(">", 1)[1]).split())
    assert words == {"Done": "Finished, 4.5 ★", "Dropped": "Abandoned."}


def test_save_date_is_full_width(auth_client, db, user):
    book = make_book(db, user)
    make_read(db, user, book, status="finished", finished_on=date(2025, 6, 3))
    _commit(db)
    assert 'class="btn btn-primary btn-block" type="submit">Save changes<' in auth_client.get(f"/books/{book.id}").text
