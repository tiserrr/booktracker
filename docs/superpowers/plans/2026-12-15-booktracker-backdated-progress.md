# Backdated Progress and Finish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Log progress and finish books on the day it happened, with Finish adding the final reading log.

**Architecture:** Finish rules live in a new `app/domain/finish.py`. Both forms share one template partial and one
parser for the "When" choice. No schema change.

**Tech Stack:** FastAPI, SQLAlchemy, Jinja, plain CSS, pytest.

**Spec:** docs/superpowers/specs/2026-12-15-booktracker-backdated-progress-design.md

## Global Constraints
- "Today" is the user's local date (`user_today(prefs)`). Pages work without JavaScript.
- A form with no `when` field (a page opened before the update) means today.

## Review Focus
- Changing a finish date set moments ago to yesterday: the final log moves too (Task 2).
- Finishing a book whose latest log is after the chosen date: clear message, nothing saved (Task 2).
- "Another date" with no date: asks for one, keeps what was typed (Task 1).
- Audiobook and percent reads end at their own unit's total (Task 2).
- Old-page form without `when`: still saves as today (Task 1).

### Task 1: "When" on saving progress
**Files:** create `app/ui/when.py`, `app/ui/templates/partials/when_field.html`; modify `app/ui/record.py`,
`record.html`, `app.css`; test `tests/test_backdating.py`.
**Produces:** `parse_when(form, today: date) -> date` raising `WhenError(ValueError)`; form fields `when`
(`today|yesterday|other`) and `on` (ISO date).
- [ ] Tests: yesterday, another date, missing `when`, future and empty dates (422, nothing saved), timer rule
- [ ] Run, see them fail; implement; run, see them pass; commit

### Task 2: Finish rules
**Files:** create `app/domain/finish.py`; modify `app/api/books.py`; test `tests/test_backdating.py`.
**Produces:** `finish_read(db, user, read_id, on, today, rating=None, last=None) -> Read`,
`change_finish_date(db, user, read_id, on, today, last=None) -> Read`, `needs_last(read) -> bool`,
`FinishError(ValueError)`.
- [ ] Tests: each rule in spec goals 2-5 and the builder's calls
- [ ] Run, see them fail; implement; run, see them pass; commit

### Task 3: Finish and Change on the book page
**Files:** modify `app/ui/books.py`, `book.html`, `app.css`; test `tests/test_backdating.py`.
**Consumes:** Tasks 1 and 2. Route `POST /reads/{read_id}/finish-date`, declared before `/reads/{read_id}/{action}`.
- [ ] Tests: finish yesterday, errors re-render the page as 422 with the form open, last-page field, Change
- [ ] Run, see them fail; implement; run the whole suite; check both screens in the browser; commit
