"""Local development only: create a fresh DB with a demo user.

Usage: BT_DATABASE_URL=sqlite:///.dev/books.db BT_SECRET_KEY=dev .venv/bin/python scripts/dev_seed.py
Demo login: demo / demo-pass-123 (local dev database only).
"""
import os
from datetime import timedelta

from alembic import command
from alembic.config import Config

from app import models
from app.auth import create_user
from app.db import make_engine, make_sessionmaker
from app.domain.library import BookIn, change_read_status, create_book, start_read
from app.domain.preferences import get_prefs, user_today
from app.domain.sessions import SessionIn, create_session

url = os.environ["BT_DATABASE_URL"]
cfg = Config("alembic.ini")
cfg.set_main_option("sqlalchemy.url", url)
cfg.attributes["skip_logging"] = True
command.upgrade(cfg, "head")
db = make_sessionmaker(make_engine(url))()


def demo_library(user):
    """A few books in every state so each screen has something to show."""
    today = user_today(get_prefs(db, user))
    d = lambda n: today - timedelta(days=n)
    dune = create_book(db, user, BookIn(title="Dune", authors="Frank Herbert", kind="fiction", total_pages=412,
                                        series_name="Dune", series_number=1))
    r = start_read(db, user, dune.id, d(9))
    texts = ["Пол Атрід із родиною прибуває на Арракіс. Бене Ґессерит перевіряє його гом джаббаром.",
             "Зрада доктора Юе. Барон Харконнен захоплює Арракін, Пол і Джессіка тікають у пустелю.",
             "Пол і Джессіка зустрічають фрименів. Поєдинок із Джамісом — Пол уперше вбиває людину."]
    for i, (n, page, text) in enumerate([(8, 96, texts[0]), (5, 189, texts[1]), (1, 212, texts[2])]):
        create_session(db, user, SessionIn(read_id=r.id, date=d(n), progress_end=page, retelling_text=text,
                                           duration_seconds=2700 + i * 600))
    create_book(db, user, BookIn(title="Dune Messiah", authors="Frank Herbert", kind="fiction", total_pages=256,
                                 series_name="Dune", series_number=2))
    sap = create_book(db, user, BookIn(title="Sapiens", authors="Yuval Noah Harari", kind="nonfiction",
                                       total_pages=498))
    r2 = start_read(db, user, sap.id, d(20))
    create_session(db, user, SessionIn(read_id=r2.id, date=d(12), progress_end=120))
    create_session(db, user, SessionIn(read_id=r2.id, date=d(2), progress_end=233))
    fnd = create_book(db, user, BookIn(title="Foundation", authors="Isaac Asimov", kind="fiction", total_pages=255,
                                       series_name="Foundation", series_number=1))
    r3 = start_read(db, user, fnd.id, d(60))
    change_read_status(db, user, r3.id, "finish", d(50), 4.5)
    create_book(db, user, BookIn(title="Solaris", authors="Stanisław Lem", kind="fiction", total_pages=204))
    create_book(db, user, BookIn(title="Thinking, Fast and Slow", authors="Daniel Kahneman", kind="nonfiction",
                                 total_pages=499))


if not db.query(models.User).filter_by(username="demo").first():
    demo = create_user(db, "demo", "Vitalii", "demo-pass-123", retellings_enabled=True)
    db.commit()
    demo_library(demo)
print("seeded", url)
