# BookTracker redesign: books as the picture

Date: 2026-12-22. Status: approved, with section 6 added at the owner's request.

Mockups (sample data, open in a browser): `docs/design/redesign/screens.html` (Home, Library, book page, Record) and
`docs/design/redesign/stats.html` (Stats). They are throwaway drawings, not app code. Where they and this text differ,
this text wins. This replaces the "Reading lamp" look from `2026-12-08-booktracker-design.md`.

## 1. Why

The current look (indigo, glowing lamp, pills, lavender and teal) feels cartoon-ish. The owner wants something minimal,
calm and classy: clear and functional, and as pretty as minimalism allows.

The answer is one real object, the book, drawn small and used to count things. Statistics are made of books, not bars.

**Goals**
- Home shows the year, the current book and the month on one phone screen, without scrolling on a 390 × 844 phone.
- Stats are worth browsing and say things the owner didn't know.
- Every screen shares one look.

**Not goals:** a dark theme, new data to enter, year-end sharing, a "books by date" timeline (three were tried and
rejected), weekday rhythm (later, once there are enough daily logs), voice recording.

**Failures even if everything works:** bright colour or glow; a screen of flat empty boxes; "super speeds"; made-up
daily data; losing a feature that exists today; showing someone a statistic they have no real data for.

## 2. Approaches

- **A. Restyle in place (chosen).** Keep server-rendered pages, one stylesheet and server-drawn SVG charts. Rewrite the
  stylesheet and templates, and add drawing functions for the book pictures. No new dependency.
- B. Move the interface to a JavaScript framework. More animation, but a rewrite of a working app for a visual change.
- C. Ship screen by screen. Smaller releases, but merging to main deploys, so the live app would look half old, half new.

Everything is built on one branch, `feat/redesign`, which sits on top of `feat/retelling-story` (PR #8), and goes live
in one merge.

## 3. Look

| Token | Value | Use |
|---|---|---|
| `--bg` | `#F6F6F5` | Whole screen |
| `--raised` | `#FFFFFF` | Bottom bar, text box |
| `--field` | `#EAEAE9` | Search field, progress track |
| `--ink` | `#1D1F22` | Text, main button |
| `--muted` | `#62666B` | Secondary text |
| `--line` | `#DCDDDE` | Hairlines |
| `--accent` | `#23415F` | Links, selected tab, progress |
| `--shelf` | `#B79A74` | The shelf board only |
| `--danger` | `#A3312A` | Delete, errors |
| Day levels 1–4 | `#C3D0DC` `#8CA3B8` `#527291` `#23415F` | Pages read in a day |
| Spines | `#7A2E35` `#2F4560` `#C9A25C` `#35564A` `#8B9096` `#A65F43` `#4B3F52` `#D9D1C0` | Books |

- **Type:** the device's own font for the interface; Source Serif 4 (Latin and Cyrillic, self-hosted, 400 and 600) for
  book titles, covers and retellings. Newsreader, Sora and Literata are removed. Sentence case everywhere.
- **Controls:** one filled dark button per screen; other actions are outlined or plain accent text. Tabs are underlined
  text. No pills except the bottom bar and its Record button.
- **Bottom bar:** floating, white: Home, Library, Record (dark, centre), Stats, Account. With retellings turned off the
  button reads "Log", as now it changes wording.
- **Content sits directly on the background,** not in cards.
- Every text colour meets 4.5:1. Touch targets are at least 44 px. Visible focus ring. Reduced motion is respected.
- New app icon, and new manifest and status bar colours, to match.

## 4. The book pictures

- **Spine:** width follows the page count, colour is picked from the palette by book id so it never changes. A book with
  no page count gets a middle width.
- **Day book:** a small, nearly square closed book. Its colour is the pages read that day: 1–19, 20–49, 50–99, 100 or
  more. An empty day is a faint outline; today has a dark outline until something is logged.
- **Pages per day** use the existing conversion. A day logged without pages, or that can't be converted, gets the
  lightest colour and no number.
- **Imported books have no daily logs.** They never colour a day book.
- **Days filled in when a book is added midway** are an even spread, not real daily numbers. They get the lightest colour
  and no number, and still count towards days in a row, as now.
- **Lying book:** used in piles; thickness follows the page count.
- **Drawn cover:** a book without a cover image gets its spine colour, its title and a simple shape.
- Each picture has a text description for screen readers.

## 5. Screens

### Home
1. Year, "18 of 24 books", and one shelf of finished books in finishing order. The shelf is as wide as the goal; the
   dashed gap says "6 to go". Spines get thinner to fit (never under 5 px); titles show only where they fit. Tapping the
   shelf opens Library, Finished.
   - No goal: no gap, "18 books". Goal passed: no gap, "26 of 24 books". Nothing finished yet: the gap fills the shelf.
   - If spines at 5 px no longer fit, the shelf scrolls sideways, newest in view.
2. Reading now: cover, title, author, progress, "Page 412 of 662", expected finish. More books sit to the side; swipe.
   With none, an invitation to pick one from Want to read.
3. This month as day books with the page count on each. Beside it: pages this year, days in a row, pages a day.

On smaller phones the month scrolls. The greeting is removed.

### Library
Search, Add book, and tabs Reading, Want, Finished, Paused (paused and abandoned, as now) with their counts. A grid of
covers, three across. Under each: Finished shows month and rating; Reading shows percent; Want shows Start; Paused says
which. Series name and number stay visible under the cover when there is one.

### Book page
Centred cover, title, author, status line. Then Story / Sessions and the read picker exactly as in PR #8. Every current
action stays (record, pause, resume, finish with rating, abandon, change finish date, read again, edit), as do notes,
pace and expected finish.

### Record
Current book with Change; a large text box; page and minutes side by side with "26 pages read" worked out as you type;
When; Save. The timer and its forgotten-timer prompt stay. With retellings off the text box goes. The disabled Talk
option is left out until voice works; its place is above the text box.

### Stats
Year tabs and All time, then in this order. Section 6 says when each one appears.
1. **Books finished,** compared with last year in books and pages, as monthly piles. All time: one pile per year.
2. **Reading days:** 14 weeks of day books and the streak. Only days logged in the app.
3. **How fast you read:** pages an hour, a column chart of small books, earlier years, fiction against non-fiction, hours.
4. **Pages a day:** average, and pages per month as bars. Months that include estimates say so, as now.
5. **Books you couldn't put down:** top four by pages a day from start to finish, for books read over 2 days or more.
6. **Your books are getting longer / shorter / about the same:** average pages per finished book, last three years.
7. **The book you've written:** all retelling words at 300 words a page, drawn as a book with the owner's display name.
8. **Authors you lived with:** top four by pages, as spines. Counts the first listed author only, because some imported
   books list translators as authors.
9. **Fiction and non-fiction,** as rows of small books.
10. **Your five-star books,** as covers. Replaces the ratings chart.
11. **Series** and what's next, as now.
12. **All your pages, stacked:** one line, at 0.05 mm a page. Always all time.

**Speed rules:** keep today's: only reads or sessions that have both pages and time, and only 5 to 150 pages an hour.
Finished books left out are counted in a note.

### Everything else
Account, Add and Edit book, Start, Edit session, Admin, sign-in, join and reset get the same colours, type and controls,
with no change to what they do.

### Computer
Content is centred, at most 1080 px wide, with the same bar. Home: shelf across the top, current book and month side by
side. Library: as many covers as fit. Stats: two columns. The book page and Record stay one column, at most 680 px.

## 6. Only show what's real

This matters most: people use the app differently. Some never time their reading, some never write retellings, some
don't rate. A statistic appears only when that person has enough real data for it. Otherwise the whole section is gone:
no zero, no dash, no empty chart, no "turn this on" message. The minimum is checked for the year being viewed.

| Statistic | Appears when |
|---|---|
| Books finished | 1 finished book. The comparison needs a finished book last year too |
| Reading days | 1 day logged in the app. The streak shows from 2 days |
| How fast you read | Reading time is on, and 3 timed reads or sessions that pass the speed rules |
| - the column of books | 5 timed finished books |
| - each earlier year; fiction against non-fiction | 3 timed entries in that year; 3 of each kind |
| - hours | Any recorded time, with reading time on |
| Pages a day | Any pages in the year |
| Books you couldn't put down | 3 books with pages and both dates, read over 2 days or more |
| Your books are getting longer | 2 years with 3 finished books that have page counts |
| The book you've written | Retellings are on, and 3 000 words in total (10 pages) |
| Authors you lived with | 5 finished books with an author and pages, and one author read at least twice |
| Fiction and non-fiction | At least one finished book of each |
| Your five-star books | 3 five-star books |
| Series | 1 series with a finished book |
| All your pages, stacked | 1 000 pages in total |

- **Home:** each of the three numbers follows the same idea: pages and pages a day need pages this year, and days in a
  row needs 2. With none of them, the month takes the full width.
- **Library and book page:** no stars without a rating, no progress line without progress, no expected finish without a
  pace, no Story without retellings.
- **Someone new** sees one line on Stats: "Finish a book or log a few days, and your stats appear here."
- Turning retellings or reading time off hides their statistics everywhere at once and deletes nothing, as now.

## 7. Privacy

The repository is public. No real reading history, titles from it, or names go into mockups, tests, fixtures or
screenshots.

## 8. Left to the builder

Template structure, SVG details, exact spacing within the mockups' look, and how titles are shortened on spines.

## 9. Done when

- All existing tests pass, updated only where markup changed; new tests cover the rules in sections 4, 5 and 6, including
  each minimum just below and exactly at its limit.
- Checked in a browser at 375 × 667, 390 × 844 and 1280 wide, with: no books, no goal, goal passed, 60 books in a year,
  no page counts, retellings off, time tracking off, and a brand-new account.
