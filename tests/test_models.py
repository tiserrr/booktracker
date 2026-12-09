from datetime import date

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app import models
from app.db import make_engine

TABLES = {
    "users", "user_preferences", "series", "books", "reads",
    "reading_sessions", "notes", "timers", "alembic_version", "auth_links", "activity_events",
}


def _upgrade(url):
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")


def test_migration_creates_all_tables(tmp_path):
    url = f"sqlite:///{tmp_path}/m.db"
    _upgrade(url)
    names = set(sa.inspect(sa.create_engine(url)).get_table_names())
    assert names == TABLES


def test_book_cascade_deletes_reads_and_sessions(tmp_path):
    url = f"sqlite:///{tmp_path}/c.db"
    _upgrade(url)
    engine = make_engine(url)
    with Session(engine) as db:
        u = models.User(username="a", display_name="A", password_hash="x")
        db.add(u)
        db.flush()
        b = models.Book(user_id=u.id, title="T", authors="X", kind="fiction")
        db.add(b)
        db.flush()
        r = models.Read(user_id=u.id, book_id=b.id, status="reading", progress_unit="pages")
        db.add(r)
        db.flush()
        db.add(models.ReadingSession(user_id=u.id, read_id=r.id, date=date(2026, 1, 1), progress_end=10))
        db.add(models.Note(user_id=u.id, book_id=b.id, date=date(2026, 1, 1), text="n"))
        db.commit()
        db.execute(sa.delete(models.Book).where(models.Book.id == b.id))
        db.commit()
        for m in (models.Read, models.ReadingSession, models.Note):
            assert db.scalar(sa.select(sa.func.count()).select_from(m)) == 0
