from datetime import UTC, date, datetime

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
    import re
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
    assert "<textarea" in html and "Save retelling" in html and "Voice arrives soon" in html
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


def test_input_mode_remembered(app, auth_client, db, user):
    _two_reads(db, user)
    # Without voice, talk can't be chosen: the page stays in write mode.
    html = auth_client.get("/record?mode=talk").text
    assert "<textarea" in html
    app.state.settings.voice_enabled = True
    auth_client.get("/record?mode=talk")
    html = auth_client.get("/record").text
    assert 'data-mode="talk"' in html and "Hold the lamp" in html
    auth_client.get("/record?mode=write")
    db.expire_all()
    assert db.query(models.UserPreferences).filter_by(user_id=user.id).one().retelling_input_mode == "write"
    assert 'data-mode="write"' in auth_client.get("/record").text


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
