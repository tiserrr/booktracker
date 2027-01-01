# BookTracker

**A phone-first reading tracker built around one habit: retelling what you just read, so you remember it.**

BookTracker is a self-hosted web app for tracking books, reading sessions and progress, with honest reading
statistics drawn as books. The look is calm and light: ink on warm white, one deep blue accent, and your reading
shown as spines on a shelf. You install it on your phone's home screen and it behaves like a native app. It runs in
production at [books.appsforlife.online](https://books.appsforlife.online) (invite-only).

<p align="center">
  <img src="docs/screenshots/home.png" width="240" alt="Home: this year's shelf against the goal, the current books and the month">
  <img src="docs/screenshots/library.png" width="240" alt="Library: a grid of covers with month and rating">
  <img src="docs/screenshots/book.png" width="240" alt="A book page with its retellings read as one story">
</p>
<p align="center">
  <img src="docs/screenshots/record.png" width="240" alt="Recording a retelling">
  <img src="docs/screenshots/stats.png" width="240" alt="Stats: books finished and reading days">
</p>

<sub>Screenshots show invented demo data: public-domain books.</sub>

---

## Why I built it

I read a lot, usually one fiction and one non-fiction book at the same time. After every reading session I retell
what I read, in my own words, to make it stick. For years that meant two tools that didn't know about each other:
a reading-tracker app for progress, and one huge Google Doc of retellings.

The trackers I tried also annoyed me in a specific way: they forced a reading timer, then showed absurd "reading
speeds" computed from sessions that had no real time recorded.

So I built one app that does both jobs, and does the numbers properly. I imported my full history into it and now
use it every day.

## What it does

**Library and reading**
- **Home** shows this year's finished books as one shelf, as wide as your goal, then what you are reading now (with
  progress and expected finish) and the month, one small book per day with the pages read. Arrows go back to earlier
  months.
- **Library** is a grid of covers with tabs for Reading, Want, Finished and Paused, and search by title, author or
  series. A book without a cover gets a drawn one.
- Add a book by searching **Open Library and Google Books at the same time**. Results are merged and de-duplicated
  by ISBN, and the app keeps the better cover. Manual entry always works, because many Ukrainian editions exist in
  neither catalogue.
- Statuses: Want to read, Reading, Paused, Finished, Abandoned, plus **re-reads** (one book can be read several
  times, each read with its own dates and rating).
- Series with numbering, ratings (half stars), fiction and non-fiction.
- **"I've already started this book"**: when you add a book halfway through, the app backfills one session per day
  from the start date, so the book counts in your pages and reading days. Your streak stays your own logs.
- Progress in **pages, percent or minutes** (for audiobooks). Every statistic converts these correctly, or leaves
  a session out of a statistic when it can't be converted honestly.

**Sessions and retellings**
- Log a session in seconds: pick the book, enter the page you stopped at, optionally write a retelling.
- A book's retellings can be read in order as one **story**, or session by session, separately for each re-read.
- Retellings can be turned off per user. The app then becomes a plain progress tracker with no retelling UI.
- An **optional reading timer**, stored on the server, so locking the phone or closing the app doesn't lose it.
  If you forget it running, the app asks what to do next time you open it. With the timer off, every time-based
  field and statistic disappears.

**Statistics** (drawn as books in hand-built SVG, no chart library)

Each one appears only when you have enough real data for it. Otherwise the whole section is absent: no zero, empty
chart or hint. Pick a year or all time.

- **Books finished:** a pile for each month, compared with the year before in books and pages.
- **Pages:** the year's total, pages a day and pages per month, then every year side by side. Imported history is
  spread over each read's dates and marked as estimated.
- **Reading days:** how many days you read, up to fourteen weeks of day books shaded by pages, and your streak. Days
  filled in when a book was added late are drawn apart and never count toward the streak.
- **How fast you read:** pages an hour, a column of books, earlier years, fiction against non-fiction, and hours.
  Only real timing counts, within plausible bounds (5–150 pages an hour) and from at least 3 timed entries.
- **Books you couldn't put down:** the days you read each one and its best day, from your logs. Books without daily
  logs get a simpler list.
- **Your biggest reading days:** the days with the most pages, and what you read.
- **Whether your books are getting longer:** average length over the last three years.
- **The book you've written:** all your retellings as a book, at 300 words a page.
- **Authors you lived with**, **fiction and non-fiction**, and your **five-star books**.
- **Series:** where you are in each one and which book is next.
- **All your pages, stacked:** how tall the pile would be.

**Accounts**
- Multi-user. Every row belongs to a user and every query is scoped to the logged-in user. Asking for someone
  else's book returns 404, never their data.
- Sign-up by **invite link** from an admin page. There is no email, so password resets are one-time links
  created by the admin.

## Engineering highlights

- **One domain layer, two front ends.** Server-rendered pages (Jinja2 + htmx) and a JSON API under `/api/v1`
  call the same functions in `app/domain/`. The API is there for future clients, such as a voice assistant.
- **Statistics as plain, tested functions.** Every metric in `app/domain/stats.py` and `app/domain/insights.py` is a pure function over the
  user's data, tested against hand-built scenarios, including tricky ones like mixed progress units,
  abandoned reads and imported history.
- **Dates in the user's time zone.** "Today", streaks and session dates come from each user's time zone,
  never from server UTC.
- **A real data migration.** A one-time importer (`scripts/importer/`) parses a Bookmory CSV export and a
  ~120k-word Word document of retellings, fuzzy-matches books across languages and scripts (Ukrainian ↔ English
  titles, Cyrillic ↔ Latin author names), and splits multi-book sections. Anything uncertain goes to a local
  review page for a human decision. The result is a reviewed bundle that a server command loads, and re-runs
  never touch data created in the app.
- **Cover matching that avoids false positives.** A CLI command finds covers for existing books. It saves one
  only on an ISBN match, or on a normalised title match plus an author surname match across scripts.
- **Security.** Argon2 password hashes, signed HttpOnly session cookies, login rate limiting (5 failures per
  username per 15 minutes), a same-origin check on every state-changing request, a strict Content Security
  Policy, and a container that runs as a non-root user.
- **Tested.** Over 600 tests with pytest (domain, API, UI routes, importer, CLI, backup script, Docker image),
  linted with ruff.

## Tech stack

| Area | Tools |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic |
| Front end | Server-rendered Jinja2 templates, htmx, hand-written CSS, hand-built SVG pictures, installable PWA |
| Data | SQLite on a Docker volume, migrations run on container start |
| External APIs | Open Library, Google Books (both free) |
| Testing | pytest, ruff |
| Delivery | Docker, GitHub Actions, GitHub Container Registry, Docker Compose on a VPS behind Caddy (automatic HTTPS) |
| Operations | Nightly SQLite backups with a systemd timer, health checks, one-command rollback |

## Architecture

```mermaid
flowchart LR
    Phone["Phone / desktop browser<br/>(installable web app)"] -- HTTPS --> Caddy["Caddy<br/>(TLS, reverse proxy)"]
    Caddy --> App

    subgraph App["FastAPI app (Docker)"]
        UI["Pages<br/>Jinja2 + htmx"]
        API["JSON API<br/>/api/v1"]
        Domain["Domain layer<br/>app/domain"]
        UI --> Domain
        API --> Domain
    end

    Domain --> DB[("SQLite<br/>+ cover files")]
    Domain -. book search, covers .-> Ext["Open Library<br/>Google Books"]
```

Every push to `main` runs a GitHub Actions pipeline:

1. **Test**: ruff and pytest.
2. **Build**: a Docker image tagged with the commit, pushed to GitHub Container Registry.
3. **Deploy**: over SSH (pinned host key, a dedicated deploy key). The server pulls the image, starts it, waits
   for `/healthz`, and installs the Caddy site config, restoring the previous one if validation fails.

Details are in [docs/deploy.md](docs/deploy.md).

## Project structure

```
app/
  domain/        business logic: library, sessions, progress units, timer, stats, book search, covers
  api/           JSON API (/api/v1)
  ui/            server-rendered pages, templates and the SVG book pictures
  static/        CSS, JS (htmx), self-hosted fonts, PWA manifest and icons
  auth.py        login, sessions, rate limiting
  security.py    same-origin check and security headers
  cli.py         admin commands: users, setup/reset links, import, cover fixing
migrations/      Alembic migrations
scripts/         local dev server, demo data, one-time importer and its review page
tests/           pytest suite
deploy/          deploy, backup and Caddy files for the server
docs/            deployment guide, design specs and implementation plans
```

## Running it locally

Requires Python 3.12+.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
./scripts/dev.sh
```

Then open http://127.0.0.1:8765 and log in as `demo` / `demo-pass-123`. The script creates a local database in
`.dev/` with three years of demo reading, so every section has data.

Run the checks:

```bash
.venv/bin/ruff check app tests scripts
.venv/bin/pytest -q
```

Or run the production image:

```bash
docker build -t booktracker .
docker run -p 8000:8000 -e BT_SECRET_KEY=change-me -e BT_SECURE_COOKIES=false booktracker
```

Create the first account with
`docker exec <container> python -m app.cli create-setup-link --base-url http://localhost:8000`, which prints a
one-time link that creates the admin account.

## How I work on it

Each feature starts as a short design spec (goals, non-goals, decisions and the approaches I rejected), then a
step-by-step implementation plan, then code with tests, delivered through pull requests. They are in
[docs/superpowers/specs](docs/superpowers/specs) and [docs/superpowers/plans](docs/superpowers/plans).

## Roadmap

- **Voice retellings:** hold a button, retell aloud, and get the text from a self-hosted Whisper model.
- **Listen back:** hear past retellings read by a Ukrainian text-to-speech voice (Piper).
- **Book summaries:** a local LLM summarises a book from your retellings, in the background.
- **Markdown export** of every book and its retellings.
- Open sign-up, and importing from other reading apps.

Everything runs on one small VPS with no paid APIs, which is a deliberate constraint.
