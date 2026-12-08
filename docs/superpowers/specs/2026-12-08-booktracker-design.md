# BookTracker: design

Date: 2026-12-08 · Status: approved by Vitalii (2026-12-08), including the Talk/Write switch and the retellings on/off preference

Items marked **(call)** were decided by Claude during design and haven't been explicitly confirmed by Vitalii; everything else was decided together.

## 1. Intent

Vitalii reads a lot (109 books since Jan 2024, usually one fiction and one non-fiction book in parallel) and **retells each reading session** to fix it in memory. Until now they have used two separate tools: the Bookmory app for tracking, and one big Google Doc of typed fiction retellings.

BookTracker replaces both with one personal web app. It is phone-first and also used on the Mac.

- **Retellings are the core.** After a reading session they pick the book, hold a button, and retell in Ukrainian. The app transcribes and saves it.
- **Rereading and listening.**
  - Fiction: the main use is recalling a whole book when the next book in a series comes out, sometimes a year later.
  - Non-fiction: the main use is the next day, reviewing yesterday's session to make it stick.
  - Both are done by **reading** the text or **listening** to it in a Ukrainian model voice (never their own recording).
- **A proper book tracker** around it: library, progress, statistics and charts. It should look good: the "reading lamp" visual direction (section 9).

It's a hobby project. It runs self-hosted with no paid APIs. Later, the voice assistant "Jarvis" (a separate, future project) may use it as its book/retelling backend.

## 2. Goals, non-goals, anti-goals

**Goals**
1. Capturing a retelling right after reading takes seconds: choose book → hold to talk → (optional) page → done.
2. Every retelling can be reread, edited, and listened to (Ukrainian TTS).
3. Full library with statuses, series, ratings, re-reads.
4. All 10 statistics in section 7.6, in the reading-lamp look.
5. Import of the full Bookmory history and the Google Doc of fiction retellings, with one review step.
6. An optional reading timer that disappears completely when switched off.

**Non-goals (this version)**
- Jarvis voice assistant, ESP32 device, any other agents, voice questions outside the app.
- Sign-up, invites, or admin screens for other users (the data model and auth are ready for them; see section 3). Social features, Goodreads/StoryGraph sync.
- Native apps, offline mode.
- Importing the small non-fiction retelling doc (Vitalii pastes the few entries by hand).

**Anti-goals (would make it a failure even if it "works")**
- **Forcing the timer**, or showing absurd speeds computed from sessions without time (Vitalii's explicit dislike of other apps).
- **Losing or altering retelling text.** The LLM never rewrites a saved retelling. Retellings are only changed by explicit user edits.
- **Slow or fiddly capture,** because then retellings stop happening.
- **Stats that are wrong in obvious ways**, e.g. "0 pages/day" for imported books or streaks invented from imported history.

## 3. Constraints

**Server:** the existing VPS (OVH, Ubuntu 26.04):
- 4 vCPUs (Haswell, AVX2 only), 7.6 GiB RAM (~6.7 GiB free), 2 GiB swap, ~67 GB free disk.
- Shared with **MealPlan**, which must not be touched.
- Traffic: internet → `edge-caddy-1` (`/opt/edge`, TLS, imports `/opt/edge/sites/*.caddy`) → docker network `edge` → app containers.
- New app: its **own Compose project**, a site file `/opt/edge/sites/books.caddy`, domain **`books.appsforlife.online`** (Vitalii adds the DNS record).

**Measured on this VPS** (2026-12-06, synthetic voices):
- Whisper `small` int8 with the language forced: **~2.3 s** for a 5 s clip, **~8 s for a 34 s Ukrainian retelling**, one wrong word. That makes it usable.
- `large-v3-turbo` is unusable here.
- Piper: ~0.2–1 s per sentence.
- llama.cpp with Qwen3-4B Q4 (~3.5 GB RAM): ~40 tokens/s reading the prompt, ~6.5 tokens/s writing. Background use only.

**Other constraints:**
- No paid APIs or tokens. Free public APIs (Open Library) are fine.
- **Languages:** the UI is in **English**; book data and retellings are mostly **Ukrainian**; TTS for retellings is **Ukrainian**.
- **One user in this version, multi-user ready (decided).** Vitalii may later invite other people. That means:
  - Every user-owned record carries a `user_id`, and all queries are scoped by it.
  - Auth is built on a `users` table, not a single hard-coded password.
  - Settings, files (covers, notes, TTS cache, exports, backups of user data) are per user.
  - Jobs from different users share the worker queue fairly.
  - There is no sign-up, invite, or admin UI in v1: the first user is created by a CLI command, and adding others later is a small feature, not a rewrite.
  - Reachable from the internet, so login is required.
- iPhone Safari needs HTTPS for microphone access (already provided by the edge proxy).

## 4. Approaches considered

| | Approach | Trade-offs |
|---|---|---|
| **A (chosen)** | Small custom Python service (FastAPI) + own web front end, in its own Compose project | Simplest thing that does exactly this; full control over the look; the future Jarvis/ESP32 can call the same API. We write the UI ourselves. |
| B | Hermes Agent (Nous Research) as the base | LLM in the loop for every step: on this CPU that adds 5–10 s and risks filing a retelling under the wrong book. Heavier on RAM. Fits open-ended assistant agents later, not this. |
| C | iOS Shortcut → upload endpoint → Markdown files read in Obsidian | Least code, but book choice, recall, stats and the tracker would be clumsy or impossible; nothing carries over. |

Vitalii picked **A** and widened the scope from "retellings + book pages" to a full tracker.

## 5. Architecture

```
iPhone / Mac browser (installable web app, "Add to Home Screen")
        │ HTTPS
edge-caddy-1 ── books.appsforlife.online ──► books-web (FastAPI: UI + API)
                                              │  SQLite (data volume)
                                              │  audio temp files (deleted after transcription)
                                              │  TTS cache, cover images, export/*.md
                                              ├─► worker (same image): transcription, TTS, summaries, exports
                                              └─► books-llm (llama.cpp server, Qwen3-4B Q4) — summaries only
```

- **One app image (call):** the web process and a background worker run as two containers from the same image. Jobs are stored in a SQLite table, so no Redis is needed.
- **Whisper `small` (int8, language forced to `uk`) and Piper (`uk_UA-ukrainian_tts-medium`)** run inside the worker.
- **LLM (call):** a llama.cpp server container with Qwen3-4B-Instruct Q4_K_M, used only for book summaries, in the background.
  - It may be started on demand and stopped when idle, to free ~3.5 GB. That choice is left to the builder.
  - If RAM becomes a problem, the summaries feature degrades gracefully: the summary shows "not generated yet", and nothing else breaks.
- **Storage: SQLite is the source of truth (call, accepted direction).** Large blobs (covers, note images, the TTS cache) live as files on the data volume.
- **Markdown export (call):** after any change to a book, the worker writes `export/<book-slug>.md` (front matter + dated retellings + summary). It's for reading in Obsidian later (Syncthing to the Mac is a later step, not in this version).
- **Login (call):** an app-level login against the `users` table (username + password hash), with a long-lived session cookie (~90 days). The first user is created with a CLI command on the server.
  - *Why not Caddy basic auth:* iOS home-screen web apps handle basic auth badly (repeated prompts).
  - Rate-limit login attempts.
- **Deployment (call):** the same pattern as MealPlan: a GitHub repo with GitHub Actions building images to GHCR and deploying over SSH. Compose project `books` in `/opt/books`.
- **Backups (call):** a nightly systemd timer (03:30 UTC, after MealPlan's 03:00) runs SQLite `.backup` plus a tar of the data files into `/var/backups/books`, keeping 14 days.
  - Off-box copies are a later step; the builder should make it trivial to pull a backup to the Mac.

## 6. Data model

Field lists are indicative; naming is up to the builder. **Every table below except `users` carries `user_id`** (directly or through its parent), and every query is scoped to the logged-in user.

- **users:** id, username, display_name (used in the greeting), password_hash, created_at.
- **book:** id, user_id, title, author(s), translator(s), kind (`fiction` | `nonfiction`), series_id?, series_number?, total_pages?, total_minutes? (audiobook length), format (`paper` | `ebook` | `audio`, optional), isbn?, publisher?, cover_path?, language?, tags[], created_at.
- **series:** id, name.
- **read:** one pass through a book (a book can be read several times).
  - id, book_id, status (`reading` | `paused` | `finished` | `abandoned`), progress_unit (`pages` | `percent` | `minutes`; see 7.5), started_on?, finished_on?, rating (0.5–5, nullable; Bookmory's "0.0" = null), source (`app` | `bookmory`), imported_time_seconds? (Bookmory's total read time).
  - A book with **no read** is **Want to read**.
  - Several books can have a `reading` read at once.
- **session:** id, read_id, date (local date), progress_end? (in the read's progress_unit: page number, percent 0–100, or minutes listened), duration_seconds? (timer), retelling_text?, retelling_source (`voice` | `typed` | `imported`), created_at, updated_at.
  - A session may have pages only, a retelling only, or both.
  - "Progress in a session" = progress_end − the previous session's progress_end in the same read (the first session counts from 0, or from a starting value if the user sets one). It's converted to page-equivalents for statistics as described in 7.5.
- **note:** id, book_id, date, page?, text?, image_path? (Bookmory notes and photos; manual notes later).
- **summary:** book_id, text, generated_at, based_on_session_ids[], model, status. Shown as "auto-generated", with a regenerate button. The user may edit it, which marks it edited and stops auto-overwrite.
- **timer:** at most one active timer: read_id, started_at, paused_at?, accumulated_seconds. **Stored on the server,** so closing the app or locking the phone doesn't lose it.
- **settings** (per user, edited under Account → Preferences): retellings_enabled (see 7.3a), retelling_input_mode (`talk` | `write`, last used), retelling_language (default `uk`; sets the Whisper language and the Piper voice for that user), track_reading_time (bool, default **off**; imported Bookmory time is kept but only shown while it's on, see 7.4), yearly_goal_books (per year), timezone (Europe/Warsaw).
- **job:** id, type (`transcribe` | `tts` | `summary` | `export` | `cover`), payload, status, attempts, error, timestamps.

## 7. Behaviour

### 7.1 Books
- **Add book:**
  - Type a title or ISBN, and the app searches **Open Library** (call) to prefill author, pages and cover. The user confirms or edits.
  - Manual entry always works (Ukrainian editions are often missing from Open Library).
  - Fields: title, author, fiction/non-fiction, series + number (optional), total pages, cover.
- **Status changes:** "Start reading" (creates a read), Pause, Resume, Finish (asks for a 1–5 rating, optional), Abandon, and "Read again" (new read).
- **Library:** tabs Reading / Want to read / Finished / Paused & abandoned. Shows covers, progress %, finish-date estimate (when pace is known) and series badges.

### 7.2 Recording a retelling (the core flow)
1. **Record screen** (the lamp): lists the books currently `reading`. The **last-used book is pre-selected**; tapping another selects it.
   - A **Talk / Write** switch sits under the lamp (decided). **Talk** is steps 2–4. **Write** opens a text box in place of the lamp for typing or pasting the retelling, with the same progress field and Save.
   - The switch remembers the last choice per user.
2. **Hold the lamp to talk.** It glows while recording. Releasing stops. A second tap can switch to tap-to-start/tap-to-stop for long retellings (call). **No hard length limit**; expect 30 s – 5 min.
3. The audio is uploaded, and a **transcribe job** runs (Whisper `small`, language `uk`). The UI shows progress. ~8 s per 30 s of audio means a 5-minute retelling takes ~80 s, so the user can leave the screen and the result waits on the book page.
4. **Review:** the transcript appears, editable, plus the progress field (optional; "stopped at page ___" for page reads, see 7.5) and the timer's duration if one ran.
   - **Save** creates the session.
   - **Audio is deleted** after a successful transcription (call: kept until then; on failure it's kept so the job can retry).
5. **Typed/pasted retelling:** the same review form without recording. It's used for the non-fiction doc, old notes, or when talking isn't possible.
6. **Pages only:** "Log progress" saves a session with a page and no retelling.

After saving, if the book is fiction, a **summary job** is queued (debounced: at most one pending per book).

### 7.3 Rereading and listening
- **Book page:**
  - Header with cover, series, progress, pace and estimated finish.
  - The **book summary** (fiction; optional for non-fiction).
  - **Sessions newest first.** Each shows date, page range, duration if any, and retelling text, with **▶ listen** and **edit**.
  - Notes are shown in a tab or section.
- **▶ listen:** Piper Ukrainian voice reads the session's retelling. Audio is generated on first play by a TTS job and **cached** by text hash, so editing the text invalidates the cache. Long texts are synthesized in chunks, streaming or playing the first chunk as soon as it's ready.
- **"Yesterday" shortcut (call):** the home screen shows the most recent non-fiction session from yesterday (or the last reading day) with ▶ listen, which serves the "fix it in memory" use.
- **Summary:**
  - Generated by the LLM from the book's retellings, written in **Ukrainian** (call, matching the source text). It covers the whole book so far and is updated after new sessions.
  - Long inputs (imported books have up to ~7,600 words) are summarized in chunks, then combined (map-reduce). It's slow on CPU (minutes per long book) and runs in the background, low priority.
  - The ~67 imported books are queued after the import, newest first, and may take hours. That's acceptable.
  - **Every summary is labelled auto-generated.** Tests showed small models occasionally invent names or details.

### 7.3a Retellings on/off (decided)
Not everyone retells, so retellings are a **per-user preference: Account → Preferences → "Retellings"**. It's **on** for Vitalii and **off by default for new users**.

- **When off:**
  - No lamp, no Talk/Write, no retelling text fields, no ▶ listen, no summaries, no "yesterday" card, and no retelling statistics.
  - The centre tab becomes **Log progress**: book, progress field, and timer if enabled.
  - Book pages show sessions as progress entries only.
- **Toggling never deletes data.** Existing retellings reappear when it's switched back on.
- **No background work for a user with retellings off:** no summary jobs are queued.

### 7.4 Reading timer (optional)
- **Setting "Track reading time"** (Account → Preferences). When **off**: no timer UI anywhere, no time fields, and no time-based statistics. When **on**: the timer and the time statistics appear. Toggling never deletes data.
- **Timer flow:** on a reading book, **Start reading** → pause/resume → **Stop** opens the review form (page, optional retelling via the lamp). Saving stores duration_seconds on the session.
- **Time is never required** to save a session, even with the setting on.
- **Forgotten timer:** if a timer has been running more than 3 hours (call) when the app opens, prompt: "Timer running since 21:40. Save as 1h 20m / Edit time / Discard."
- **Imported Bookmory reading time** (per read, e.g. "7h 10m"; values under 1 minute are discarded as junk) is stored and only shown while the setting is on.
- **Speed (pages/hour)** is computed **only from sessions that have both a page range and a duration**, plus imported reads with both total pages and plausible time.
  - Plausibility bounds (call): 5–150 pages/hour. Anything outside is excluded, never shown.
  - Fewer than 3 qualifying sessions or reads → show "not enough timed sessions yet", not a number.

### 7.5 Progress units (pages, percent, time)
Vitalii always uses pages, but the app supports all three for other formats and future users.

- **Each read has a progress_unit.** The default comes from the book's format: paper/e-book → `pages`, audio → `minutes`. It can be changed when starting the read, or later.
- **The progress field adapts to the unit:**
  - "Stopped at page ___"
  - "Stopped at ___ %"
  - "Listened up to ___ h ___ m"
- **Conversion to page-equivalents for statistics:**
  - `pages`: as is.
  - `percent`: percent/100 × total_pages. If total_pages is unknown, the session counts for progress %, finish estimate and streaks, but not for page statistics.
  - `minutes`: minutes/total_minutes × total_pages when both are known. Otherwise the session counts for streaks, finish estimate (if total_minutes is known) and time stats, but not for page statistics.
- **Pace and finish estimate** are computed in the read's own unit ("finish ~Dec 14" works for all three).
- **Pages/hour** uses only `pages` reads. Audio reads never produce a reading speed.

### 7.6 Statistics (all 10 chosen)
Year selector (default: current year) and an "all time" view. A finished book counts in the month and year of its read's `finished_on`.

1. **Books finished per month:** bar chart, fiction (lavender) / non-fiction (teal) stacked.
2. **Pages per month and per day.**
   - From app sessions: actual page(-equivalent) deltas on their dates (see 7.5).
   - From imported reads: total_pages spread **evenly across started_on…finished_on** and marked as estimated.
   - Abandoned reads count only pages actually logged.
3. **Yearly goal:** a ring showing finished / goal, plus "ahead/behind schedule by N books" against a linear pace. The goal is set in settings; no goal → the ring shows the count only.
4. **Reading streak + calendar of reading days.** A reading day is a date with at least one app session. **Imported history never counts** for streaks or the calendar.
5. **Pace and finish-date estimate per current book:** pages/day over the last 14 days of that read's sessions → "finish ~Dec 14". Hidden when there's no total_pages or fewer than 2 sessions.
6. **Days per book and average book length:** days = finished_on − started_on + 1, for finished reads. Average pages over finished books in range.
7. **Fiction vs non-fiction split:** by books and by pages.
8. **Ratings:** distribution and best books of the year (top rated, ties by finish date).
9. **Series tracker:** each series with books read, current position, and "next book" (the lowest series number not yet finished, if known; or "next not in library yet").
10. **Retelling stats:** words retold per month, sessions with vs without retelling, books with no retelling. If the timer is on, also minutes of reading per month.

**Time-based stats** (hours per month, average session length, pages/hour) appear **only when the timer setting is on**.

## 8. Imports (one-time, re-runnable)

Run from the app's Settings → Import. The files are uploaded there, or put on the server; the builder decides. Sources currently sit in `~/Desktop/BookTracker/imports/` and `~/Downloads/Bookmory/`.

### 8.1 Bookmory (`Bookmory.csv`, `Notes (Bookmory).csv`, `notes/*.jpg`)
- **109 rows.** Columns: Title, Authors (may include translators, comma-separated), Translators, Publisher, Publication date, Language, ISBN, Book type, Total pages ("p. 416", "p. 1,485", one "100%" → null), Tags in use (#Fiction / #Nonfiction / genres), Read status, and "Reading log N" groups (period "M/D/YYYY ~ M/D/YYYY" or open-ended "M/D/YYYY ~ ", star rating, comment, read time).
- **Progress unit:** imported reads are `pages`. The one row with total pages "100%" (*Reminiscences of a Stock Operator*) gets total_pages null.
- **Status mapping:** "I've read it all!" → finished, "Reading" → reading, "Pause" → paused, "Gave up" → abandoned.
- **Each "Reading log N" becomes one read.** *Trading in the Zone* gets 2 reads.
- **Fiction/non-fiction from tags:** 53 fiction, 17 non-fiction. **39 untagged** → a suggested value (from title/author/genre tags/Open Library subjects), confirmed on the review screen.
- **Series:**
  - Parsed where written in titles, e.g. "(Mistborn, #2)" or "(Хроніки Буресвітла #1)".
  - Obvious groups are suggested, e.g. Foundation, Dune, A Court of Thorns and Roses, Crescent City, Harry Potter, Three-Body, Arc of a Scythe, Murderbot, Cowperwood (Dreiser).
  - All confirmed on the review screen.
- **Notes CSV:** 6 notes (5 with page photos, 1 quote) attached to their books as notes, with images copied to the data volume.
- **Covers:** fetched from Open Library by ISBN, then title+author. Missing covers fall back to a generated cover in the lamp palette (title on a coloured spine).

### 8.2 Fiction retellings (`imports/Books.docx`, from Google Docs)
- **Structure:**
  - A table of contents, then year headings (`Heading1`: "2024", "2025"), then one section per book with a `Heading1` of the form `“Title”, Author`, followed by body paragraphs.
  - Sections are separated by page breaks. Some pages hold several books, so **split on Book headings, not page breaks.**
  - Bold short paragraphs are sub-headings (e.g. "Частина Друга: Темний Ліс", "Інтерлюдії.") and are kept as sub-headings in the text.
  - **No dates inside.** ~67 books, ~130k words.
- **Each book's text becomes one session** with retelling_source `imported`, dated the matched read's finished_on (or started_on for a current read) and no page_end.
- **Matching to Bookmory books:**
  - Titles are often spelled differently or in another language (e.g. "Місто Півмісяця" ↔ "House of Earth and Blood", "Першому гравцю приготуватися" ↔ "Ready Player One", "Всі системи червоні" ↔ "All Systems Red", "Harry Potter…" variants).
  - Auto-match by normalized title/author similarity plus the year section. Anything not confident gets a suggested match to confirm.
- **Special cases:**
  - "Проблема трьох тіл … (трилогія)" is split at its "Частина Перша/Друга/Третя" lines into the three books.
  - Sections with essentially no text (Harry Potter 1–4 headings, one-line entries like *Гра Престолів*, *Життя у позику*) are skipped, with an option to import anyway.
- *Сліпобачення* (currently reading) gets its imported text as the first session. New sessions follow.

### 8.3 Review screen and re-runs
**Vitalii switches fully after the import (decided).** Bookmory and the Google Doc are not used afterwards, so there's no ongoing sync or merge.
- **One screen** lists everything needing a decision: fiction/non-fiction guesses, series groupings, doc↔book matches, skipped sections. Each has accept/change controls and an "accept all suggestions" shortcut.
- **Re-runnable, for fixing mistakes only:** imported records carry `source` and a stable import key (CSV row identity, doc heading). A re-run replaces imported records **except**:
  - **Any book that has app-created data attached is locked.** That means sessions, notes, status changes or edits made in the app, e.g. *Сліпобачення* and *Коротка історія економіки* once a session is logged on them. The re-run skips it entirely and lists it in a warning.
  - **App-created data is never deleted or modified by an import.**
- **Once the import is confirmed as final, re-import is disabled** (it can be re-enabled from settings).

## 9. Look: "Reading lamp"

Chosen from three mockups (shelf, reading lamp, notebook margins).

**Palette** (starting point; the builder may tune for contrast; check AA):

| Name | Hex | Use |
|---|---|---|
| Night indigo | #1B2238 | background |
| Panel | #1F2740 | raised surfaces |
| Paper moonlight | #F2E9D8 | main text |
| Muted lavender-grey | #B9B3C9 | secondary text |
| Lamp amber | #F0B44C | accent, goal ring, primary action, glow |
| Fiction lavender | #9C8FD9 | fiction in charts and badges |
| Non-fiction teal | #5FB3A6 | non-fiction in charts and badges |

**Signature element:** a warm lamp glow rising from the bottom of the screen. **The record button is the lamp**: it glows brighter while recording, and that's the one orchestrated motion moment. Keep other motion minimal and respect reduced motion.

**Type:** Newsreader (serif) for titles, headings and big numbers; Sora for UI text. Self-host the fonts (no Google Fonts at runtime).

**Layout:**
- **Phone-first:** bottom tab bar with Home, Record (centre, the lamp), Library, Stats/Settings.
- **On the Mac:** the same pages, centred column, max ~720 px; the stats page may use two columns.

**Home:** greeting from the user's display name ("Evening, Vitalii"), streak line, goal ring, three key numbers (pages, pace, days per book), books-per-month bars, then current books and the "yesterday" listen card.

**Charts** are custom SVG in the palette (no default chart-library look). Copy is plain, sentence case, active verbs ("Save retelling", "Start reading").

**Installable web app:** manifest, icons and theme colour, so it opens full-screen from the home screen. Visible keyboard focus. Usable at 375 px width.

## 10. Decided vs left to the builder

**Decided:** everything above not marked **(call)**. The calls are Claude's proposals and should be treated as the default unless Vitalii changes them during review.

**Left to the builder:**
- Front-end technology. The look must match section 9, recording must work in iOS Safari (MediaRecorder produces `audio/mp4`), and charts must be custom SVG.
- Exact API shape. Keep it a clean JSON API, since Jarvis/ESP32 may call it later.
- Job runner details, retry policy, and whether the LLM container is always on or started on demand.
- Text normalization and fuzzy matching method for the imports.
- Test strategy, CI layout, and migrations tooling.
- Exact file layout of the Markdown export.
