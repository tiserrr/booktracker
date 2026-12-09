# BookTracker — one-time import of Vitalii's history

Date: 2026-12-09. Status: draft for Vitalii's approval.
Builds on: `2026-12-08-booktracker-design.md` §8, which keeps all of its data rules (parsing, mapping, matching,
special cases). This document changes **how** the import is run.

## Why

Vitalii's live account (books.appsforlife.online, user `vitaliis`, retellings on) is empty. His reading history is
in two places:
- the Bookmory export (`~/Downloads/Bookmory/`: `Bookmory.csv`, 109 books; `Notes (Bookmory).csv`; `notes/*.jpg`);
- the Google Doc of fiction retellings (`imports/Books.docx`, 72 book headings, ~117k words of text, Ukrainian;
  year headings exist only for 2024 and 2025, so books finished in 2026 sit under 2025. The year is a weak
  matching signal, and per-year totals use each read's finish date).

After the import he uses only BookTracker.

## What changed since §8

- *(Builder check, my call)* **Note photos get a small display in the app.** Five of the six Bookmory notes are
  photos with no text, so without it they'd show as empty entries. This needs a per-user image route (owner only,
  like covers) and the photo in the book page's notes. Photos are stored under the data volume and included in the
  nightly backup (`backup.sh` archives them alongside covers).
- Importers for other users are **not** built. New users will import through a future MCP (parked idea).
  So this import runs **once, for Vitalii only**, and **nothing is added to the app's UI**.
- §8 put "Settings → Import" with upload and a review screen inside the app. **Decided instead (Vitalii,
  2026-12-09): a one-off review page on the Mac, then a server command loads the result into his account.**

## Goals

- Everything in §8.1 and §8.2 lands in his account:
  - books, reads, ratings, reading time;
  - fiction/non-fiction, series;
  - notes with photos;
  - covers;
  - one imported retelling per matched book.
- Every guess is confirmed by Vitalii once, on one page, before anything touches the server.
- Mistakes found afterwards can be fixed by re-running, until he says it's final.

- **Vitalii, 2026-12-09:** the `#Audiobook` tag in Bookmory is noise, like the other genre tags. It is ignored.
  Formats come from "Book type" only, and all imported reads are `pages`.

## Non-goals

- Any import UI in the app. Importing for other users. Ongoing sync with Bookmory or the Doc.
- Book summaries (Plan 4) and voice (Plan 2).
- The small non-fiction retelling doc: Vitalii pastes those few entries by hand (§1).

## Anti-goals

- Retelling text lost, cut short or attached to the wrong book without him seeing it on the review page.
- Anything he created in the app deleted or changed by an import or a re-run.
- His private files or retellings left behind on the server, or printed into logs.
- Stats that are obviously wrong because of imported history (§7: no "0 pages/day", no invented streaks).

## How it works

1. **Prepare (Mac).** A script reads the three Bookmory files and `Books.docx` and applies §8.1–8.2. It writes a
   *proposal*: every book, read, note and retelling, plus every guess with its alternatives and a confidence.
   Guesses are: fiction/non-fiction for untagged books, series groupings, Doc↔book matches, skipped
   near-empty sections, and the Three-Body split.
2. **Review (Mac, browser).** A local page shows only the items that need a decision, most doubtful first:
   - Each has **Accept**, **Change** (pick another book, kind or series) and, for Doc sections,
     **Skip / Import anyway**.
   - An **Accept all remaining** button.
   - A summary at the top: X books, Y reads, Z retellings, N notes, words per year.
   - A preview of each matched retelling (first lines and word count), so a wrong match is visible.
   - Decisions are saved as he goes, so he can stop and come back.
3. **Bundle (Mac).** A script combines the proposal and his decisions into one bundle: a JSON file plus the 5
   note photos. It checks the bundle before writing it:
   - every Doc section is either attached to exactly one book or explicitly skipped;
   - no book is duplicated;
   - the total retelling word count matches the Doc's, minus the skipped sections.
4. **Load (server).** The bundle is copied to the server (scp). A new CLI command inside the container,
   `import-bundle USERNAME PATH`, loads it:
   - Inserts everything with `source` = `bookmory` (books, reads, notes) or `gdoc` (retelling sessions, with
     `retelling_source` `imported`), and a stable `import_key` (Bookmory row + log number; Doc heading).
   - Copies note photos into the data volume.
   - Fetches covers from Open Library (ISBN, then title+author) using the app's existing cover code. Books
     without a cover get the generated lamp-palette cover already used in the app.
   - Prints only counts. The bundle file is deleted from the server afterwards.
5. **Check (browser).** Vitalii looks at Library, a few book pages and Stats in his live account.

## Re-runs and "final"

- `import-bundle --replace` first removes that user's records with `source` in (`bookmory`, `gdoc`), then loads the
  new bundle. It never touches `source = app` records.
- **Lock rule from §8.3:** a book that has any app-created data is skipped entirely and listed as a warning. App data
  means a session, a note, an edit, or a status change made in the app. Its imported reads and retellings stay as
  they are.
- **Final:** once Vitalii says the import is final, the review page, the scripts and the bundle stay on the Mac. The
  CLI command refuses to run for that user without `--force` (a flag stored on the server in the activity log as
  `import_final`).
- **Before every load,** I run the backup once over SSH as `ubuntu` (`sudo systemctl start books-backup.service`).
  No sudo rule is added for `deploy`. *(My call)* `backup.sh` names its files with date **and time**
  (`books-YYYYMMDD-HHMM.db`), so a second import on the same day doesn't overwrite the earlier backup. The 14-day
  cleanup is unchanged. Every import can therefore be undone from a backup.
- *(My call)* **Clash with books he added by hand:** if a bundle book matches a book he created in the app
  (`source = app`, same normalised title and author), the load **stops before writing anything** and lists the clashes.
  He then deletes his manual copy or marks the book to skip on the review page. App data is never merged into or
  changed.

## Privacy

- Parsing and review happen on the Mac. Nothing goes to outside services except cover lookups (title, author, ISBN).
- The bundle travels only over SSH, to `/opt/books/` as `deploy` (mode 600), and is deleted after loading.
- The CLI never prints titles or text, only counts and warnings with book ids.

## Left to the builder

- Where the scripts live (outside the `app` package), the parser libraries (a docx reader is a dev-only dependency;
  the server image stays unchanged), and the matching method (normalised and transliterated titles, author
  surnames, year section).
- How the local review page is served and stores its decisions (e.g. a tiny local server writing `decisions.json`).
- Bundle format details. Exactly what counts as "app-created data" for the lock check, within the meaning above.
