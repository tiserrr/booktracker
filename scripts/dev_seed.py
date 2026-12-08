"""Local development only: create a fresh DB with a demo user.

Usage: BT_DATABASE_URL=sqlite:///.dev/books.db BT_SECRET_KEY=dev .venv/bin/python scripts/dev_seed.py
Demo login: demo / demo-pass-123 (local dev database only).
"""
import os

from alembic import command
from alembic.config import Config

from app.auth import create_user
from app.db import make_engine, make_sessionmaker

url = os.environ["BT_DATABASE_URL"]
cfg = Config("alembic.ini")
cfg.set_main_option("sqlalchemy.url", url)
cfg.attributes["skip_logging"] = True
command.upgrade(cfg, "head")
db = make_sessionmaker(make_engine(url))()
if not db.query(__import__("app.models", fromlist=["User"]).User).filter_by(username="demo").first():
    create_user(db, "demo", "Vitalii", "demo-pass-123", retellings_enabled=True)
    db.commit()
print("seeded", url)
