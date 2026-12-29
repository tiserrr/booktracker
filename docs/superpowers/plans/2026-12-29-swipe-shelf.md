# Swipeable shelf Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [x]`) syntax.

**Goal:** Readable names on a page-proportional, swipeable home shelf, and month numbers that sit with the month.
**Architecture:** Server-drawn SVG in `app/ui/pictures.py`; the existing scroll container and script stay.
**Tech Stack:** Python, Jinja, CSS, pytest.
**Spec:** docs/superpowers/specs/2026-12-29-booktracker-swipe-shelf-design.md

## Global Constraints
0.1 px a page at least; 15 px minimum spine; 60 px average at most; 8.5 px minimum type; 62 px gap when scrolling.

## Review Focus
- One huge book (3 000 pages): wide in proportion, no crash.
- A very long name, with or without spaces: cut inside the book.
- A goal far above the books read: names still readable.
- Reading that began mid-month: average counted from that day.
- Only backfilled days: no month average without day numbers.

### Task 1: Shelf
**Files:** `app/ui/pictures.py`, `tests/test_pictures.py`, `tests/test_ui_stats.py`
**Interfaces:** `_spine_widths(pages, room) -> list[float]`; `_spine_title(title, w, h) -> (lines, size, height)`;
`shelf(books, goal, width)` unchanged.
- [x] Tests for proportion, minimum, names, height, gap, extremes; see them fail; implement; see them pass.

### Task 2: Month
**Files:** `app/domain/stats.py`, `app/domain/insights.py`, `app/ui/stats_pages.py`, `home.html`, `app.css`, tests
**Interfaces:** `stats.month_pages_per_day_avg(d, today) -> float | None`;
`insights.pages_a_day_this_month(d, today) -> float | None` (None under one page).
- [x] Tests for the average and captions; see them fail; implement; see them pass.

### Task 3: Check
- [x] Whole suite in parallel parts, linter, and Home at 320, 390 and 1280 px.
