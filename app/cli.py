import argparse
import getpass
import sys

from sqlalchemy import select

from app import models
from app.auth import create_user
from app.config import Settings
from app.db import make_engine, make_sessionmaker


def _create_user(args) -> int:
    pw = getpass.getpass("Password: ")
    if len(pw) < 8:
        print("Password must be at least 8 characters.", file=sys.stderr)
        return 1
    if getpass.getpass("Repeat password: ") != pw:
        print("Passwords don't match.", file=sys.stderr)
        return 1
    settings = Settings()
    with make_sessionmaker(make_engine(settings.database_url))() as db:
        if db.scalar(select(models.User).where(models.User.username == args.username.lower())):
            print(f"User {args.username} already exists.", file=sys.stderr)
            return 1
        create_user(db, args.username, args.display_name, pw, retellings_enabled=args.retellings)
    print(f"Created user {args.username}.")
    return 0


DEFAULT_BASE_URL = "https://books.appsforlife.online"


def _create_setup_link(args) -> int:
    from app.domain.activity import log_event
    from app.domain.links import create_link, link_url
    settings = Settings()
    with make_sessionmaker(make_engine(settings.database_url))() as db:
        if db.scalar(select(models.User.id).where(models.User.is_admin.is_(True))) is not None:
            print("An admin already exists. Use create-reset-link to get back into that account.", file=sys.stderr)
            return 1
        link, secret = create_link(db, "setup")
        log_event(db, "setup_link_created", target=f"link {link.id}", detail="cli")
        db.commit()
    print(link_url(args.base_url, "setup", secret))
    print("Works once, for 24 hours. Whoever signs up with it becomes the admin.")
    return 0


def _create_reset_link(args) -> int:
    from app.domain.activity import log_event
    from app.domain.links import create_link, link_url
    settings = Settings()
    with make_sessionmaker(make_engine(settings.database_url))() as db:
        user = db.scalar(select(models.User).where(models.User.username == args.username.strip().lower()))
        if user is None:
            print(f"No user {args.username}.", file=sys.stderr)
            return 1
        _link, secret = create_link(db, "reset", for_user=user)
        log_event(db, "reset_link_created", target=f"user {user.id}", detail="cli")
        db.commit()
    print(link_url(args.base_url, "reset", secret))
    print("Works once, for 24 hours. Older reset links for this user stop working.")
    return 0


def _seed_demo(args) -> int:
    settings = Settings()
    db_path = settings.database_url.removeprefix("sqlite:///")
    if db_path == "/data" or db_path.startswith("/data/"):
        print("Refusing to seed demo data into the production database (/data).", file=sys.stderr)
        return 1
    from app.demo import seed_demo
    from app.domain.preferences import get_prefs, user_today
    with make_sessionmaker(make_engine(settings.database_url))() as db:
        user = db.scalar(select(models.User).where(models.User.username == args.username.lower()))
        if user is None:
            print(f"No user {args.username}.", file=sys.stderr)
            return 1
        seed_demo(db, user, user_today(get_prefs(db, user)))
    print(f"Seeded demo reading for {args.username}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    cu = sub.add_parser("create-user", help="Create a user (prompts for the password)")
    cu.add_argument("username")
    cu.add_argument("--display-name", required=True)
    cu.add_argument("--retellings", action="store_true", help="Turn retellings on for this user")
    cu.set_defaults(func=_create_user)
    sl = sub.add_parser("create-setup-link", help="One-time link that creates the first (admin) account")
    sl.add_argument("--base-url", default=DEFAULT_BASE_URL)
    sl.set_defaults(func=_create_setup_link)
    rl = sub.add_parser("create-reset-link", help="One-time link to choose a new password for USERNAME")
    rl.add_argument("username")
    rl.add_argument("--base-url", default=DEFAULT_BASE_URL)
    rl.set_defaults(func=_create_reset_link)
    sd = sub.add_parser("seed-demo", help="Add a demo year of reading to a user (development only)")
    sd.add_argument("username")
    sd.set_defaults(func=_seed_demo)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
