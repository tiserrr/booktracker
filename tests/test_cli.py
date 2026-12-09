import pytest
from sqlalchemy import select

from app import cli, models
from app.domain.accounts import register_user


@pytest.fixture
def env(settings, monkeypatch):
    monkeypatch.setenv("BT_DATABASE_URL", settings.database_url)
    monkeypatch.setenv("BT_SECRET_KEY", "test-secret")
    return settings


def _events(db):
    db.expire_all()
    return [e.action for e in db.scalars(select(models.ActivityEvent))]


def test_setup_link_printed_once_and_logged(env, db, capsys):
    assert cli.main(["create-setup-link", "--base-url", "https://b.example"]) == 0
    out = capsys.readouterr().out
    assert "https://b.example/join#" in out
    assert "24 hours" in out
    assert _events(db) == ["setup_link_created"]
    secret = out.split("#", 1)[1].split()[0]
    assert secret not in str([(e.target, e.detail) for e in db.scalars(select(models.ActivityEvent))])


def test_setup_refused_when_admin_exists(env, db, capsys):
    register_user(db, "boss", "Boss", "long-enough-pw", "UTC", is_admin=True)
    db.commit()
    assert cli.main(["create-setup-link"]) == 1
    assert "admin" in capsys.readouterr().err.lower()


def test_reset_link_for_unknown_user(env, capsys):
    assert cli.main(["create-reset-link", "ghost"]) == 1


def test_reset_link_printed(env, db, user, capsys):
    assert cli.main(["create-reset-link", "Vitalii"]) == 0
    assert "https://books.appsforlife.online/reset#" in capsys.readouterr().out
    assert _events(db) == ["reset_link_created"]
