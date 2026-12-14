import argparse
import getpass
import json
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


def _user(db, username: str):
    return db.scalar(select(models.User).where(models.User.username == username.strip().lower()))


def _import_bundle(args) -> int:
    from pathlib import Path

    from app.domain.importer import ImportBlocked, load_bundle
    from app.domain.openlibrary import default_client
    settings = Settings()
    with make_sessionmaker(make_engine(settings.database_url))() as db, default_client() as client:
        user = _user(db, args.username)
        if user is None:
            print(f"No user {args.username}.", file=sys.stderr)
            return 1
        try:
            source = json.load(sys.stdin.buffer) if args.path == "-" else Path(args.path)
            rep = load_bundle(db, user, source, settings.data_dir, client, replace=args.replace,
                              force=args.force, covers=not args.no_covers)
        except ImportBlocked as e:
            print(f"Nothing imported: {e.reason}.", file=sys.stderr)
            for key in e.clashes:
                print(f"- {key}", file=sys.stderr)
            return 1
        except Exception as e:  # noqa: BLE001 — a traceback would print titles and retelling text
            print(f"Import failed ({type(e).__name__}); nothing from this run was saved.", file=sys.stderr)
            return 1
    # Counts and bundle keys only: titles and text stay out of terminals and logs.
    print(f"Imported {rep.books} books, {rep.reads} reads, {rep.notes} notes, {rep.retellings} retellings, "
          f"{rep.covers} covers.")
    if rep.locked:
        print(f"Kept {len(rep.locked)} book(s) changed in the app since the last import.")
    for w in rep.warnings:
        print(f"- {w}")
    return 0


def _import_finalize(args) -> int:
    from app.domain.importer import finalize
    settings = Settings()
    with make_sessionmaker(make_engine(settings.database_url))() as db:
        user = _user(db, args.username)
        if user is None:
            print(f"No user {args.username}.", file=sys.stderr)
            return 1
        finalize(db, user)
    print("Import marked final. Loading again now needs --force.")
    return 0


def _fix_covers(args) -> int:
    from app.domain.coverfix import fix_covers
    from app.domain.openlibrary import default_client
    settings = Settings()
    if not settings.google_books_api_key:
        print("BT_GOOGLE_BOOKS_API_KEY is not set: searching Open Library only.", file=sys.stderr)
    with make_sessionmaker(make_engine(settings.database_url))() as db, default_client() as client:
        user = _user(db, args.username)
        if user is None:
            print(f"No user {args.username}.", file=sys.stderr)
            return 1
        rep = fix_covers(db, user, settings.data_dir, client, settings.google_books_api_key, args.dry_run)
    verb = "Would add" if args.dry_run else "Added"
    print(f"{verb} {rep.found} covers.")
    if rep.originals:
        print(f"{len(rep.originals)} of them from the original edition:")
        for line in rep.originals:
            print(f"- {line}")
    print(f"No clear match for {len(rep.skipped)} books:")
    for line in rep.skipped:
        print(f"- {line}")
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
    ib = sub.add_parser("import-bundle", help="Load a one-time import bundle into USERNAME's account")
    ib.add_argument("username")
    ib.add_argument("path", help="bundle folder, its bundle.json, or - to read it from stdin")
    ib.add_argument("--replace", action="store_true", help="replace earlier imported data (keeps books changed in the app)")
    ib.add_argument("--force", action="store_true", help="load even after import-finalize")
    ib.add_argument("--no-covers", action="store_true", help="don't fetch covers from Open Library")
    ib.set_defaults(func=_import_bundle)
    fi = sub.add_parser("import-finalize", help="Mark USERNAME's import as final")
    fi.add_argument("username")
    fi.set_defaults(func=_import_finalize)
    fc = sub.add_parser("fix-covers", help="Find covers for USERNAME's books that have none")
    fc.add_argument("username")
    fc.add_argument("--dry-run", action="store_true", help="report what would be found, save nothing")
    fc.set_defaults(func=_fix_covers)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
