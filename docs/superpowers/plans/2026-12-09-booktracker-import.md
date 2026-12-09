# BookTracker One-time Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Load Vitalii's Bookmory history and Google Doc retellings into his live account, after he confirms every guess on a one-off review page.

**Architecture:**
- **On the Mac,** scripts in `scripts/importer/` (outside the app package) parse the files into a *proposal*. A tiny local server shows a review page that writes `decisions.json`. A bundler combines both into a checked *bundle*.
- **In the app,** one domain module plus a CLI command load the bundle inside the server container. A small app change shows note photos.

**Tech Stack:** Python 3.12, stdlib `csv` / `http.server`, `python-docx` (dev-only dependency), SQLAlchemy, existing `app.domain.openlibrary` for covers.

**Spec:** `docs/superpowers/specs/2026-12-09-booktracker-import-design.md` (approved 2026-12-09). It keeps the data rules of §8 in `docs/superpowers/specs/2026-12-08-booktracker-design.md`; executors read §8 too.

## Global Constraints

- **Where things live:**
  - Work files (proposal, decisions, bundle) live in `imports/work/`. `imports/` is git-ignored.
  - Private text never goes into the repo, test fixtures, logs or CLI output. Tests use synthetic data. Real-file checks are `@pytest.mark.realdata`, skipped when the file is absent and deselected by default.
- **Sources:** Bookmory books get `source="bookmory"` (books, reads, notes). Doc retellings get `source="gdoc"` on the session, with `retelling_source="imported"`.
- **`import_key`:**
  - book: `bm:<csv row number>`
  - read: `bm:<row>:<log n>`
  - note: `bmn:<notes row>`
  - retelling session: `gd:<doc heading index>` (plus `:<part>` for Three-Body parts)
- **§8.1 mapping:**
  - Status: "I've read it all!" → finished, "Reading" → reading, "Pause" → paused, "Gave up" → abandoned.
  - Total pages: "p. 1,485" → 1485, "100%" → None.
  - Rating: "0.0" → None.
  - Read time under 60 s → None.
  - `progress_unit="pages"` for every imported read.
- **Format comes from "Book type" only:** Paperback and Pocket book → `paper`, E-book → `ebook`. `#Audiobook` and the other genre tags are ignored for format (Vitalii, 2026-12-09).
- **Kind** comes from `#Fiction` / `#Nonfiction`. Untagged books get a guess that Vitalii confirms.
- **Retelling session:** one per matched book, dated the read's `finished_on` (or `started_on` for a current read), with `progress_end` None. Bold short paragraphs stay as their own lines; paragraphs are separated by a blank line.
- **Near-empty Doc sections** (under 40 words) are proposed as skip.
- **Three-Body:** "Проблема трьох тіл … (трилогія)" is split at its "Частина Перша/Друга/Третя" lines.
- **Loader:**
  - It never modifies or deletes `source="app"` rows.
  - With `--replace` it removes only `bookmory` / `gdoc` rows of that user, except locked books.
  - A **clash** (a bundle book with the same normalised title + first author as a `source="app"` book) stops the load before any write.
  - It prints counts only. After `import_final`, it needs `--force`.
- **Backups:** files are named `books-YYYYMMDD-HHMM.db` / `files-YYYYMMDD-HHMM.tar.gz`, with 14-day cleanup. The archive holds `covers/` and `notes/`.
- **Covers and note photos:**
  - Covers: Open Library by ISBN (`https://covers.openlibrary.org/b/isbn/<isbn>-L.jpg?default=false`), then the first `search_openlibrary(title + " " + first author)` candidate with a cover. Otherwise none (the app's existing cover placeholder shows).
  - Note photos: `data_dir/notes/<user_id>/<32-hex>.jpg`, served only to their owner.

## Review Focus

1. **A Doc heading with typographic quotes and odd spacing** (`“Title” , Author`, `«Title», Author`, a missing author). It must still become one section with the right title and author, never merged into the previous book (Task 3 test).
2. **A Bookmory row with commas, quotes and newlines inside fields** (comments, multi-author "A, B (Translator)"). It must parse into exactly one book, with the authors split and the translator dropped from authors (Task 2 test).
3. **A Doc retelling matched to a book with no finished date** ("Reading" or "Pause"). The session gets `started_on`. If both dates are missing, the bundle check refuses it, rather than inventing a date (Task 6 test).
4. **Re-running `--replace` after he logged a session on an imported book.** That book, its reads and its sessions survive untouched and are named in the warnings; the other imported books are replaced (Task 7 test).
5. **Stats right after the import:**
   - Imported books don't create streak days or calendar days.
   - Estimated pages appear for finished imported reads.
   - Imported retellings count toward words per month in their finish month.

   (Task 7 test, against `app.domain.stats`.)

---

### Task 1: Show note photos; time-stamped backups

**Files:**
- Create: `app/api/note_images.py` (route `GET /note-images/{user_id}/{name}`, a copy of the `covers.py` rules)
- Modify:
  - `app/main.py`: include the router
  - `app/ui/templates/book.html`: in the notes list, `<img class="note-photo" src="/note-images/…" alt="Note photo" loading="lazy">` when `image_path` is set
  - `app/static/css/app.css`: `.note-photo { max-width: 100%; border-radius: 10px; margin-top: 8px; }`
  - `deploy/backup.sh`: stamp `+%Y%m%d-%H%M`; archive `covers` and `notes` into `files-<stamp>.tar.gz`; cleanup matches `books-*.db` and `files-*.tar.gz` (and still old `covers-*.tar.gz`)
  - `docs/deploy.md`: the backup file names
- Test: `tests/test_note_images.py`

**Interfaces:**
- Produces: `note_image_url(note: models.Note) -> str | None`, a helper in `app/ui/format.py` registered in `FILTERS`. It returns `/note-images/<user_id>/<name>` for `image_path` `notes/<user_id>/<name>`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_owner_gets_photo(auth_client, db, user, settings): ...      # write data_dir/notes/<uid>/<hex>.jpg, note row → 200, image/jpeg
def test_other_user_404(other_client, db, user, settings): ...
def test_bad_name_404(auth_client, user): ...                        # "../x.jpg", "abc.jpg" → 404
def test_book_page_shows_photo(auth_client, db, user, settings): ... # book page HTML contains the img src
def test_backup_script_names(): ...                                  # backup.sh text has '+%Y%m%d-%H%M', 'notes', "files-"
```

- [ ] **Step 2: Run** `pytest tests/test_note_images.py -v` → expect FAIL.
- [ ] **Step 3: Implement** as described in Files.
- [ ] **Step 4: Run** `pytest -q -m "not docker"` and `shellcheck deploy/backup.sh` → expect PASS and clean.
- [ ] **Step 5: Commit.** `feat: note photos on the book page; time-stamped backups incl. notes`

### Task 2: Bookmory parser

**Files:**
- Create:
  - `scripts/importer/__init__.py`
  - `scripts/importer/model.py`: dataclasses
  - `scripts/importer/bookmory.py`
- Modify:
  - `pyproject.toml`: dev extra adds `python-docx>=1.1`
  - `[tool.pytest.ini_options]`: add marker `realdata` and `-m "not docker and not realdata"`
- Test: `tests/importer/test_bookmory.py`. The fixture CSV is written inside the test from synthetic rows that use the real header.

**Interfaces:**
- Produces, in `scripts/importer/model.py`:
  - `@dataclass BmRead(log: int, status: str, started_on: date | None, finished_on: date | None, rating: float | None, time_seconds: int | None, comment: str | None)`
  - `@dataclass BmBook(row: int, title: str, authors: list[str], translators: list[str], publisher: str | None, language: str | None, isbn: str | None, format: str | None, total_pages: int | None, tags: list[str], kind: str | None, reads: list[BmRead])`
  - `@dataclass BmNote(row: int, book_row: int | None, title: str, date: date, page: int | None, text: str | None, image_file: str | None)`
- Produces, in `scripts/importer/bookmory.py`:
  - `parse_books(path: Path) -> list[BmBook]`
  - `parse_notes(path: Path, books: list[BmBook]) -> list[BmNote]`. Notes link to books by exact title.

**Rules (beyond Global Constraints):**
- Read period: `"M/D/YYYY ~ M/D/YYYY"` or open-ended `"M/D/YYYY ~ "`.
- A row's status applies to its **last** log; earlier logs are `finished`.
- Read time: `"7h 10m"` / `"45m"` / `"30s"` → seconds.
- `kind`: `#Fiction` → fiction, `#Nonfiction` → nonfiction, else None.
- Authors: split on `,`, strip; anything also listed in Translators goes to `translators`.

- [ ] **Step 1: Write the failing tests**

```python
def test_status_and_pages_mapping(tmp_path): ...       # "p. 1,485" → 1485; "100%" → None; statuses mapped
def test_two_logs_make_two_reads(tmp_path): ...        # earlier log finished, last log gets row status
def test_open_ended_period(tmp_path): ...              # started_on set, finished_on None
def test_rating_zero_is_none_and_short_time_dropped(tmp_path): ...
def test_quoted_fields_and_translators(tmp_path): ...  # Review Focus 2
def test_format_from_book_type_only(tmp_path): ...     # "#Audiobook" tag + Paperback → "paper"
def test_notes_link_by_title(tmp_path): ...
@pytest.mark.realdata
def test_real_export_counts(): ...                     # 109 books; kinds 53/17/39 None; "Trading in the Zone" 2 reads; Reminiscences pages None; 6 notes
```

- [ ] **Step 2: Run** `pytest tests/importer -q` → expect FAIL.
- [ ] **Step 3: Implement.** **Step 4: Run** `pytest tests/importer -q` and `pytest -m realdata tests/importer -q` → expect PASS.
- [ ] **Step 5: Commit.** `feat(import): Bookmory parser`

### Task 3: Google Doc parser

**Files:**
- Create: `scripts/importer/gdoc.py`
- Test: `tests/importer/test_gdoc.py`. The docx is built in the test with `python-docx`.

**Interfaces:**
- Produces:
  - `@dataclass DocSection(index: int, year: str | None, title: str, author: str | None, text: str, words: int, part: int | None = None)`, in `model.py`
  - `parse_doc(path: Path) -> list[DocSection]`, in `gdoc.py`

**Rules:**
- `Heading 1` with a 4-digit text sets `year`.
- Any other `Heading 1` starts a book. Parse `“Title”, Author` (also `"…"`, `«…»`, and a missing author).
- Skip everything before the first year heading (the table of contents).
- Body paragraphs are joined with `\n\n`. Empty paragraphs are dropped.
- `words` = whitespace token count.
- The Three-Body section (title contains `трилогія`) is split at paragraphs starting with `Частина Перша` / `Частина Друга` / `Частина Третя` into 3 sections with `part` 1–3. The text before the first part goes to part 1.

- [ ] **Step 1: Write the failing tests**

```python
def test_split_on_book_headings_not_page_breaks(tmp_path): ...  # two books on one "page" → 2 sections
def test_heading_variants(tmp_path): ...                         # Review Focus 1
def test_year_and_toc_skipped(tmp_path): ...
def test_bold_subheading_kept_as_own_paragraph(tmp_path): ...
def test_trilogy_split(tmp_path): ...
@pytest.mark.realdata
def test_real_doc_counts(): ...                                  # 72 headings before split → 74 sections; total words within 110k–125k
```

- [ ] **Step 2: Run** → expect FAIL. **Step 3: Implement.** **Step 4: Run** → expect PASS.
- [ ] **Step 5: Commit.** `feat(import): Google Doc parser`

### Task 4: Proposal (guesses and matching)

**Files:**
- Create:
  - `scripts/importer/propose.py`
  - `scripts/importer/text.py`: normalisation and transliteration
- Test: `tests/importer/test_propose.py`

**Interfaces:**
- Produces, in `text.py`:
  - `norm(s: str) -> str`: lowercase, NFKC, strip quotes and punctuation, collapse spaces.
  - `translit(s: str) -> str`: Ukrainian Cyrillic to Latin.
  - `similarity(a: str, b: str) -> float`: `difflib.SequenceMatcher` on `translit(norm())`.
- Produces, in `propose.py`:
  - `build_proposal(books, notes, sections) -> dict`. The result is JSON-ready, with keys:
    - `books`: each with `row`, its data, `kind_guess {value, confidence, reason}` and `series_guess {name, number, confidence} | null`
    - `notes`
    - `sections`: each with `index`, `part`, `title`, `author`, `year`, `words`, `preview` (first 300 characters), `match {book_row, confidence, alternatives: [book_row×3]}`, and `skip` (bool, proposed)
    - `stats`: book, read, note and section counts and words.
  - The full text stays in `sections_text: {key: text}` inside the same file and is never rendered except as a preview.

**Rules:**
- **Kind guess** for untagged books:
  - genre tags `#Fantasy #ScienceFiction #SciFi #Romance #Thriller #Mystery #Novels #Classics #Horror #Dystopia` → fiction (0.8);
  - `#Business #Psychology #Economics #History #Finance #Trading #SelfHelp #Science #Biography #Philosophy #Productivity` → nonfiction (0.8);
  - otherwise fiction (0.4).
- **Series:** from title patterns `\((?P<name>[^()#]+?),?\s*#(?P<n>[\d.]+)\)` (0.9). Plus fixed groups (0.6), matched on norm(title) or author:
  - Foundation
  - Dune
  - A Court of Thorns and Roses
  - Crescent City
  - Harry Potter
  - Three-Body (Задача трьох тіл / Проблема трьох тіл)
  - Arc of a Scythe
  - Murderbot
  - Cowperwood (Dreiser)
- **Match** = max over books of `0.7 × similarity(title) + 0.3 × similarity(author surname)`, with a +0.05 bonus when the year section equals a read's finish year.
  - Confident when ≥ 0.85 and ahead of the second best by ≥ 0.1.
  - Otherwise unconfident, with the top 3 as alternatives.
  - A section with `words < 40` gets `skip: true`.
- `CLI: python -m scripts.importer.propose --bookmory ~/Downloads/Bookmory --doc imports/Books.docx --out imports/work/proposal.json`. It prints counts only.

- [ ] **Step 1: Write the failing tests**

```python
def test_translit_and_norm(): ...                  # norm("«Дюна», ") == "дюна"; translit("Дюна") == "diuna" (or the chosen table, asserted)
def test_exact_cyrillic_match_confident(): ...
def test_cross_language_match_unconfident_with_alternatives(): ...  # "Місто Півмісяця" vs "House of Earth and Blood" → not confident; true book in alternatives only if the author matches
def test_short_section_proposed_skip(): ...
def test_series_from_title_pattern(): ...          # "The Well of Ascension (Mistborn, #2)" → Mistborn 2
def test_kind_guess_from_genre_tags(): ...
```

- [ ] **Step 2: Run** → expect FAIL. **Step 3: Implement.** **Step 4: Run** → expect PASS.
- [ ] **Step 5: Commit.** `feat(import): proposal with guesses and matching`

### Task 5: Review page

**Files:**
- Create:
  - `scripts/importer/review.py`: `http.server` on `127.0.0.1:8766`
  - `scripts/importer/review.html`
  - `scripts/importer/review.js`
- Test: `tests/importer/test_review.py`

**Interfaces:**
- Produces:
  - `decisions.json` shape: `{"kind": {row: "fiction"|"nonfiction"}, "series": {row: {"name": str|null, "number": float|null}}, "match": {section_key: book_row|null}, "skip": {section_key: bool}}`
  - `section_key` = `"<index>"` or `"<index>.<part>"`
  - `apply_defaults(proposal: dict, decisions: dict) -> dict`, in `review.py`. It returns the full decision set with each missing item taken from the proposal's guess, so "accept all" = save an empty decisions file.

**Routes (stdlib handler):**
- `GET /` → page
- `GET /proposal` → the proposal **without** `sections_text`
- `GET /decisions` → current decisions
- `POST /decisions` (JSON) → writes `imports/work/decisions.json` atomically

The server binds 127.0.0.1 only and rejects a POST whose `Origin` isn't `http://127.0.0.1:8766`.

**Page:**
- Top: a summary of counts, and retelling words per year by each matched read's finish date.
- Sections, in this order:
  1. "Retellings to check": unconfident matches, with the preview, a select of all books (alternatives first) and a Skip toggle;
  2. "Skipped sections" (Import anyway);
  3. "Fiction or non-fiction?" for untagged books;
  4. "Series".
- Confident items sit in a collapsed "Looks right (N)" list, still changeable.
- An **Accept all remaining** button.
- Saves on every change (debounced) and shows "Saved".
- Lamp palette and fonts are copied from the app's CSS variables.

- [ ] **Step 1: Write the failing tests**

```python
def test_apply_defaults_fills_from_guesses(): ...
def test_proposal_endpoint_has_no_full_text(tmp_path): ...  # start server on a free port in a thread; GET /proposal has no "sections_text"
def test_post_requires_origin(tmp_path): ...
def test_post_writes_decisions(tmp_path): ...
```

- [ ] **Step 2: Run** → expect FAIL. **Step 3: Implement.** **Step 4: Run** → expect PASS.
- [ ] **Step 5: Check in the browser.** Run it on a synthetic proposal: the page shows the sections, a change saves, and a reload keeps it. Take a screenshot at mobile and desktop width.
- [ ] **Step 6: Commit.** `feat(import): local review page`

### Task 6: Bundle with checks

**Files:**
- Create: `scripts/importer/bundle.py`
- Test: `tests/importer/test_bundle.py`

**Interfaces:**
- Produces: `make_bundle(proposal: dict, decisions: dict, notes_dir: Path, out_dir: Path) -> dict`. It writes `out_dir/bundle.json` and `out_dir/notes/<file>`, and returns the stats.
- Raises `BundleError` with the list of problems.
- `bundle.json` holds:
  - `version: 1`
  - `books`: each with all fields, `import_key`, kind, series, and `reads` (each with `import_key`)
  - `notes`: each with `import_key`, `book_key`, date, page, text, `image`
  - `retellings`: each with `import_key`, `book_key`, `read_key`, `date`, `text`
- CLI: `python -m scripts.importer.bundle --out imports/work/bundle` (prints counts and checks).

**Checks:**
- Every section is matched to exactly one book or skipped.
- No book gets two retellings unless they are Three-Body parts on different books.
- No duplicate `import_key`.
- Every retelling has a date: finish date, else start date, else an error naming the section index (Review Focus 3).
- Total retelling words = proposal words − skipped words.
- Every kind is set.

- [ ] **Step 1: Write the failing tests**

```python
def test_bundle_ok(tmp_path): ...
def test_unresolved_section_fails(tmp_path): ...
def test_two_sections_one_book_fails(tmp_path): ...
def test_reading_book_uses_started_on(tmp_path): ...
def test_no_dates_fails_with_section(tmp_path): ...
def test_word_total_check(tmp_path): ...
```

- [ ] **Step 2: Run** → expect FAIL. **Step 3: Implement.** **Step 4: Run** → expect PASS.
- [ ] **Step 5: Commit.** `feat(import): checked bundle`

### Task 7: Loader in the app

**Files:**
- Create: `app/domain/importer.py`
- Modify:
  - `app/cli.py`: `import-bundle USERNAME PATH [--replace] [--force] [--no-covers]` and `import-finalize USERNAME`
  - `docs/deploy.md`: an "Import" section with the exact copy, load and delete commands
- Test: `tests/test_importer_load.py`

**Interfaces:**
- Consumes: bundle format (Task 6); `download_cover`, `search_openlibrary`, `default_client` from `app.domain.openlibrary`; `log_event` from `app.domain.activity`.
- Produces:
  - `load_bundle(db, user, bundle_dir: Path, data_dir: Path, client, replace: bool, force: bool, covers: bool = True) -> LoadReport`
  - `@dataclass LoadReport(books: int, reads: int, notes: int, retellings: int, covers: int, locked: list[int], warnings: list[str])`
  - Raises `ImportBlocked(reason: str, clashes: list[str])` for: a clash, already-imported data without `--replace`, or a final import without `--force`.
  - `locked_book_ids(db, user) -> set[int]`: imported books that have any `source="app"` read, session or note, or `updated_at > created_at + 1 minute`.

**Behaviour:**
- One transaction.
- Series are found or created by name per user.
- Note photos are copied with new hex names.
- Covers are fetched after the commit, each in its own small commit. A cover failure is a warning, not an error.
- Every run writes the activity event `import_loaded` (detail = counts). `import-finalize` writes `import_final`.

- [ ] **Step 1: Write the failing tests**

```python
def test_load_creates_everything(db, user, tmp_path): ...       # counts, sources, import_keys, retelling_source "imported", progress_unit pages
def test_clash_blocks_before_write(db, user, tmp_path): ...     # app book "Dune"/"Frank Herbert" + bundle Dune → ImportBlocked, nothing written
def test_second_load_needs_replace(db, user, tmp_path): ...
def test_replace_keeps_locked_and_app_data(db, user, tmp_path): ...  # Review Focus 4
def test_final_needs_force(db, user, tmp_path): ...
def test_note_photo_copied_and_served_path(db, user, tmp_path): ...
def test_cover_failure_is_warning(db, user, tmp_path): ...      # fake client returning 500
def test_stats_after_import(db, user, tmp_path): ...            # Review Focus 5
def test_cli_prints_counts_only(...): ...                       # stdout has no title from the bundle
```

- [ ] **Step 2: Run** → expect FAIL. **Step 3: Implement.** **Step 4: Run** `pytest -q -m "not docker"` and `ruff check app tests scripts` → expect PASS.
- [ ] **Step 5: Commit.** `feat(import): bundle loader and CLI`

### Task 8: Final review, then the real import (with Vitalii)

- [ ] Run the whole suite (including `-m docker`) and do the final branch review as the execution skill describes. Fix the findings.
- [ ] **Stop, and ask Vitalii before deploying.** Then push to `main` (deploys the loader, photo display and backup change).
- [ ] Run `propose` on the real files. Start `review.py` and open it in the browser pane for Vitalii. **Wait until he says he's done.**
- [ ] Run `bundle` and show him its counts and checks.
- [ ] On the server, as `ubuntu`:
  1. `sudo systemctl start books-backup.service` and confirm the new time-stamped files exist.
  2. Copy the bundle with `scp` to `/tmp`, then `sudo install -o deploy -g deploy -m 600` into `/opt/books/import/`.
  3. `docker compose cp` it into the container and run `import-bundle vitaliis …`.
  4. Delete the bundle from `/opt/books/import/` and from the container.
- [ ] Check books, MealPlan and Vitalii's Library and Stats in the browser. Report the counts. Re-run with `--replace` if he spots mistakes. Run `import-finalize` only when he says it's final.
