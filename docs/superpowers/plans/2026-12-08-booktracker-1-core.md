# BookTracker Plan 1: Core Tracker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A deployed, login-protected, phone-first book tracker at `books.appsforlife.online`. It covers books, reads, sessions with typed (Write) retellings, the three progress units, the optional timer, all statistics, per-user preferences, and the reading-lamp look.

**Architecture:**
- A FastAPI app renders server-side Jinja2 pages, using htmx for small interactions, and exposes a JSON API under `/api/v1` for the future Jarvis/ESP32 clients.
- Both the pages and the API call one domain layer (`app/domain/*`), which is pure functions plus SQLAlchemy queries scoped by `user_id`.
- SQLite lives on a Docker volume, with Alembic migrations run at container start.
- Charts are hand-made SVG strings built in Python.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, htmx 2 (vendored), SQLAlchemy 2.0, Alembic, argon2-cffi, httpx, pydantic-settings, pytest; Docker + Compose; GitHub Actions → GHCR → SSH deploy (the MealPlan pattern).

**Spec:** `docs/superpowers/specs/2026-12-08-booktracker-design.md`

**Roadmap (later plans, not in this one):**
- **Plan 2, Voice:** Talk mode with Whisper and the `transcribe` job, ▶ listen with Piper and the `tts` job, the worker container and the jobs table.
- **Plan 3, Imports:** Bookmory and `Books.docx`, with the review screen.
- **Plan 4, Summaries and Markdown export:** the llama.cpp container, the `summary` table and job, and `export/*.md`.

Plan 1 must leave clean seams for these:
- the Talk/Write switch shows **Write only** until Plan 2 sets `VOICE_ENABLED=true`;
- the `source` and `import_key` columns exist already.

## Global Constraints

- **UI language:** English, sentence case, active verbs ("Save retelling", "Start reading"). Book data is free Unicode, mostly Ukrainian.
- **Every user-owned row has `user_id`.**
  - Every query filters by the logged-in user.
  - Another user's id → **404** (never 403, never data).
- **Login:**
  - `users` table, argon2 password hashes.
  - Session cookie `bt_session`: signed, HttpOnly, Secure (prod), SameSite=Lax, **90 days**.
  - Login rate limit: **5 failed attempts per username per 15 min** → 429.
- **Preferences** (per user, page **Account → Preferences**):
  - `retellings_enabled` (first user created with `--retellings`, otherwise default **off**);
  - `retelling_input_mode` `write|talk` (last used, default `write`);
  - `retelling_language` default `uk`;
  - `track_reading_time` default **off**;
  - `timezone` default `Europe/Warsaw`;
  - `yearly_goals` map year→books.
- **Toggles never delete data.** Hidden features are hidden from UI and stats only.
- **Progress units:** `pages | percent | minutes`. The default comes from the book format: `paper`/`ebook`/None → `pages`, `audio` → `minutes`.
- **Speeds:**
  - pages/hour = total qualifying pages / total qualifying hours;
  - qualifying entries come only from `pages`-unit sessions with both delta > 0 and duration, plus imported reads with total_pages and imported_time_seconds;
  - plausibility **5–150 pages/hour**;
  - fewer than **3** qualifying → no number.
- **Forgotten timer:** running more than **3 hours** at app open → prompt "Timer running since HH:MM. Save as Xh Ym / Edit time / Discard."
- **Dates:** session dates and "today" are computed in the user's timezone, never UTC.
- **Palette:**

| Token | Hex |
|---|---|
| `--bg` | #1B2238 |
| `--panel` | #1F2740 |
| `--text` | #F2E9D8 |
| `--muted` | #B9B3C9 |
| `--lamp` | #F0B44C |
| `--fiction` | #9C8FD9 |
| `--nonfiction` | #5FB3A6 |

- **Fonts:** Newsreader (headings, big numbers) and Sora (UI), **self-hosted woff2**, no Google Fonts at runtime.
- **Layout:** usable at 375 px; desktop centred column max 720 px; visible focus; `prefers-reduced-motion` respected; WCAG AA contrast for text.
- **Deploy:**
  - Compose project `books` in `/opt/books`; domain `books.appsforlife.online`; site file `/opt/edge/sites/books.caddy`.
  - Backup: systemd timer at **03:30 UTC** into `/var/backups/books`, keep **14** days.
  - **Never modify anything under `/opt/mealplan` or MealPlan's containers. Never print `.env` contents.**
- **Server changes need Vitalii's explicit go-ahead at execution time** (Task 14). Plan 1 ships no server action without it.

## Review Focus

1. **A progress value that goes backwards or past the end** (a typo, or re-reading an earlier chapter): accepted and saved. The delta is clamped to 0 for stats, and a value above `total_pages` or above 100 % shows a warning but doesn't block saving. *Test: Task 6 `test_negative_delta_clamped`, `test_progress_beyond_total_warns`.*
2. **Late-night sessions:** a session saved at 00:30 Warsaw time belongs to that Warsaw date, and streaks use the user's "today". *Test: Task 6 `test_default_session_date_uses_user_timezone`, Task 8 `test_streak_uses_user_today`.*
3. **A brand-new user with no data:** every stats function and page renders empty states, with no division by zero and no "0 pages/hour". *Test: Task 8 `test_all_stats_empty_dataset`, Task 12 `test_home_and_stats_render_for_empty_user`.*
4. **Requesting another user's book, read, session or timer by id:** 404 everywhere, API and pages. *Test: Task 4 `test_other_users_book_is_404`, Task 6 `test_other_users_session_is_404`.*
5. **Library search in Cyrillic with different case** ("сліпо" finds "Сліпобачення"). SQLite `lower()` is ASCII-only, so search must casefold in Python. *Test: Task 4 `test_search_is_unicode_case_insensitive`.*

---

## File structure

```
pyproject.toml                 deps, pytest config, ruff
alembic.ini, migrations/       env.py + versions/
app/
  main.py                      create_app(); mounts static, routers, error handlers
  config.py                    Settings (pydantic-settings)
  db.py                        engine, SessionLocal, Base, get_db()
  models.py                    all ORM models
  cli.py                       `python -m app.cli create-user`
  auth.py                      hashing, cookie sessions, rate limit, current_user deps, /login /logout
  domain/
    ownership.py               get_owned()
    preferences.py             get/update preferences, user today()
    library.py                 books, series, reads, status transitions, search, shelf
    openlibrary.py             search + cover download
    progress.py                deltas, page-equivalents, progress fraction, pace/ETA
    sessions.py                create/update/delete sessions
    timer.py                   start/pause/resume/stop/forgotten
    stats.py                   StatsData + all metrics
  api/                         JSON routers: books.py, sessions.py, timer.py, stats.py, preferences.py
  ui/
    routes.py                  HTML pages
    charts.py                  SVG builders
    templates/                 base.html, login.html, home.html, record.html, library.html,
                               book.html, book_form.html, stats.html, preferences.html, partials/*
  static/                      css/app.css, js/app.js, js/htmx.min.js, fonts/*.woff2,
                               manifest.webmanifest, icons/*
tests/                         conftest.py + test_*.py per module
deploy/                        books.caddy.template, remote-deploy.sh, backup.sh,
                               books-backup.service, books-backup.timer
Dockerfile, compose.yaml, .github/workflows/deploy.yml, .gitignore, .dockerignore
```

---

### Task 1: Project skeleton, config, health check

**Files:**
- Create: `pyproject.toml`, `app/__init__.py`, `app/main.py`, `app/config.py`, `tests/conftest.py`, `tests/test_health.py`, `.gitignore`.
- `.gitignore` covers: `.superpowers/`, `imports/`, `*.db`, `.env`, `__pycache__/`, `.venv/`.

**Interfaces:**
- Produces:
  - `create_app(settings: Settings | None = None) -> FastAPI`
  - `Settings` fields: `database_url: str = "sqlite:////data/books.db"`, `secret_key: str`, `data_dir: Path = Path("/data")`, `secure_cookies: bool = True`, `voice_enabled: bool = False`
  - fixture `settings(tmp_path)` → Settings with `sqlite:///{tmp_path}/t.db`, `secure_cookies=False`
  - fixture `app`, fixture `client` (TestClient)

- [ ] **Step 1:** `git init` in `/Users/support/Desktop/BookTracker`, create `.gitignore`, `python3.12 -m venv .venv`, write `pyproject.toml` with the Tech Stack deps plus `pytest`, `ruff`; `pip install -e .[dev]`.
- [ ] **Step 2: Write the failing test** `tests/test_health.py`:
```python
def test_health(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
```
- [ ] **Step 3:** Run `pytest tests/test_health.py -v`. Expected: FAIL (import error).
- [ ] **Step 4:** Implement `Settings` (env prefix `BT_`) and `create_app` with `GET /healthz`.
- [ ] **Step 5:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 6:** Commit: `git add -A && git commit -m "chore: project skeleton with health check"`

### Task 2: Database models and first migration

**Files:**
- Create: `app/db.py`, `app/models.py`, `alembic.ini`, `migrations/env.py`, `migrations/versions/0001_initial.py`, `tests/test_models.py`.

**Interfaces:**
- Produces (SQLAlchemy 2 typed models, table names in brackets):
  - `User[users]`: id, username (unique), display_name, password_hash, created_at.
  - `UserPreferences[user_preferences]`: user_id PK/FK, retellings_enabled bool, retelling_input_mode str, retelling_language str, track_reading_time bool, timezone str, yearly_goals JSON dict[str,int].
  - `Series[series]`: id, user_id, name; unique (user_id, name).
  - `Book[books]`: id, user_id, title, authors, translators?, kind (`fiction|nonfiction`), series_id?, series_number (float)?, total_pages?, total_minutes?, format (`paper|ebook|audio`)?, isbn?, publisher?, cover_path?, language?, tags JSON list, source (`app|bookmory|gdoc`) default `app`, import_key?, created_at, updated_at.
  - `Read[reads]`: id, user_id, book_id, status (`reading|paused|finished|abandoned`), progress_unit (`pages|percent|minutes`), start_value float default 0, started_on date?, finished_on date?, rating float?, imported_time_seconds int?, source, import_key?, created_at.
  - `ReadingSession[reading_sessions]`: id, user_id, read_id, date, progress_end float?, duration_seconds int?, retelling_text?, retelling_source (`voice|typed|imported`)?, source, import_key?, created_at, updated_at.
  - `Note[notes]`: id, user_id, book_id, date, page?, text?, image_path?, source, import_key?.
  - `Timer[timers]`: user_id PK, read_id, started_at (tz-aware UTC), paused_at?, accumulated_seconds int default 0.
  - `get_db()` dependency; `init_engine(settings)`.

- [ ] **Step 1: Write failing tests** `tests/test_models.py`:
  - `test_migration_creates_all_tables`: runs `alembic upgrade head` against a tmp DB and asserts the table set equals the 9 names above plus `alembic_version`.
  - `test_book_cascade_deletes_reads_and_sessions`: deleting a Book removes its reads, sessions and notes.
- [ ] **Step 2:** Run `pytest tests/test_models.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the models with `ON DELETE CASCADE` FKs (and enable `PRAGMA foreign_keys=ON` on connect). Write migration `0001_initial` (autogenerate, then review). Add an index on `(user_id, date)` for `reading_sessions`.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: data model and initial migration`

### Task 3: Auth: users, CLI, login, cookie sessions, rate limit

**Files:**
- Create: `app/auth.py`, `app/cli.py`, `app/ui/templates/login.html` (unstyled for now), `tests/test_auth.py`.

**Interfaces:**
- Produces:
  - `hash_password(pw: str) -> str`, `verify_password(pw: str, hashed: str) -> bool`
  - `create_user(db, username: str, display_name: str, password: str, retellings_enabled: bool = False) -> User` (also creates `UserPreferences` with defaults)
  - dependency `current_user(request, db) -> User`. For pages it redirects to `/login?next=…`; for `/api/*` it returns 401 JSON.
  - CLI: `python -m app.cli create-user USERNAME --display-name NAME [--retellings]`, which prompts for the password twice and never echoes it.
  - fixture `user` (username `vitalii`, retellings on), fixture `auth_client` (logged in)

- [ ] **Step 1: Write failing tests:**
```python
def test_login_sets_90_day_cookie(client, user):
    r = client.post("/login", data={"username": "vitalii", "password": "pw-123456"}, follow_redirects=False)
    assert r.status_code == 303
    c = r.cookies.get("bt_session"); assert c
    assert "Max-Age=7776000" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]

def test_wrong_password_rejected(client, user): ...   # 200 page with "Wrong username or password", no cookie
def test_rate_limit_after_5_failures(client, user): ... # 6th attempt -> 429, even with the right password
def test_pages_redirect_to_login(client): ...          # GET / -> 303 to /login?next=/
def test_api_requires_auth(client): ...                # GET /api/v1/books -> 401
def test_logout_clears_cookie(auth_client): ...
def test_create_user_cli_sets_prefs(tmp_db): ...       # --retellings -> retellings_enabled True; default False
```
- [ ] **Step 2:** Run `pytest tests/test_auth.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement:
  - Signed cookie via `itsdangerous.TimestampSigner(settings.secret_key)` holding the user id, max_age 90 days.
  - In-memory rate limiter keyed by username (a single-process app is acceptable).
  - Login form template.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: users, login, cookie sessions, create-user CLI`

### Task 4: Library: books, series, reads, statuses, search

**Files:**
- Create: `app/domain/ownership.py`, `app/domain/library.py`, `app/api/books.py`, `tests/test_library.py`.

**Interfaces:**
- Consumes: models, `current_user`.
- Produces:
  - `get_owned(db, model: type[T], id: int, user: User) -> T`, which raises `NotFound` (→ 404).
  - `BookIn` (pydantic): title, authors, kind, total_pages?, total_minutes?, format?, isbn?, publisher?, series_name?, series_number?, cover_url?
  - `create_book(db, user, data: BookIn) -> Book`, which get-or-creates the Series by name (case-insensitive, per user).
  - `update_book(db, user, book_id, data: BookIn) -> Book`; `delete_book(db, user, book_id) -> None`
  - `default_unit(book: Book) -> Literal["pages","percent","minutes"]`
  - `start_read(db, user, book_id, started_on: date, unit: str | None = None) -> Read`
  - `change_read_status(db, user, read_id, action: Literal["pause","resume","finish","abandon"], on: date, rating: float | None = None) -> Read`
  - `shelf(book: Book) -> Literal["reading","want","finished","paused","abandoned"]`: from the latest read by `started_on`/`created_at`; no reads → `want`.
  - `search_books(db, user, q: str, shelf: str | None) -> list[Book]`: Python `casefold()` match on title, authors and series name.
  - API: `GET/POST /api/v1/books`, `GET/PATCH/DELETE /api/v1/books/{id}`, `POST /api/v1/books/{id}/reads`, `POST /api/v1/reads/{id}/{action}`

- [ ] **Step 1: Write failing tests:**
  - `test_create_book_creates_series_once`: two books with series "Dune" and "dune" share one Series.
  - `test_default_unit_audio_is_minutes`: audio → minutes; ebook → pages; None → pages.
  - `test_finish_sets_date_and_rating`, plus `test_rating_must_be_half_steps_0_5_to_5`: 4.5 OK; 0 and 5.2 → 422.
  - `test_resume_only_from_paused`: resuming a finished read → 409.
  - `test_read_again_creates_second_read`: a finished book can start a new read; `shelf` → `reading`.
  - `test_several_books_can_be_reading`.
  - `test_other_users_book_is_404`: GET, PATCH, DELETE and start_read on another user's book → 404.
  - `test_search_is_unicode_case_insensitive`: "сліпо" finds "Сліпобачення"; "DUNE" finds series Dune.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the domain and API.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: library domain and books API`

### Task 5: Open Library lookup and covers

**Files:**
- Create: `app/domain/openlibrary.py`, a route in `app/api/books.py` (`GET /api/v1/lookup?q=`), `tests/test_openlibrary.py`.

**Interfaces:**
- Produces:
  - `search_openlibrary(q: str, client: httpx.Client) -> list[BookCandidate]`
    - `BookCandidate(title, authors, total_pages|None, isbn|None, cover_url|None, publisher|None)`
    - If `q` is 10/13 digits → ISBN lookup `https://openlibrary.org/isbn/{isbn}.json`; otherwise `https://openlibrary.org/search.json?q=…&limit=8&fields=title,author_name,number_of_pages_median,isbn,cover_i,publisher`
    - Cover URL: `https://covers.openlibrary.org/b/id/{cover_i}-L.jpg`
    - Timeout 5 s.
  - `download_cover(url: str, dest_dir: Path, client) -> str | None`: saves to `{data_dir}/covers/{user_id}/{uuid}.jpg`, max 5 MB, image content-types only. Returns the relative path, or None on failure.
  - Static route serving covers only to their owner: `GET /covers/{user_id}/{name}` → 404 for other users.

- [ ] **Step 1: Write failing tests** using `httpx.MockTransport` (no network):
  - `test_search_maps_fields`
  - `test_isbn_query_uses_isbn_endpoint`
  - `test_timeout_returns_empty_list`: the UI then falls back to manual entry
  - `test_cover_download_rejects_non_image`
  - `test_cover_served_only_to_owner`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Set a User-Agent of `BookTracker/1.0 (personal use)` with no personal data.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: Open Library lookup and cover download`

### Task 6: Progress units, sessions, preferences

**Files:**
- Create: `app/domain/progress.py`, `app/domain/sessions.py`, `app/domain/preferences.py`, `app/api/sessions.py`, `app/api/preferences.py`, `tests/test_progress.py`, `tests/test_sessions.py`, `tests/test_preferences.py`.

**Interfaces:**
- Produces:
  - `user_today(prefs: UserPreferences, now: datetime | None = None) -> date`: in `prefs.timezone`.
  - `get_prefs(db, user) -> UserPreferences`; `update_prefs(db, user, **changes) -> UserPreferences`. Validates the input mode ∈ {write,talk} and the timezone via zoneinfo; `talk` is rejected with 422 while `voice_enabled` is False.
  - `session_deltas(read: Read, sessions: list[ReadingSession]) -> dict[int, float | None]`
    - Ordered by (date, created_at).
    - Delta = progress_end − previous known progress_end (or `read.start_value`).
    - A session without progress_end → None, and the previous value carries forward.
    - Negative → 0.
  - `to_pages(delta: float, unit: str, book: Book) -> float | None`
    - pages → delta
    - percent → delta/100 × total_pages (None if no total_pages)
    - minutes → delta/total_minutes × total_pages (None unless both are known)
  - `progress_fraction(read, sessions, book) -> float | None`: last progress / (total_pages | 100 | total_minutes), capped at 1.
  - `pace_and_eta(read, sessions, book, today: date) -> tuple[float | None, date | None]`
    - Pace = (last progress − first progress among this read's sessions dated within the last **14** days) / (days between those two sessions).
    - Needs ≥ **2** such sessions with progress, on different dates, and a known total.
    - ETA = today + ceil(remaining / pace) days.
  - `SessionIn`: read_id, date?, progress_end?, duration_seconds?, retelling_text?, retelling_source?
  - `create_session(db, user, data: SessionIn) -> tuple[ReadingSession, list[str]]`
    - Returns warnings, e.g. `"Page 412 is past the book's 380 pages"`.
    - Date defaults to `user_today`.
    - Percent > 100 → saved with a warning.
    - Any negative value → 422.
    - At least one of progress_end, retelling_text or duration_seconds is required.
  - `update_session(...)`, `delete_session(...)`, same rules.
  - API: `GET/PATCH /api/v1/preferences`, `POST /api/v1/sessions`, `PATCH/DELETE /api/v1/sessions/{id}`, `GET /api/v1/reads/{id}/sessions`

- [ ] **Step 1: Write failing tests:**
  - `test_negative_delta_clamped`: pages 50 → 40 → 60 gives deltas 50, 0, 20.
  - `test_progress_beyond_total_warns`: page 412 of 380 is saved, and the warnings list contains the message.
  - `test_percent_to_pages`: 25 % of 400 → 100.0; percent with no total_pages → None.
  - `test_minutes_to_pages_needs_both_totals`
  - `test_session_without_progress_carries_previous`: 50, None, 70 → 50, None, 20.
  - `test_pace_needs_two_sessions_and_total`
  - `test_eta_example`:
```python
# total 380, sessions: Dec 1 p.100, Dec 7 p.212; today Dec 7
pace, eta = pace_and_eta(read, sessions, book, date(2026,12,7))
assert round(pace, 1) == 18.7 and eta == date(2026,12,16)
```
  - `test_default_session_date_uses_user_timezone`: now = 2026-12-07 23:30 UTC with Europe/Warsaw → date 2026-12-08.
  - `test_empty_session_rejected`: 422.
  - `test_other_users_session_is_404`
  - `test_toggling_retellings_keeps_text`: turn off, PATCH prefs back on; the retelling text is still there.
  - `test_talk_mode_rejected_without_voice`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the domain and API.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: progress units, sessions, preferences`

### Task 7: Reading timer

**Files:**
- Create: `app/domain/timer.py`, `app/api/timer.py`, `tests/test_timer.py`.

**Interfaces:**
- Produces:
  - `start_timer(db, user, read_id, now) -> Timer`: 409 `TimerConflict` (with the active read_id) if one is already running.
  - `pause_timer(db, user, now) -> Timer`; `resume_timer(db, user, now) -> Timer`
  - `elapsed_seconds(timer: Timer, now) -> int`
  - `stop_timer(db, user, now) -> tuple[int, int]`: returns (read_id, seconds) and deletes the timer. The UI then opens the session form prefilled with `duration_seconds`.
  - `discard_timer(db, user) -> None`
  - `is_forgotten(timer, now) -> bool`: elapsed > **3 h**.
  - API: `GET /api/v1/timer`, `POST /api/v1/timer/{start|pause|resume|stop|discard}`. All return 404 when `track_reading_time` is off, except `discard`.

- [ ] **Step 1: Write failing tests:**
  - `test_elapsed_excludes_paused_time`: start 20:00, pause 20:30, resume 21:00, now 21:15 → 2700.
  - `test_second_start_conflicts`
  - `test_forgotten_after_3h`: 3h00m01s → True; 2h59m → False.
  - `test_timer_survives_new_client`: start with one client, read it with a new TestClient on the same cookie → same started_at.
  - `test_timer_endpoints_hidden_when_tracking_off`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: optional reading timer`

### Task 8: Statistics

**Files:**
- Create: `app/domain/stats.py`, `app/api/stats.py`, `tests/test_stats.py`, `tests/factories.py` (helpers `make_book`, `make_read`, `make_session`).

**Interfaces:**
- Produces:
  - `StatsData` dataclass (books, reads, sessions grouped by read, prefs) and `load_stats_data(db, user) -> StatsData`.
  - Pure functions over `StatsData`, numbered as in spec §7.6:
    1. `books_per_month(d, year) -> list[MonthBooks(month:int, fiction:int, nonfiction:int)]`: finished reads by `finished_on`.
    2. `pages_per_month(d, year) -> list[MonthPages(month, actual: float, estimated: float)]`
       - Actual comes from app sessions via `session_deltas` + `to_pages`.
       - Estimated comes from reads **with no sessions** and `source != "app"`: total_pages spread evenly over started_on…finished_on (inclusive), split across months.
       - Abandoned reads only count actual.
       - Also `pages_per_day_avg(d, year, today) -> float | None`.
    3. `goal_progress(d, year, today) -> GoalProgress(finished, goal|None, ahead_by: float|None)`: ahead_by = finished − goal × day_of_year/days_in_year.
    4. `streak(d, today) -> int`: consecutive days with ≥1 `source="app"` session, ending today or yesterday. Also `reading_days(d, start, end) -> set[date]`, app sessions only.
    5. `current_reads(d, today) -> list[CurrentRead(book, read, fraction, pace, eta)]`
    6. `days_per_book(d, year) -> tuple[float | None, float | None]`: (avg days = finished−started+1, avg total_pages).
    7. `kind_split(d, year) -> dict[str, dict[str, float]]`: `{"fiction": {"books": n, "pages": p}, "nonfiction": {...}}`
    8. `ratings(d, year) -> Ratings(distribution: dict[float,int], top: list[Book])`: top 5 by rating, then by most recent finished_on.
    9. `series_tracker(d) -> list[SeriesStatus(series, finished_numbers: list[float], next_number: float|None, next_book: Book|None)]`: next = lowest series_number in the library not finished; else max+1 with `next_book=None`.
    10. `retelling_stats(d, year) -> RetellingStats(words_per_month: list[int], with_retelling: int, without_retelling: int, books_without: list[Book])`
    - plus `time_stats(d, year) -> TimeStats(hours_per_month: list[float], avg_session_minutes: float|None, pages_per_hour: float|None)`, applying the Global Constraints speed rule.
  - `GET /api/v1/stats?year=YYYY|all`: JSON of all of the above. **It omits `time` unless `track_reading_time`, and omits `retellings` unless `retellings_enabled`.**

- [ ] **Step 1: Write failing tests** (all with explicit dates):
  - `test_books_per_month_split`
  - `test_estimated_pages_spread_across_months`: a 310-page imported read Jan 30–Feb 1 (3 days) → Jan 206.67, Feb 103.33.
  - `test_estimated_not_used_when_read_has_sessions`
  - `test_goal_ahead_behind`: goal 30, 25 finished on 2026-12-08 → ahead_by = 25 − 30 × 342/365 ≈ −3.11.
  - `test_streak_counts_app_sessions_only`: imported sessions on consecutive days don't count.
  - `test_streak_uses_user_today`: last session yesterday → streak continues; two days ago → 0.
  - `test_series_next_book`
  - `test_pages_per_hour_ignores_untimed_and_implausible`: sessions (30 pages/1h), (40/1h), (500/1h), (20/no time) → only 2 qualify → None; add a third (35/1h) → 35.0.
  - `test_audio_reads_never_give_speed`
  - `test_all_stats_empty_dataset`: every function returns empty/None without exceptions.
  - `test_api_hides_time_and_retellings_when_off`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: statistics`

### Task 9: Reading-lamp shell: theme, fonts, navigation, PWA

**Files:**
- Create: `app/ui/routes.py` (router skeleton), `app/ui/templates/base.html`, restyle `login.html`, `app/static/css/app.css`, `app/static/js/app.js`, `app/static/js/htmx.min.js` (htmx 2.0.4 from jsdelivr, vendored), `app/static/fonts/` (Newsreader 400/600 and Sora 400/600 woff2 from `@fontsource`, vendored), `app/static/manifest.webmanifest`, `app/static/icons/icon-192.png|512.png|apple-touch-icon.png` (a lamp glyph on #1B2238), `tests/test_shell.py`.

**Interfaces:**
- Produces:
  - Jinja `base.html` blocks `title`, `content`.
  - Context var `nav_center`: `"record"` when retellings are on, otherwise `"log"`.
  - Tab bar: Home `/`, Library `/library`, centre (Record `/record` or Log progress `/record`), Stats `/stats`, Account `/account/preferences`.
  - CSS tokens: the palette names from Global Constraints, plus `--font-serif: "Newsreader"`, `--font-sans: "Sora"`.
  - The `.lamp-glow` background (radial gradient from the bottom, as in the chosen mockup).

- [ ] **Step 1: Write failing tests:**
  - `test_base_has_manifest_and_theme_color` (`#1B2238`)
  - `test_no_external_font_requests`: the rendered HTML has no `fonts.googleapis.com`.
  - `test_nav_center_label_follows_retellings_pref`: "Record" vs "Log progress".
  - `test_static_fonts_served`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the shell.
  - Bottom tab bar on phones; centred 720 px column on desktop.
  - Focus outlines in `--lamp`.
  - `@media (prefers-reduced-motion: reduce)` disables the glow animation.
  - Viewport with `viewport-fit=cover` and safe-area padding for the iPhone home bar.
- [ ] **Step 4:** Run `pytest -v`. Expected: PASS.
- [ ] **Step 5:** Visual check: run `uvicorn app.main:create_app --factory`, open `/login` in the browser at 375 px and at desktop width, screenshot both, and compare against the "Reading lamp" mockup (B).
- [ ] **Step 6:** Commit: `feat: reading-lamp shell, fonts, PWA manifest`

### Task 10: Library, add/edit book, book page

**Files:**
- Create: `app/ui/templates/library.html`, `book_form.html`, `book.html`, `partials/session_item.html`, `partials/lookup_results.html`; routes in `app/ui/routes.py`; `tests/test_ui_library.py`.

**Interfaces:**
- Consumes: library, openlibrary, progress, sessions domain.
- Produces pages:
  - `/library?shelf=reading|want|finished|paused_abandoned&q=`: tabs and search.
  - `/books/new` and `/books/{id}/edit`: the form. A title/ISBN field with htmx lookup → candidates → "Use this" fills the fields; manual entry always available.
  - `/books/{id}`:
    - Header: cover (or a generated spine: title on a `--fiction`/`--nonfiction` coloured block), series and number, progress bar, pace and ETA.
    - Actions: Start reading, Pause, Resume, Finish (rating stars 0.5 steps, optional), Abandon, Read again.
    - Sessions newest first: date, progress range in the read's unit, duration (only if time tracking is on), retelling text (only if retellings are on), Edit, Delete (with a confirm).
    - Notes section.

- [ ] **Step 1: Write failing tests:**
  - `test_library_tabs_filter_by_shelf`
  - `test_add_book_manual`: POST the form → redirect to the book page.
  - `test_book_page_hides_retelling_text_when_off`: the text isn't in the HTML, but it's still in the DB.
  - `test_book_page_hides_duration_when_tracking_off`
  - `test_progress_label_by_unit`: "p. 189–212" / "45–60 %" / "2h 10m–3h 05m".
  - `test_finish_with_rating_flow`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the templates and routes. The copy uses the spec's verbs.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Visual check at 375 px and desktop: library, book page with 3 sessions, add-book lookup. Screenshot and fix anything off-palette or cramped.
- [ ] **Step 6:** Commit: `feat: library and book pages`

### Task 11: Record / Log progress screen and timer UI

**Files:**
- Create: `app/ui/templates/record.html`, `partials/timer_bar.html`, `partials/forgotten_timer.html`; routes; `tests/test_ui_record.py`.

**Interfaces:**
- Consumes: sessions, timer, preferences domain.
- Produces:
  - `/record`:
    - Lists `reading` books, with the last-used book (most recent session's read) preselected.
    - **Retellings on:** the lamp area with a **Talk / Write** switch. Talk is shown disabled with the note "Voice arrives soon" while `voice_enabled` is false. Write shows a textarea.
    - Then the progress field labelled by unit ("Stopped at page ___" / "Stopped at ___ %" / "Listened up to ___ h ___ m"), then **Save retelling**.
    - **Retellings off:** title "Log progress", book picker, progress field, **Save progress**.
    - Saving shows warnings (e.g. past the last page) as a non-blocking notice on the book page.
  - **Timer bar** (only if track_reading_time): Start reading / Pause / Resume / Stop. Stop opens `/record?read={id}&duration={s}` with the duration shown and editable.
  - **Forgotten timer:** on any page load, if `is_forgotten`, show a modal with exactly: "Timer running since {HH:MM}. Save as {Xh Ym} / Edit time / Discard."

- [ ] **Step 1: Write failing tests:**
  - `test_record_preselects_last_used_book`
  - `test_write_mode_saves_typed_retelling`: retelling_source = "typed".
  - `test_input_mode_remembered`
  - `test_log_progress_when_retellings_off`: no textarea in the HTML; saving creates a progress-only session.
  - `test_timer_bar_hidden_when_tracking_off`
  - `test_stop_prefills_duration`
  - `test_forgotten_timer_modal_text`: timer started 21:40 Warsaw, now 01:00 → "Timer running since 21:40. Save as 3h 20m".
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
  - The lamp is a large round button with the amber radial gradient and glow, matching mockup B. In Write mode the lamp shrinks above the textarea.
  - Prevent double submit: disable the button on submit.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Visual check at 375 px for retellings on (Write), retellings off, and with the timer running.
- [ ] **Step 6:** Commit: `feat: record and log-progress screen with timer`

### Task 12: Home, Stats page, SVG charts

**Files:**
- Create: `app/ui/charts.py`, `app/ui/templates/home.html`, `stats.html`; routes; `tests/test_charts.py`, `tests/test_ui_stats.py`.

**Interfaces:**
- Consumes: `app/domain/stats.py` (Task 8).
- Produces:
  - `goal_ring(finished: int, goal: int | None, size: int = 160) -> str`: SVG. Amber arc; with no goal it shows the count only.
  - `month_bars(data: list[MonthBooks]) -> str`: stacked lavender (fiction) on teal (non-fiction), 12 bars, month initials.
  - `pages_bars(data: list[MonthPages]) -> str`: actual solid, estimated hatched or 50 % opacity, with an "estimated" legend.
  - `reading_calendar(days: set[date], end: date, weeks: int = 12) -> str`: a heatmap grid.
  - `ratings_bars(dist) -> str`
  - Every SVG has `role="img"` and an `aria-label` summary.
  - Home `/`:
    - Greeting "Morning/Afternoon/Evening, {display_name}" from the user's local hour (05–12 / 12–18 / otherwise).
    - Streak line ("Day N of your reading streak.", or "Start a streak today." when 0), goal ring, three numbers (pages this year, pace pages/day, days per book), month bars, current books with progress and ETA.
    - The "yesterday" card is **not** in Plan 1, since it needs ▶ listen from Plan 2.
  - `/stats?year=`: year selector (years with data + "All time") and all 10 sections.
    - Time stats only if tracking is on; retelling stats only if retellings are on.
    - An empty-state line per section, e.g. "Finish a book to see it here."

- [ ] **Step 1: Write failing tests:**
  - `test_goal_ring_arc_fraction`: 25/30 → the arc covers 83.3 % (check the stroke-dasharray values).
  - `test_month_bars_has_12_bars_and_aria_label`
  - `test_pages_bars_marks_estimated`
  - `test_home_and_stats_render_for_empty_user`: 200, no "nan"/"None"/"0 pages/hour" in the HTML.
  - `test_greeting_by_local_hour`
  - `test_stats_hides_time_section_when_off`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Numbers in Newsreader, labels in Sora; no gridlines beyond a baseline; the glow only on Home.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Visual check: seed a realistic dataset (a dev command `python -m app.cli seed-demo`, which creates ~25 books over 2026; the command refuses to run when `BT_DATABASE_URL` points to `/data`). Screenshot Home and Stats at 375 px and desktop and compare with mockup B.
- [ ] **Step 6:** Commit: `feat: home and stats pages with SVG charts`

### Task 13: Account → Preferences page

**Files:**
- Create: `app/ui/templates/preferences.html`; routes; `tests/test_ui_preferences.py`.

**Interfaces:**
- Consumes: `update_prefs`.
- Produces `/account/preferences` with:
  - **Retellings** (on/off), with the help text "Retell what you read, by talking or writing. Off hides retellings everywhere; nothing is deleted."
  - **Track reading time** (on/off), with the help text "Show a timer and time-based stats. Off hides them; nothing is deleted."
  - **Retelling language** (select: Ukrainian `uk`, English `en`, Polish `pl`); only shown if retellings are on.
  - **Yearly goal** for the current year (number, optional).
  - **Time zone** (select of common zones, default Europe/Warsaw).
  - **Change password** (current + new twice).
  - **Log out.**

- [ ] **Step 1: Write failing tests:**
  - `test_toggle_retellings_changes_nav`
  - `test_toggle_time_tracking_shows_timer_bar`
  - `test_goal_saved_per_year`
  - `test_change_password_requires_current`
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: account preferences`

### Task 14: Container, deploy pipeline, backups (server steps need Vitalii's go-ahead)

**Files:**
- Create: `Dockerfile`, `.dockerignore`, `compose.yaml`, `deploy/books.caddy.template`, `deploy/remote-deploy.sh`, `deploy/backup.sh`, `deploy/books-backup.service`, `deploy/books-backup.timer`, `.github/workflows/deploy.yml`, `docs/deploy.md`.

**Interfaces:**
- Produces:
  - **Image** `ghcr.io/tiserrr/booktracker:<git-sha>`: python:3.12-slim, non-root user, entrypoint `alembic upgrade head && uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers`.
  - **compose.yaml** (project name `books`):
    - Service `web` with `env_file: .env` (BT_SECRET_KEY) and `image.env` (IMAGE_TAG).
    - Volume `books_data:/data`.
    - Networks: `default` plus external `edge` with alias `books-web`.
    - Healthcheck on `/healthz`; `restart: unless-stopped`; `mem_limit: 512m`.
  - **`deploy/books.caddy.template`:** `books.appsforlife.online { reverse_proxy books-web:8000 }`. No basic auth; the app has its own login.
  - **`remote-deploy.sh <sha>`** (runs as `deploy`, the same flow as the removed algo script):
    - write `image.env`, `docker login ghcr.io` with the token from stdin, `compose pull && up -d`;
    - wait for `/healthz`;
    - install the site file to `/opt/edge/sites/books.caddy`, then `caddy validate` and `caddy reload` in `edge-caddy-1`, restoring the previous file on failure.
  - **Workflow:** on push to `main`:
    - run `pytest`;
    - build and push the image;
    - copy `compose.yaml`, `deploy/*` to `/opt/books`;
    - `ssh deploy@<host> bash /opt/books/remote-deploy.sh <sha>`.
    - Secrets: `DEPLOY_HOST`, `DEPLOY_SSH_KEY`.
  - **Backup:** `backup.sh` runs `sqlite3 /data/books.db ".backup /backup/books-YYYYMMDD.db"` via `docker compose exec`, tars `/data/covers`, and prunes files older than 14 days. The timer is `OnCalendar=*-*-* 03:30:00 UTC`.
  - **`docs/deploy.md`:** the one-time steps and how to pull a backup to the Mac (`scp`).

- [ ] **Step 1: Write a failing test** `tests/test_container.py` (marked `docker`, skipped when Docker isn't available): build the image, run it with a tmp volume and `BT_SECRET_KEY=x`, and expect `GET /healthz` → 200 within 20 s and the migrations applied.
- [ ] **Step 2:** Run `pytest -m docker -v`. Expected: FAIL (no Dockerfile).
- [ ] **Step 3:** Implement the files above.
- [ ] **Step 4:** Run `pytest -m docker -v`. Expected: PASS. `pytest -v` remains green.
- [ ] **Step 5:** Commit: `feat: container, deploy pipeline, backups`
- [ ] **Step 6: STOP. Ask Vitalii before any server or GitHub action.** List exactly:
  - **Vitalii does these:** create the GitHub repo `booktracker`; add the `DEPLOY_HOST` and `DEPLOY_SSH_KEY` secrets; add a DNS A record `books.appsforlife.online` → 162.19.255.143.
  - **On the server, with his explicit OK:**
    - `sudo install -d -o deploy -g deploy /opt/books`;
    - create `/opt/books/.env` with a generated `BT_SECRET_KEY`, mode 600, owner deploy, **never printed**;
    - install the backup service and timer in `/etc/systemd/system/`, then `daemon-reload` and `enable --now books-backup.timer`.
- [ ] **Step 7:** After his go-ahead and the first green deploy:
  - `curl -s -o /dev/null -w "%{http_code}" https://books.appsforlife.online/healthz` → 200;
  - `https://mealplan.appsforlife.online/` still → 200;
  - run `create-user vitalii --display-name Vitalii --retellings` via `docker compose exec` (Vitalii types the password);
  - log in from the iPhone and "Add to Home Screen";
  - run the backup once manually (`systemctl start books-backup.service`) and confirm a file in `/var/backups/books`.
