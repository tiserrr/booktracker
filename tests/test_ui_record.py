import re
from datetime import UTC, date, datetime
from html.parser import HTMLParser

from app import models
from app.domain import timer as timer_domain
from tests.factories import make_book, make_read, make_session


def _two_reads(db, user):
    a = make_book(db, user, title="Dune", total_pages=412)
    b = make_book(db, user, title="Sapiens", kind="nonfiction", total_pages=498)
    ra, rb = make_read(db, user, a), make_read(db, user, b)
    db.commit()
    return ra, rb


def _checked_read(html: str) -> int:
    """The read_id of the preselected book radio."""
    m = re.search(r'name="read_id" value="(\d+)"[^>]*checked', html)
    assert m, "no preselected book"
    return int(m.group(1))


def test_record_lists_only_reading_books(auth_client, db, user):
    _two_reads(db, user)
    done = make_book(db, user, title="Finished Book")
    make_read(db, user, done, status="finished")
    db.commit()
    html = auth_client.get("/record").text
    assert "Dune" in html and "Sapiens" in html and "Finished Book" not in html


def test_record_preselects_last_used_book(auth_client, db, user):
    ra, rb = _two_reads(db, user)
    make_session(db, user, ra, date(2026, 12, 1), progress=10)
    make_session(db, user, rb, date(2026, 12, 5), progress=10)
    db.commit()
    assert _checked_read(auth_client.get("/record").text) == rb.id
    assert _checked_read(auth_client.get(f"/record?read={ra.id}").text) == ra.id


def test_record_with_no_reading_books(auth_client):
    html = auth_client.get("/record").text
    assert "Start reading a book" in html and 'href="/library?shelf=want"' in html


def test_write_mode_saves_typed_retelling(auth_client, db, user):
    ra, _ = _two_reads(db, user)
    html = auth_client.get("/record").text
    assert "<textarea" in html and "Save retelling" in html
    r = auth_client.post("/record", data={"read_id": ra.id, "progress_end": "120",
                                          "retelling_text": "Пол зустрічає фрименів."}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(f"/books/{ra.book_id}")
    s = db.query(models.ReadingSession).filter_by(read_id=ra.id).one()
    assert (s.progress_end, s.retelling_text, s.retelling_source, s.source) == (120, "Пол зустрічає фрименів.",
                                                                               "typed", "app")


def test_minutes_progress_from_hours_and_minutes(auth_client, db, user):
    b = make_book(db, user, title="Audio", fmt="audio", total_minutes=600)
    r = make_read(db, user, b, unit="minutes")
    db.commit()
    html = auth_client.get(f"/record?read={r.id}").text
    assert "Listened up to" in html
    auth_client.post("/record", data={"read_id": r.id, "progress_h": "2", "progress_m": "10"})
    assert db.query(models.ReadingSession).filter_by(read_id=r.id).one().progress_end == 130


def test_save_with_warning_shows_notice_on_book_page(auth_client, db, user):
    ra, _ = _two_reads(db, user)
    r = auth_client.post("/record", data={"read_id": ra.id, "progress_end": "500"})
    assert r.status_code == 200 and "Page 500 is past the book&#39;s 412 pages" in r.text


def test_empty_save_rerenders_with_error(auth_client, db, user):
    ra, _ = _two_reads(db, user)
    r = auth_client.post("/record", data={"read_id": ra.id, "progress_end": "", "retelling_text": "  "})
    assert r.status_code == 422 and "Add a page" in r.text
    assert db.query(models.ReadingSession).count() == 0


def _page_input(html: str) -> str:
    """The "Stopped at page" input tag."""
    return re.search(r'<input name="progress_end" inputmode="numeric"[^>]*>', html).group(0)


def test_record_has_no_talk_until_voice_works(app, auth_client, db, user):
    _two_reads(db, user)
    app.state.settings.voice_enabled = True
    html = auth_client.get("/record?mode=talk").text
    assert "<textarea" in html and "Talk" not in html and "lamp" not in html


def test_input_mode_still_remembered(app, auth_client, db, user):
    _two_reads(db, user)
    app.state.settings.voice_enabled = True
    auth_client.get("/record?mode=talk")
    db.expire_all()
    assert db.query(models.UserPreferences).filter_by(user_id=user.id).one().retelling_input_mode == "talk"
    auth_client.get("/record?mode=write")
    db.expire_all()
    assert db.query(models.UserPreferences).filter_by(user_id=user.id).one().retelling_input_mode == "write"


def test_record_shows_where_you_stopped(auth_client, db, user):
    ra, rb = _two_reads(db, user)
    make_session(db, user, ra, date(2026, 12, 1), progress=160)
    make_session(db, user, rb, date(2026, 11, 1), progress=1200)
    db.commit()
    html = auth_client.get(f"/record?read={ra.id}").text
    assert 'data-from="160"' in _page_input(html)
    assert "You stopped at page 160" in html and "You stopped at page 1\u202f200" in html
    # Every book carries its own position, so choosing another one can update the page field.
    assert re.search(rf'value="{rb.id}" data-unit="pages" data-from="1200"', html)
    assert "Change" in html


def test_record_position_zero_counts_as_none(auth_client, db, user):
    ra = make_read(db, user, make_book(db, user, title="Dune", total_pages=412))
    db.commit()
    make_session(db, user, ra, date(2026, 12, 1), progress=0)
    db.commit()
    html = auth_client.get("/record").text
    assert "data-from" not in html and "Just started" in html and "You stopped" not in html
    assert "Change" not in html  # nothing to change to


def test_record_position_in_percent_and_from_a_midway_start(auth_client, db, user):
    pc = make_read(db, user, make_book(db, user, title="Percent", total_pages=300), unit="percent")
    mid = make_read(db, user, make_book(db, user, title="Midway", total_pages=300))
    mid.start_value = 90
    make_session(db, user, pc, date(2026, 12, 1), progress=45)
    db.commit()
    html = auth_client.get("/record").text
    assert "You stopped at 45%" in html and "You stopped at page 90" in html
    assert 'data-from' not in _page_input(html)  # the chosen book is measured in percent
    assert 'data-from="90"' in _page_input(auth_client.get(f"/record?read={mid.id}").text)


def test_start_timer_sits_in_the_form_only_while_idle(auth_client, db, user):
    ra, _ = _two_reads(db, user)
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    html = auth_client.get("/record").text
    assert html.index('id="record-form"') < html.index('name="timer" value="start"')
    auth_client.post("/record/timer/start", data={"read_id": ra.id})
    html = auth_client.get("/record").text
    assert 'name="timer" value="start"' not in html
    assert html.index('name="timer" value="pause"') < html.index('id="record-form"')


def test_error_keeps_typed_values(auth_client, db, user):
    ra, _ = _two_reads(db, user)
    r = auth_client.post("/record", data={"read_id": ra.id, "progress_end": "12", "retelling_text": "Kept words",
                                          "when": "other", "on": "2999-01-01"})
    assert r.status_code == 422
    assert "Kept words" in r.text and 'value="12"' in _page_input(r.text) and 'value="2999-01-01"' in r.text


def test_log_progress_when_retellings_off(auth_client, db, user):
    ra, _ = _two_reads(db, user)
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False})
    html = auth_client.get("/record").text
    assert "<textarea" not in html and "Log progress" in html and "Save progress" in html
    assert "Talk" not in html
    auth_client.post("/record", data={"read_id": ra.id, "progress_end": "50", "retelling_text": "sneaky"})
    s = db.query(models.ReadingSession).one()
    assert s.progress_end == 50 and s.retelling_text is None


def test_timer_bar_hidden_when_tracking_off(auth_client, db, user):
    _two_reads(db, user)
    assert "timer-bar" not in auth_client.get("/record").text
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    html = auth_client.get("/record").text
    assert "timer-bar" in html and "Start timer" in html


def test_timer_routes_404_when_tracking_off(auth_client, db, user):
    ra, _ = _two_reads(db, user)
    assert auth_client.post("/record/timer/start", data={"read_id": ra.id}).status_code == 404


def test_stop_prefills_duration(auth_client, db, user, monkeypatch):
    ra, _ = _two_reads(db, user)
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    t0 = datetime(2026, 12, 8, 18, 0, tzinfo=UTC)
    monkeypatch.setattr(timer_domain, "_now", lambda: t0)
    auth_client.post("/record/timer/start", data={"read_id": ra.id})
    assert "Pause" in auth_client.get("/record").text
    monkeypatch.setattr(timer_domain, "_now", lambda: t0.replace(minute=42))
    r = auth_client.post("/record/timer/stop", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/record?read={ra.id}&duration=2520"
    html = auth_client.get(r.headers["location"]).text
    assert 'name="duration_minutes" value="42"' in html
    auth_client.post("/record", data={"read_id": ra.id, "progress_end": "30", "duration_minutes": "42"})
    assert db.query(models.ReadingSession).one().duration_seconds == 42 * 60


def test_forgotten_timer_modal_text(auth_client, db, user, monkeypatch):
    ra, _ = _two_reads(db, user)
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    start = datetime(2026, 12, 8, 20, 40, tzinfo=UTC)  # 21:40 in Warsaw
    monkeypatch.setattr(timer_domain, "_now", lambda: start)
    auth_client.post("/record/timer/start", data={"read_id": ra.id})
    monkeypatch.setattr(timer_domain, "_now", lambda: datetime(2026, 12, 9, 0, 0, tzinfo=UTC))  # 01:00 Warsaw
    html = auth_client.get("/library").text
    assert "Timer running since 21:40." in html
    assert "Save as 3h 20m" in html and "Edit time" in html and "Discard" in html


def test_forgotten_timer_save_as_creates_session(auth_client, db, user, monkeypatch):
    ra, _ = _two_reads(db, user)
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    start = datetime(2026, 12, 8, 20, 40, tzinfo=UTC)
    monkeypatch.setattr(timer_domain, "_now", lambda: start)
    auth_client.post("/record/timer/start", data={"read_id": ra.id})
    monkeypatch.setattr(timer_domain, "_now", lambda: datetime(2026, 12, 9, 0, 0, tzinfo=UTC))
    r = auth_client.post("/record/timer/save", follow_redirects=False)
    assert r.status_code == 303
    s = db.query(models.ReadingSession).one()
    assert s.duration_seconds == 200 * 60 and s.progress_end is None
    assert db.query(models.Timer).count() == 0


def test_forgotten_timer_discard(auth_client, db, user, monkeypatch):
    ra, _ = _two_reads(db, user)
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    monkeypatch.setattr(timer_domain, "_now", lambda: datetime(2026, 12, 8, 18, 0, tzinfo=UTC))
    auth_client.post("/record/timer/start", data={"read_id": ra.id})
    auth_client.post("/record/timer/discard")
    assert db.query(models.Timer).count() == 0 and db.query(models.ReadingSession).count() == 0


def test_submit_button_disables_on_submit(auth_client, db, user):
    _two_reads(db, user)
    assert "data-once" in auth_client.get("/record").text


# ---- nothing typed is lost ------------------------------------------------------------

class _Buttons(HTMLParser):
    """Submit buttons of the record form in page order. A browser presses the first one on Enter / Go."""

    def __init__(self, html: str):
        super().__init__()
        self.inside, self.found = False, []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.inside = a.get("id") == "record-form"
        owner = a.get("form", "record-form" if self.inside else None)
        if tag == "button" and a.get("type", "submit") == "submit" and owner == "record-form":
            self.found.append(a)

    def handle_endtag(self, tag):
        if tag == "form":
            self.inside = False


TYPED = {"progress_end": "120", "duration_minutes": "15", "retelling_text": "Kept words",
         "when": "other", "on": "2026-12-03"}


def _assert_typed_kept(html: str, read_id: int, minutes: str = "15"):
    assert _checked_read(html) == read_id
    assert ">Kept words</textarea>" in html
    assert 'value="120"' in _page_input(html)
    assert f'name="duration_minutes" value="{minutes}"' in html
    assert re.search(r'name="when" value="other" checked', html) and 'name="on" value="2026-12-03"' in html


def _track(client):
    client.patch("/api/v1/preferences", json={"track_reading_time": True})


def _at(monkeypatch, *when):
    monkeypatch.setattr(timer_domain, "_now", lambda: datetime(*when, tzinfo=UTC))


def test_enter_saves_whatever_the_timer_is_doing(auth_client, db, user, monkeypatch):
    ra, _ = _two_reads(db, user)
    _track(auth_client)
    _at(monkeypatch, 2026, 12, 8, 18, 0)
    pages = [auth_client.get("/record").text]
    for action in ("start", "pause"):
        pages.append(auth_client.post("/record", data={"read_id": ra.id, "timer": action}).text)
    auth_client.post("/record", data={"read_id": ra.id, "timer": "resume"})
    _at(monkeypatch, 2026, 12, 8, 23, 0)
    pages.append(auth_client.get("/record").text)
    assert "Did you forget to stop it?" in pages[-1]
    for html in pages:
        buttons = _Buttons(html).found
        assert "name" not in buttons[0] and "formaction" not in buttons[0]
        assert any(b.get("name") == "timer" for b in buttons)
        # A timer button must work even while a field holds something the browser would refuse to save.
        assert all("formnovalidate" in b for b in buttons if b.get("name") == "timer")


def test_timer_buttons_keep_everything_typed(auth_client, db, user, monkeypatch):
    ra, rb = _two_reads(db, user)
    make_session(db, user, rb, date(2026, 12, 5), progress=10)  # rb would be chosen by default
    db.commit()
    _track(auth_client)
    _at(monkeypatch, 2026, 12, 8, 18, 0)
    for action, shown in (("start", "Pause"), ("pause", "Resume"), ("resume", "Pause"), ("stop", "Start timer"),
                          ("start", "Pause"), ("discard", "Start timer")):
        r = auth_client.post("/record", data={"read_id": ra.id, "timer": action, **TYPED})
        assert r.status_code == 200 and shown in r.text, action
        _assert_typed_kept(r.text, ra.id)
    assert db.query(models.ReadingSession).filter_by(read_id=ra.id).count() == 0


def test_stop_fills_empty_minutes_and_keeps_the_rest(auth_client, db, user, monkeypatch):
    ra, rb = _two_reads(db, user)
    _track(auth_client)
    typed = TYPED | {"duration_minutes": ""}
    for chosen, warned in ((ra, False), (rb, True)):
        _at(monkeypatch, 2026, 12, 8, 18, 0)
        auth_client.post("/record", data={"read_id": ra.id, "timer": "start"})
        _at(monkeypatch, 2026, 12, 8, 18, 42)
        html = auth_client.post("/record", data={"read_id": chosen.id, "timer": "stop", **typed}).text
        _assert_typed_kept(html, chosen.id, minutes="42")
        assert ("timed for Dune" in html) is warned


def test_stop_says_the_time_when_minutes_were_typed(auth_client, db, user, monkeypatch):
    ra, _ = _two_reads(db, user)
    _track(auth_client)
    _at(monkeypatch, 2026, 12, 8, 18, 0)
    auth_client.post("/record", data={"read_id": ra.id, "timer": "start"})
    _at(monkeypatch, 2026, 12, 8, 18, 42)
    html = auth_client.post("/record", data={"read_id": ra.id, "timer": "stop", **TYPED}).text
    _assert_typed_kept(html, ra.id)
    assert "42 min" in html and "minutes you typed are kept" in html


def test_stop_after_a_few_seconds_says_the_same_minutes_twice(auth_client, db, user, monkeypatch):
    ra, rb = _two_reads(db, user)
    _track(auth_client)
    _at(monkeypatch, 2026, 12, 8, 18, 0, 0)
    auth_client.post("/record", data={"read_id": ra.id, "timer": "start"})
    _at(monkeypatch, 2026, 12, 8, 18, 0, 12)
    html = auth_client.post("/record", data={"read_id": rb.id, "timer": "stop"}).text
    assert 'name="duration_minutes" value="0"' in html and "0 min timed for Dune" in html


def test_running_timers_book_is_chosen_by_default(auth_client, db, user):
    ra, rb = _two_reads(db, user)
    make_session(db, user, rb, date(2026, 12, 5), progress=10)
    db.commit()
    _track(auth_client)
    auth_client.post("/record", data={"read_id": ra.id, "timer": "start"})
    assert _checked_read(auth_client.get("/record").text) == ra.id
    assert _checked_read(auth_client.get(f"/record?read={rb.id}").text) == rb.id


def test_forgotten_timer_saved_from_record_keeps_typed(auth_client, db, user, monkeypatch):
    ra, _ = _two_reads(db, user)
    _track(auth_client)
    for typed in (TYPED, {"when": "today"}):
        _at(monkeypatch, 2026, 12, 8, 18, 0)
        auth_client.post("/record", data={"read_id": ra.id, "timer": "start"})
        _at(monkeypatch, 2026, 12, 8, 22, 0)
        r = auth_client.post("/record", data={"read_id": ra.id, "timer": "save", **typed}, follow_redirects=False)
        if typed is TYPED:
            assert r.status_code == 200 and "Saved 4h 00m for Dune" in r.text
            _assert_typed_kept(r.text, ra.id)
        else:  # nothing to keep: on to the book, as from any other page
            assert r.status_code == 303 and r.headers["location"].startswith(f"/books/{ra.book_id}")
    assert [s.duration_seconds for s in db.query(models.ReadingSession)] == [4 * 3600] * 2


def test_timer_button_on_a_stale_page_keeps_typed(auth_client, db, user):
    ra, _ = _two_reads(db, user)
    # Tracking was turned off meanwhile.
    r = auth_client.post("/record", data={"read_id": ra.id, "timer": "start", **TYPED})
    assert r.status_code == 200 and ">Kept words</textarea>" in r.text
    assert db.query(models.Timer).count() == 0 and db.query(models.ReadingSession).count() == 0
    # The book is gone, or none was sent.
    _track(auth_client)
    for read_id in ("99999", "", "x"):
        r = auth_client.post("/record", data={"read_id": read_id, "timer": "start", **TYPED})
        assert "Choose a book" in r.text and ">Kept words</textarea>" in r.text
    # Nothing is running any more.
    for action in ("pause", "resume", "stop", "save"):
        r = auth_client.post("/record", data={"read_id": ra.id, "timer": action, **TYPED})
        assert r.status_code == 200
        _assert_typed_kept(r.text, ra.id)
    assert db.query(models.ReadingSession).count() == 0


def test_edit_session_uses_your_retelling_language(auth_client, db, user):
    ra, _ = _two_reads(db, user)
    s = make_session(db, user, ra, date(2026, 12, 1), progress=10)
    db.commit()
    for lang in ("en", "uk"):
        assert auth_client.patch("/api/v1/preferences", json={"retelling_language": lang}).status_code == 200
        assert f'name="retelling_text" lang="{lang}"' in auth_client.get(f"/sessions/{s.id}/edit").text
