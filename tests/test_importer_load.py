import json
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app import cli, models
from app.domain import stats
from app.domain.importer import ImportBlocked, load_bundle, locked_book_ids

JPEG = b"\xff\xd8\xff" + b"0" * 100


def bundle(tmp_path, books=None, notes=None, retellings=None):
    d = tmp_path / "bundle"
    d.mkdir(exist_ok=True)
    data = {
        "version": 1,
        "books": books if books is not None else [
            {"key": "bm:2", "title": "Dune", "authors": ["Frank Herbert"], "translators": [], "publisher": None,
             "language": None, "isbn": "9780441013593", "format": "paper", "total_pages": 300, "tags": ["Fiction"],
             "kind": "fiction", "series": {"name": "Dune", "number": 1.0},
             "reads": [{"key": "bm:2:1", "status": "finished", "started_on": "2024-01-01",
                        "finished_on": "2024-01-10", "rating": 5.0, "time_seconds": 3600, "comment": None}]},
            {"key": "bm:3", "title": "Тінь вітру", "authors": ["Карлос Руїс Сафон"], "translators": ["X Y"],
             "publisher": None, "language": "Ukrainian", "isbn": None, "format": "ebook", "total_pages": None,
             "tags": [], "kind": "fiction", "series": None,
             "reads": [{"key": "bm:3:1", "status": "reading", "started_on": "2025-03-01", "finished_on": None,
                        "rating": None, "time_seconds": None, "comment": None}]},
        ],
        "notes": notes if notes is not None else [
            {"key": "bmn:2", "book_key": "bm:2", "date": "2024-01-05", "page": None, "text": "a thought"}],
        "retellings": retellings if retellings is not None else [
            {"key": "gd:0", "book_key": "bm:2", "read_key": "bm:2:1", "date": "2024-01-10",
             "text": "Розповідь про пустелю і хробаків " * 10}],
    }
    (d / "bundle.json").write_text(json.dumps(data, ensure_ascii=False))
    return d


def no_net():
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))


def covers_ok():
    def handler(req):
        if req.url.host == "covers.openlibrary.org":
            return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
        return httpx.Response(200, json={"docs": [{"title": "T", "cover_i": 7}]})
    return httpx.Client(transport=httpx.MockTransport(handler))


def load(db, user, tmp_path, settings, **kw):
    kw.setdefault("client", no_net())
    kw.setdefault("replace", False)
    kw.setdefault("force", False)
    return load_bundle(db, user, bundle_dir=kw.pop("bundle_dir", None) or bundle(tmp_path),
                       data_dir=settings.data_dir, **kw)


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def app_book(db, user, title="Dune", authors="Frank Herbert"):
    b = models.Book(user_id=user.id, title=title, authors=authors, kind="fiction")
    db.add(b)
    db.commit()
    return b


def test_load_creates_everything(db, user, tmp_path, settings):
    rep = load(db, user, tmp_path, settings, covers=False)
    assert (rep.books, rep.reads, rep.notes, rep.retellings, rep.covers) == (2, 2, 1, 1, 0)
    dune = db.scalar(select(models.Book).where(models.Book.import_key == "bm:2"))
    assert dune.source == "bookmory" and dune.authors == "Frank Herbert" and dune.series.name == "Dune"
    assert dune.series_number == 1.0 and dune.user_id == user.id
    r = dune.reads[0]
    assert (r.progress_unit, r.source, r.import_key, r.imported_time_seconds) == ("pages", "bookmory", "bm:2:1", 3600)
    s = r.sessions[0]
    assert (s.source, s.retelling_source, s.import_key, s.date, s.progress_end) == (
        "gdoc", "imported", "gd:0", date(2024, 1, 10), None)
    assert dune.notes[0].source == "bookmory" and dune.notes[0].import_key == "bmn:2"
    shadow = db.scalar(select(models.Book).where(models.Book.import_key == "bm:3"))
    assert shadow.translators == "X Y" and shadow.reads[0].status == "reading"
    assert [e.action for e in db.scalars(select(models.ActivityEvent))] == ["import_loaded"]


def test_clash_blocks_before_write(db, user, tmp_path, settings):
    app_book(db, user, "  dune ", "Frank Herbert, Someone")
    with pytest.raises(ImportBlocked) as e:
        load(db, user, tmp_path, settings)
    assert e.value.clashes == ["bm:2"]
    assert count(db, models.Book) == 1 and count(db, models.Read) == 0


def test_second_load_needs_replace(db, user, tmp_path, settings):
    load(db, user, tmp_path, settings, covers=False)
    with pytest.raises(ImportBlocked):
        load(db, user, tmp_path, settings, covers=False)
    rep = load(db, user, tmp_path, settings, covers=False, replace=True)
    assert rep.books == 2 and count(db, models.Book) == 2 and count(db, models.ReadingSession) == 1


def test_replace_keeps_locked_and_app_data(db, user, tmp_path, settings):
    # Review Focus 4
    load(db, user, tmp_path, settings, covers=False)
    mine = app_book(db, user, "My own book", "Me")
    dune = db.scalar(select(models.Book).where(models.Book.import_key == "bm:2"))
    db.add(models.ReadingSession(user_id=user.id, read_id=dune.reads[0].id, date=date(2026, 12, 1),
                                 progress_end=120, source="app"))
    db.commit()
    assert locked_book_ids(db, user) == {dune.id}
    rep = load(db, user, tmp_path, settings, covers=False, replace=True)
    assert rep.locked == [dune.id] and any("bm:2" in w for w in rep.warnings)
    assert rep.books == 1 and rep.retellings == 0 and rep.notes == 0
    db.expire_all()
    keys = sorted(k for k in db.scalars(select(models.Book.import_key)) if k)
    assert keys == ["bm:2", "bm:3"]
    assert db.get(models.Book, dune.id) is not None and db.get(models.Book, mine.id) is not None
    assert len(db.get(models.Book, dune.id).reads[0].sessions) == 2  # imported retelling + his session
    assert count(db, models.Note) == 1


def test_edited_imported_retelling_locks_book(db, user, tmp_path, settings):
    load(db, user, tmp_path, settings, covers=False)
    s = db.scalar(select(models.ReadingSession))
    s.updated_at = s.created_at + timedelta(minutes=5)
    db.commit()
    assert locked_book_ids(db, user) == {s.read.book_id}


def test_final_needs_force(db, user, tmp_path, settings, monkeypatch):
    monkeypatch.setenv("BT_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("BT_SECRET_KEY", "test-secret")
    load(db, user, tmp_path, settings, covers=False)
    assert cli.main(["import-finalize", "vitalii"]) == 0
    db.expire_all()
    with pytest.raises(ImportBlocked) as e:
        load(db, user, tmp_path, settings, covers=False, replace=True)
    assert "final" in e.value.reason
    assert load(db, user, tmp_path, settings, covers=False, replace=True, force=True).books == 2


def test_other_users_import_is_separate(db, user, other_user, tmp_path, settings):
    load(db, other_user, tmp_path, settings, covers=False)
    assert load(db, user, tmp_path, settings, covers=False).books == 2  # no "already imported" for vitalii


def test_cover_failure_is_warning(db, user, tmp_path, settings):
    rep = load(db, user, tmp_path, settings, covers=True, client=no_net())
    assert rep.covers == 0 and len(rep.warnings) == 2 and rep.books == 2


def test_covers_saved_without_locking(db, user, tmp_path, settings):
    rep = load(db, user, tmp_path, settings, covers=True, client=covers_ok())
    assert rep.covers == 2
    books = list(db.scalars(select(models.Book)))
    assert all(b.cover_path and (settings.data_dir / b.cover_path).exists() for b in books)
    assert locked_book_ids(db, user) == set()


def test_stats_after_import(db, user, tmp_path, settings):
    # Review Focus 5
    load(db, user, tmp_path, settings, covers=False)
    d = stats.load_stats_data(db, user)
    assert stats.streak(d, date(2024, 1, 11)) == 0
    assert stats.reading_days(d, date(2024, 1, 1), date(2024, 1, 31)) == set()
    months = stats.pages_per_month(d, 2024)
    assert round(months[0].estimated) == 300 and months[0].actual == 0
    assert stats.retelling_stats(d, 2024).words_per_month[0] == 50


def test_cli_prints_counts_only(db, user, tmp_path, settings, monkeypatch, capsys):
    monkeypatch.setenv("BT_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("BT_SECRET_KEY", "test-secret")
    monkeypatch.setenv("BT_DATA_DIR", str(settings.data_dir))
    assert cli.main(["import-bundle", "vitalii", str(bundle(tmp_path)), "--no-covers"]) == 0
    out = capsys.readouterr().out
    assert "2 books" in out
    for private in ("Dune", "Тінь", "Herbert", "thought", "пустелю"):
        assert private not in out
    app_book(db, user, "Тінь вітру", "Карлос Руїс Сафон")
    assert cli.main(["import-bundle", "vitalii", str(bundle(tmp_path)), "--replace", "--no-covers"]) == 1
    out = capsys.readouterr()
    assert "bm:3" in out.out + out.err and "Тінь" not in out.out + out.err
    assert cli.main(["import-bundle", "ghost", str(bundle(tmp_path))]) == 1


def test_bad_version_refused(db, user, tmp_path, settings):
    d = bundle(tmp_path)
    data = json.loads((d / "bundle.json").read_text())
    data["version"] = 2
    (d / "bundle.json").write_text(json.dumps(data))
    with pytest.raises(ImportBlocked):
        load(db, user, tmp_path, settings, bundle_dir=d)


def test_cli_reads_bundle_from_stdin(db, user, tmp_path, settings, monkeypatch, capsys):
    import io
    monkeypatch.setenv("BT_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("BT_SECRET_KEY", "test-secret")
    raw = (bundle(tmp_path) / "bundle.json").read_bytes()
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(raw), encoding="ascii"))  # locale-proof
    assert cli.main(["import-bundle", "vitalii", "-", "--no-covers"]) == 0
    assert "2 books" in capsys.readouterr().out


def _bm3(db):
    return db.scalar(select(models.Book).where(models.Book.import_key == "bm:3"))


def test_status_change_in_app_locks_book(db, user, tmp_path, settings):
    # Final review, Critical 1: finishing an imported book in the app must survive --replace
    from datetime import timedelta as td

    from app.domain.library import change_read_status
    load(db, user, tmp_path, settings, covers=False)
    read = _bm3(db).reads[0]
    read.created_at = read.created_at - td(minutes=5)  # the import happened a while ago
    db.commit()
    change_read_status(db, user, read.id, "finish", date(2026, 12, 9), rating=4.0)
    assert _bm3(db).id in locked_book_ids(db, user)
    load(db, user, tmp_path, settings, covers=False, replace=True)
    db.expire_all()
    r = _bm3(db).reads[0]
    assert (r.status, r.finished_on, r.rating) == ("finished", date(2026, 12, 9), 4.0)


def test_running_timer_locks_book(db, user, tmp_path, settings):
    from datetime import UTC, datetime

    from app.domain.timer import start_timer
    load(db, user, tmp_path, settings, covers=False)
    start_timer(db, user, _bm3(db).reads[0].id, datetime.now(UTC))
    db.commit()
    assert locked_book_ids(db, user) == {_bm3(db).id}


def test_items_for_locked_book_are_named(db, user, tmp_path, settings):
    # Final review, Important 1: a retelling or note that can't be loaded is never dropped silently
    load(db, user, tmp_path, settings, covers=False)
    dune = db.scalar(select(models.Book).where(models.Book.import_key == "bm:2"))
    db.add(models.ReadingSession(user_id=user.id, read_id=dune.reads[0].id, date=date(2026, 12, 1), source="app"))
    db.commit()
    rep = load(db, user, tmp_path, settings, covers=False, replace=True)
    assert any(w.startswith("gd:0:") for w in rep.warnings)
    assert any(w.startswith("bmn:2:") for w in rep.warnings)


def test_locked_book_missing_from_bundle_is_named(db, user, tmp_path, settings):
    # Final review, Important 2
    load(db, user, tmp_path, settings, covers=False)
    dune = db.scalar(select(models.Book).where(models.Book.import_key == "bm:2"))
    db.add(models.ReadingSession(user_id=user.id, read_id=dune.reads[0].id, date=date(2026, 12, 1), source="app"))
    db.commit()
    data = json.loads((bundle(tmp_path) / "bundle.json").read_text())
    data["books"] = [b for b in data["books"] if b["key"] != "bm:2"]
    data["notes"], data["retellings"] = [], []
    rep = load(db, user, tmp_path, settings, covers=False, replace=True, bundle_dir=data)
    assert any(w.startswith("bm:2:") for w in rep.warnings)


def test_cli_unexpected_error_prints_no_private_text(db, user, tmp_path, settings, monkeypatch, capsys):
    monkeypatch.setenv("BT_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("BT_SECRET_KEY", "test-secret")

    def boom(*a, **k):
        raise ValueError("INSERT … parameters: ('Тінь вітру', 'Розповідь про пустелю')")
    monkeypatch.setattr("app.domain.importer.load_bundle", boom)
    assert cli.main(["import-bundle", "vitalii", str(bundle(tmp_path)), "--no-covers"]) == 1
    out = capsys.readouterr()
    assert "ValueError" in out.err and "Тінь" not in out.out + out.err and "пустелю" not in out.out + out.err
