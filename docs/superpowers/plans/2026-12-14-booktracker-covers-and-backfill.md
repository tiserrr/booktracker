# Google Books covers, already-started books, quick start: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Search Google Books alongside Open Library, fix covers for existing books with a CLI command, and
let a book be started (from Add book or from Want to read) with a backdated start and backfilled progress.

**Architecture:** A new `googlebooks` domain module returns the same `BookCandidate` as `openlibrary`. A
`booksearch` module queries both in parallel and merges them. Backfill is a domain function in
`library` that creates the read and its daily sessions in one commit. The UI reuses a single start form.

**Tech Stack:** FastAPI, SQLAlchemy, Jinja2/htmx, httpx (MockTransport in tests), pytest.

**Spec:** `docs/superpowers/specs/2026-12-14-booktracker-covers-and-backfill-design.md`

## Global Constraints
- Google Books API has a 0/day quota without a key: with `BT_GOOGLE_BOOKS_API_KEY` unset, Google is skipped
  (no request is made).
- Google cover URL: `https://books.google.com/books/content?id=<id>&printsec=frontcover&img=1&zoom=1&fife=w600`
  (600×900). The "no cover" placeholder is a ~1.3 KB PNG, so Google downloads under 4096 bytes are rejected.
- Covers are still stored on the server. `COVER_HOSTS` and CSP `img-src` gain `https://books.google.com`.
- Backfill sessions: `source="backfill"`, `progress_end = round(current * i / n)` for i = 1..n, one per day from
  `started_on` to yesterday (n = days). If `started_on == today`, there is one session today with `current`.
  Reject `started_on > today` and `current <= 0`.
- The cover script never changes `book.updated_at` (as `importer._fetch_cover` does), so it never locks imports.

## Review Focus
1. Google returns no `imageLinks` or no ISBN → the candidate is still listed, with no cover. Covered in Task 1 tests.
2. Google 429/timeout → the lookup still shows Open Library results. Covered in Task 1 (`test_merge_google_down`).
3. Add book with "already started" ticked but a bad date or page → 422 with an error, and **no book created**. Covered in Task 3.
4. Starting a book that is already reading → 409, as now. Covered in Task 3.
5. Fractional percent/minutes: rounding still ends exactly on `current`. Covered in Task 3.

---

### Task 1: Google Books search and merged lookup

**Files:** Create `app/domain/googlebooks.py`, `app/domain/booksearch.py`; Modify `app/config.py`,
`app/domain/openlibrary.py` (`download_cover(..., min_bytes: int = 0)`), `app/api/books.py` (COVER_HOSTS,
`/lookup`, `attach_cover` passes `min_bytes=4096` for Google), `app/ui/books.py` (lookup), `app/security.py`,
`app/ui/templates/book_form.html` (label "Find it on Open Library or Google Books"),
`partials/lookup_results.html` (thumbnail: Google URLs use `fife=w200`). Test: `tests/test_googlebooks.py`.

**Interfaces — Produces:**
- `Settings.google_books_api_key: str | None = None`
- `googlebooks.search_googlebooks(q: str, client: httpx.Client, api_key: str | None) -> list[BookCandidate]`
  (`q` is an ISBN → `isbn:<digits>`; ISBN preference ISBN_13 over ISBN_10; `cover_url` built from the volume id
  when `imageLinks` is present; on any HTTP/JSON error → `[]`)
- `booksearch.search_all(q: str, client: httpx.Client, api_key: str | None) -> list[BookCandidate]`: OL and
  Google run in parallel (ThreadPoolExecutor). OL comes first, then Google candidates whose ISBN is not
  already in the list. When an OL candidate has no cover and the Google one with the same ISBN does, the
  Google cover is used.

- [ ] Tests: `test_maps_volume_fields`, `test_isbn_query`, `test_no_key_makes_no_request`, `test_error_returns_empty`,
  `test_merge_dedupes_by_isbn_and_fills_missing_cover`, `test_merge_google_down`,
  `test_download_rejects_tiny_placeholder`, `test_ui_lookup_shows_google_results`
- [ ] Run, see them fail; implement; run the full suite; commit.

### Task 2: `fix-covers` CLI command

**Files:** Create `app/domain/coverfix.py`; Modify `app/cli.py`. Test: `tests/test_coverfix.py`.

**Interfaces — Produces:** `coverfix.fix_covers(db, user, data_dir: Path, client, api_key, dry_run: bool) -> CoverReport`
(`CoverReport(found: int, skipped: list[str])`, skipped = "Title — Author").
`coverfix.is_match(book: models.Book, c: BookCandidate) -> bool`: ISBN equal (digits only), OR normalised titles
equal (casefold, letters/digits only, part after ":" ignored on both sides) AND the first author's surname
(last word, casefold) appears in `c.authors.casefold()` (or the book has no author).
Query order: ISBN (if any) then `"{title} {first author}"`. Take the first matching candidate that has a cover
and downloads OK.
CLI: `python -m app.cli fix-covers USERNAME [--dry-run]`. Prints counts and the skipped list.

- [ ] Tests: `test_is_match_cases` (isbn, title+surname, subtitle ignored, wrong author rejected),
  `test_fix_covers_saves_and_keeps_updated_at`, `test_fix_covers_skips_books_with_cover`, `test_dry_run_saves_nothing`
- [ ] Run, see them fail; implement; run; commit.

### Task 3: Already-started backfill and quick Start

**Files:** Modify `app/domain/library.py`, `app/ui/books.py`, `app/ui/templates/book_form.html`,
`app/ui/templates/book.html`, `app/ui/templates/library.html`, `app/static/css/app.css`,
`app/static/js/app.js` (show/hide the fields); Create `app/ui/templates/start_form.html`,
`partials/already_started.html`. Test: `tests/test_backfill.py`.

**Interfaces — Produces:**
- `library.BackfillError(ValueError)`
- `library.backfill_values(current: float, days: int) -> list[float]`
- `library.check_backfill(started_on: date, current: float, today: date) -> None` (raises BackfillError
  "The start date can't be in the future" / "Enter where you are now, above 0")
- `library.start_read_backfilled(db, user, book_id, started_on, current, today) -> models.Read`
- UI: `GET /books/{id}/start` renders `start_form.html`. `POST /books/{id}/start` with no `already_started`
  starts today (as now). With `already_started=1`, it uses `started_on` + `current`; invalid input → 422 re-render.
  `POST /books/new` validates the backfill fields **before** creating the book.
- Book page "Start reading" → a link to `/books/{id}/start`. Each Want to read row gets a "Start" link to the same page.

- [ ] Tests: `test_backfill_values_even` (150, 5 → [30,60,90,120,150]), `test_backfill_values_rounding`
  (100, 3 → [33,67,100]), `test_backfill_fraction_ends_exact` (42.5, 4 → last 42.5),
  `test_start_backfilled_dec9` (today Dec 14, started Dec 9, 150 → 5 sessions Dec 9..13, source backfill),
  `test_start_today_one_session`, `test_future_date_rejected`, `test_add_book_already_started`,
  `test_add_book_bad_backfill_creates_nothing`, `test_start_form_page_and_post`, `test_start_when_reading_409`,
  `test_want_list_has_start_link`
- [ ] Run, see them fail; implement; run the full suite; commit.

### Task 4: Verify
- [ ] Full `pytest`; start the dev server; add a book as already started in the browser; Start a book from
  Want to read; screenshot.
