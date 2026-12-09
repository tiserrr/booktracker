#!/usr/bin/env bash
# Start the one-off import review page (see scripts/importer/review.py). Args are passed through.
set -euo pipefail
cd "$(dirname "$0")/.."
exec ./.venv/bin/python -m scripts.importer.review "$@"
