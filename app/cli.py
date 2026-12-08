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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    cu = sub.add_parser("create-user", help="Create a user (prompts for the password)")
    cu.add_argument("username")
    cu.add_argument("--display-name", required=True)
    cu.add_argument("--retellings", action="store_true", help="Turn retellings on for this user")
    cu.set_defaults(func=_create_user)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
