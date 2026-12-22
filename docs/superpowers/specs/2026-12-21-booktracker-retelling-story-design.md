# Retelling story view — design

Date: 2026-12-21. Status: approved approach (A); short design for a small change.

## Why

Vitalii goes back to a finished book rarely: before starting a sequel, or to refresh
the plot. On the book page, retellings show as a newest-first list of session cards
with dates, page ranges and Edit/Delete buttons. That's fine while the book is being
read. For a finished book it reads backwards and keeps getting interrupted. He wants a
plain text in the proper order, read from beginning to end.

## Goals

- A **Story** view on the book page: one read's retellings, oldest first, as plain
  continuous text. Each session's retelling is one paragraph block, with the line
  breaks typed inside it kept. There are no dates, ranges or buttons inside the text.
- A **read picker** when more than one read of the book has retellings. One read
  shows at a time and the default is the latest read that has retellings. The picker
  labels each read by the year it started; if two reads share a year, it adds the
  month.
- A **Story / Sessions** switch. Finished books open on Story. Reading, paused and
  abandoned books open on Sessions. Either view is one tap away.

## Non-goals

- No change to how log entries look or how ranges are worked out. This was reviewed
  together and is fine as it is.
- No redesign. The visual redesign is the next, separate project and will restyle
  this view too.
- No editing inside the story. Edits stay in Sessions.

## Approaches

- **A. Server-rendered switch on the book page (chosen).** It uses
  `/books/{id}?view=story|sessions&read={read_id}` with plain links, matching how the
  rest of the app works. It's bookmarkable, the back button behaves as expected, and
  it adds no new screen.
- B. A separate full-screen reader page. It feels more like a reader app, but it's a
  second page to keep in step and one more tap each time.
- C. A client-side show/hide toggle. It's instant, but it loads every read's text up
  front, and the chosen read is lost when leaving the page.

## Rules

- The switch and the Story view appear only when retellings are on in Preferences
  **and** at least one read of the book has a retelling. Otherwise the page is the
  same as today.
- `view` missing or invalid → default by the current read's status, as above. If the
  default would be Story but there's nothing to show, use Sessions.
- `read` missing, not this book's, or with no retellings → the default read. Only
  reads that have retellings are listed in the picker.
- Sessions without retelling text are skipped in the story. Order is the same order
  the Sessions list uses, reversed (oldest first).
- The story text keeps `lang` set to the retelling language, so it is hyphenated and
  read aloud correctly.
- The Saved/notice banners and the status panel stay above both views, unchanged.

## Left to the builder

- Template structure, CSS for readable long text (measure, line height, paragraph
  spacing) in the current look. Keep the CSS light, since the redesign will replace it.
- Tests: default view by status, the picker appearing only with 2+ reads that have
  retellings, an invalid or foreign `read` falling back, skipped empty retellings,
  oldest-first order, and the switch hidden when retellings are off.
