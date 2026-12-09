import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.auth import create_user
from app.config import Settings
from app.main import create_app

PASSWORD = "pw-123456"
ORIGIN = {"Origin": "http://testserver"}


def migrate(url: str) -> None:
    cfg = Config("alembic.ini")
    cfg.attributes["skip_logging"] = True
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")


@pytest.fixture
def settings(tmp_path):
    s = Settings(
        database_url=f"sqlite:///{tmp_path}/t.db",
        secret_key="test-secret",
        data_dir=tmp_path / "data",
        secure_cookies=False,
    )
    migrate(s.database_url)
    return s


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def db(app):
    with app.state.sessionmaker() as s:
        yield s


@pytest.fixture
def client(app):
    with TestClient(app, headers=ORIGIN) as c:
        yield c


@pytest.fixture
def user(db):
    return create_user(db, "vitalii", "Vitalii", PASSWORD, retellings_enabled=True)


@pytest.fixture
def other_user(db):
    return create_user(db, "olena", "Olena", PASSWORD)


def login(c: TestClient, username: str = "vitalii", password: str = PASSWORD) -> TestClient:
    r = c.post("/login", data={"username": username, "password": password}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return c


@pytest.fixture
def auth_client(client, user):
    return login(client)


@pytest.fixture
def other_client(app, other_user):
    with TestClient(app, headers=ORIGIN) as c:
        yield login(c, "olena")


ADMIN_PASSWORD = "boss-password-1"


@pytest.fixture
def admin_user(db):
    from app.domain.accounts import register_user
    u = register_user(db, "boss", "Boss", ADMIN_PASSWORD, "Europe/Warsaw", is_admin=True)
    db.commit()
    return u


@pytest.fixture
def admin_client(app, admin_user):
    with TestClient(app, headers=ORIGIN) as c:
        yield login(c, "boss", ADMIN_PASSWORD)
