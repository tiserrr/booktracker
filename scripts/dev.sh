#!/bin/sh
# Local dev server with a seeded demo DB in .dev/ (git-ignored).
set -e
cd "$(dirname "$0")/.."
mkdir -p .dev/data
export BT_DATABASE_URL=sqlite:///.dev/books.db BT_SECRET_KEY=dev-only BT_DATA_DIR=.dev/data BT_SECURE_COOKIES=false
.venv/bin/python scripts/dev_seed.py
exec .venv/bin/uvicorn app.main:create_app --factory --host "${HOST:-127.0.0.1}" --port "${PORT:-8765}" --reload
