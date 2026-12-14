# BookTracker: Google Books covers, already-started books, quick start

Date: 2026-12-14 · Size: small change (three related pieces)

## Why
- Open Library has few Ukrainian books and many books with no cover. Searching Google Books as well gets
  covers for more books, Ukrainian ones especially.
- Books often get added partway through reading. History, streaks and stats should look as if they had been
  logged from the start.
- Starting a book from Want to read takes too many taps.

## Goals
1. **Search with Google Books (new books).** The Add book search asks Open Library and Google Books at the
   same time and shows one list. Duplicates are merged by ISBN. When both have a cover for the same book,
   Open Library's is kept (Google's are often small). If Google is slow (5 s timeout), errors or is over
   quota, only the Open Library results show. There is an optional `GOOGLE_BOOKS_API_KEY` setting. Covers are
   still downloaded and stored on the server, and the allowed cover hosts and CSP `img-src` gain Google's image hosts.
2. **Cover script for existing books.** A one-time CLI command (`app/cli.py`). For each book with no
   `cover_path`, it searches by ISBN first, then by title and author. It saves a cover only on a clear match:
   the ISBN matches, or the title matches after normalising and the author's surname matches. It prints a
   summary and the list of books it skipped. `--dry-run` reports without saving. Running it again is safe,
   because books that already have a cover are skipped.
3. **Already started.** The Add book form gets an "I've already started this book" checkbox, which shows
   "Started on" and "Current page" (percent or minutes when that is the read's unit). Saving creates a reading
   read with `started_on` set and backfilled sessions, one for each day from the start date to yesterday
   (today not included). Each session's `progress_end` is the running total, rounded:
   `round(page * i / n)` for i = 1..n, so the last one equals the current page exactly. A start date of today
   creates one session today. A future start date, or a page of 0 or less, is rejected with a form error.
   Backfilled sessions use `source="backfill"`. They count toward streaks and stats like any other session.
4. **Quick start.** The Want to read list gets a "Start" button on each book. It opens a small start form:
   "Start today" (as now), or "I've already started" with a date and page, which runs the same backfill as
   (3). The book page's "Start reading" uses the same form.

## Non-goals
- No "Find cover" button on the Edit book page.
- Duplicate detection when adding a book.
- Backfill for "Read again" (re-reads start today as now).

## Approaches considered
- Google Books as the only source: rejected, because Open Library has better covers for English books.
- Google Books only when Open Library finds nothing: rejected, because Open Library often finds the book but
  has no cover for it.
- **Chosen:** query both and merge.

## Left to the builder
- Google's cover URL size (zoom level / https rewrite). Use the largest image that reliably exists.
- Exact layout of the start form, in the existing Reading-lamp style.
