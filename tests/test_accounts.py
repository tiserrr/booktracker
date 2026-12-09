import pytest

from app import models
from app.domain.accounts import (
    UsernameTaken,
    normalize_username,
    password_error,
    register_user,
    safe_timezone,
    username_error,
)


def test_normalize_and_duplicate(db):
    register_user(db, "Anna ", "Anna", "long-enough-pw", "Europe/Warsaw")
    db.commit()
    assert normalize_username(" Anna ") == "anna"
    with pytest.raises(UsernameTaken):
        register_user(db, "anna", "Other", "long-enough-pw", "Europe/Warsaw")


@pytest.mark.parametrize("bad", ["ab", "a" * 33, "an na", "ann@", "", "анна"])
def test_username_rules_reject(bad):
    assert username_error(normalize_username(bad)) == \
        "Usernames are 3–32 characters: letters, digits, dot, dash or underscore."


@pytest.mark.parametrize("good", ["anna.k_1-x", "abc", "a" * 32])
def test_username_rules_accept(good):
    assert username_error(good) is None


def test_password_rules():
    assert password_error("x" * 9, "anna") == "The password needs at least 10 characters."
    assert password_error("x" * 10, "anna") is None
    assert password_error("x" * 256, "anna") is None
    assert password_error("x" * 257, "anna") == "The password is too long."
    assert password_error("annaannaanna", "annaannaanna") == "The password can't be the same as the username."


def test_safe_timezone():
    assert safe_timezone("Europe/Kyiv") == "Europe/Kyiv"
    for bad in ("Mars/Base", None, "", "../etc/passwd"):
        assert safe_timezone(bad) == "Europe/Warsaw"


def test_register_defaults(db):
    u = register_user(db, "maria", "Maria", "long-enough-pw", "Europe/Kyiv")
    db.commit()
    prefs = db.get(models.UserPreferences, u.id)
    assert (prefs.retellings_enabled, prefs.track_reading_time, prefs.timezone) == (False, False, "Europe/Kyiv")
    assert u.is_admin is False
    assert register_user(db, "boss", "Boss", "long-enough-pw", "UTC", is_admin=True).is_admin is True
