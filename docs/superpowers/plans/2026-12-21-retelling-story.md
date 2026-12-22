# Retelling Story View Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Story / Sessions switch to the book page. Story shows one read's retellings, oldest first, as plain text, with a picker between reads.

**Architecture:** A small pure module, `app/ui/story.py`, builds the story data from a book's reads and decides which view and read to show from the query string. `book_page` passes the result to `book.html`, which renders either the existing sessions section or the story. Everything is server-rendered with plain links.

**Tech Stack:** FastAPI, Jinja2, SQLAlchemy, pytest.

**Spec:** `docs/superpowers/specs/2026-12-21-booktracker-retelling-story-design.md`

## Global Constraints

- URL: `/books/{id}?view=story|sessions&read={read_id}`.
- Default view: **story** when the latest read's status is `finished`, otherwise **sessions**. Fall back to sessions when there is nothing to show.
- The switch and Story view appear only when `prefs.retellings_enabled` is on **and** at least one read has non-blank retelling text.
- The picker appears only when 2 or more reads have retellings. Labels show the start year (`2025`); reads sharing a year show month and year (`Mar 2025`). One read shows at a time, and the default is the newest read with retellings.
- Story order is oldest first (`progress.ordered`). Sessions with blank or whitespace-only retelling text are skipped. Typed line breaks are kept (`white-space: pre-line`).
- Story text carries `lang="{{ prefs.retelling_language }}"`.
- Keep the CSS light: the redesign will replace it.

## Review Focus

- `?read=abc` or `?view=xyz`: must not 422. Fall back to the defaults (Task 2 test).
- A `read` id from another book or another user: fall back to the default read, never show its text (Task 2 test).
- A read with no `started_on`: label from `finished_on`, then `created_at`, with no crash (Task 1 test).
- Retelling text containing `<b>`: shown escaped, not as HTML (Task 2 test).
- A read whose only retellings are whitespace: not listed in the picker, and on its own gives no switch (Task 1 test).

---

### Task 1: Story data and view choice

**Files:**
- Create: `app/ui/story.py`
- Test: `tests/test_story.py`

**Interfaces:**
- Produces:
  - `@dataclass class StoryRead: read: models.Read; label: str; paragraphs: list[str]`
  - `story_reads(reads: list[models.Read]) -> list[StoryRead]`: newest read first, only reads with at least one non-blank retelling; paragraphs are stripped texts, oldest session first.
  - `choose(story: list[StoryRead], latest: models.Read | None, view: str | None, read_id: str | None) -> tuple[str, StoryRead | None]`: returns `("sessions", None)` when `story` is empty; otherwise view = `view` if it is `"story"` or `"sessions"`, else `"story"` when `latest.status == "finished"`, else `"sessions"`. The chosen read is the one in `story` whose `read.id == int(read_id)`, else `story[0]`; a non-numeric `read_id` counts as missing.

- [ ] **Step 1: Write failing tests** in `tests/test_story.py`, using `make_book`, `make_read` and `make_session` with the `db` and `user` fixtures:
  - `test_paragraphs_oldest_first_and_blank_skipped`: sessions on 12-03 "C", 12-01 "A", 12-02 "  " → `paragraphs == ["A", "C"]`.
  - `test_reads_without_retellings_left_out`: a read with only whitespace and `None` texts is not in `story_reads`.
  - `test_newest_read_first_and_year_labels`: reads started 2023-05-01 and 2025-03-02, each with text → labels `["2025", "2023"]`.
  - `test_same_year_labels_get_month`: two reads started 2025-03-02 and 2025-11-10 → `["Nov 2025", "Mar 2025"]`.
  - `test_label_without_start_date`: `started_on=None, finished_on=date(2024,6,1)` → `"2024"`.
  - `test_choose_defaults`: finished latest → `"story"`; reading latest → `"sessions"`; empty story → `("sessions", None)` even with `view="story"`.
  - `test_choose_read_and_bad_params`: `read_id=str(older.id)` picks the older read; `"abc"`, `"999999"` and `None` pick `story[0]`; `view="xyz"` uses the default.
- [ ] **Step 2: Run** `pytest tests/test_story.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `app/ui/story.py` per Interfaces. The label date is `started_on or finished_on or created_at.date()`. Month names are English three-letter abbreviations (`%b`).
- [ ] **Step 4: Run** `pytest tests/test_story.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(story): build the retelling story and pick the view`.

### Task 2: Book page switch, picker and story

**Files:**
- Modify: `app/ui/books.py` (`book_page`, `_book_page`)
- Modify: `app/ui/templates/book.html`
- Modify: `app/static/css/app.css`
- Test: `tests/test_ui_library.py`

**Interfaces:**
- Consumes: `story_reads` and `choose` from Task 1.
- `book_page` gains query params `view: str | None = None, read: str | None = None` (strings, so bad values never 422) and passes them to `_book_page(..., view=None, read_id=None)`. When `prefs.retellings_enabled` is on, `_book_page` computes `story = story_reads(book.reads)`, otherwise `[]`, then `view, chosen = choose(story, summary["read"], view, read_id)`, and passes `story`, `view` and `chosen` to the template. The POST handlers that re-render `_book_page` keep the defaults.
- Template: when `story` is non-empty, show a `nav.view-switch` with two links, "Story" (`?view=story`, keeping `&read=` when chosen) and "Sessions" (`?view=sessions`). The current one has `aria-current="page"`. If `view == "story"`: when `story|length > 1`, show `nav.read-picker` with one link per read (`?view=story&read={id}`, the chosen one `aria-current="page"`, link text = label), then `<article class="story" lang="{{ prefs.retelling_language }}">` with `<p>` per paragraph. Otherwise show the existing sessions section unchanged. The notes section stays below both.
- CSS: `.view-switch` and `.read-picker` reuse the `.mode-switch` pill look (a shared selector is fine). `.story p` uses the `.retelling` font, `white-space: pre-line`, `max-width: 65ch`, and a bottom margin of about 1em.

- [ ] **Step 1: Write failing tests** in `tests/test_ui_library.py`:
  - `test_finished_book_opens_on_story`: finished read, sessions 12-01 "Перше" and 12-02 "Друге" → html has `class="story"`, "Перше" appears before "Друге", and `Edit` links for sessions are absent (`"/sessions/" not in html`).
  - `test_reading_book_opens_on_sessions_with_switch`: reading read with text → `"/sessions/"` in html and `"?view=story"` in html; `?view=story` shows `class="story"`.
  - `test_no_switch_without_retellings_or_when_off`: a finished read with no texts → `"view-switch" not in html`; a finished read with text after `PATCH /api/v1/preferences {"retellings_enabled": false}` → `"view-switch" not in html` and the text is not shown.
  - `test_read_picker_shows_one_read`: two finished reads (2023 "Old", 2025 "New") → default shows "New" not "Old", with `read-picker` present; `?view=story&read={old.id}` shows "Old" not "New".
  - `test_story_bad_params_and_foreign_read`: `?view=xyz&read=abc` → 200; `read=` the id of another book's read (with text "Чужий") → 200 and "Чужий" not in html.
  - `test_story_escapes_html`: text `"<b>bold</b>"` → `"&lt;b&gt;bold&lt;/b&gt;"` in html.
- [ ] **Step 2: Run** `pytest tests/test_ui_library.py -v -k "story or switch or picker"`. Expected: FAIL.
- [ ] **Step 3: Implement** the route, template and CSS per Interfaces.
- [ ] **Step 4: Run** `pytest -q`. Expected: everything passes, including the existing book-page tests.
- [ ] **Step 5: Check it in the browser**: start the `.claude/launch.json` dev server and open a finished demo book. Story shows, the switch works, and the picker works with two reads.
- [ ] **Step 6: Commit** `feat(book): Story view with read picker on the book page`.
