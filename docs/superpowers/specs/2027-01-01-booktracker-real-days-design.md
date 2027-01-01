# Real days: streak, past months and reading records

Status: approved and built on 2027-01-01.

## Why

Say a book read one page a day all year is added in one go on 31 December. Its filled-in days turn the streak
into 365 overnight and hide the page numbers of days that had real logs. The new year also showed gaps: no past months
on Home, no pages of earlier years on the 2027 tab, and a "pages a day" ranking that ignores the daily logs.

**Goal:** numbers about days come from real logs. Reading that was filled in still counts as reading, but never looks
like a log.

**Not goals:** editing a start date; changing any stored data; ratings, speed and the other statistics.

## Words

- **Logged day:** a day with a log made in the app (`source="app"`), including one dated back.
- **Filled-in day:** a day that only has backfilled logs (`source="backfill"`).
- **Estimated pages:** pages of filled-in days, imported books and catch-up logs, as today.

## What changes

### 1. Streak (Home and Stats)
- Counts logged days only. Filled-in days neither extend it nor bridge a gap.
- This reverses the 2026-12-14 rule that backfilled days count toward streaks. They still count in all page totals.

### 2. Months on Home
- Arrows beside the month's name go back and forward. Home opens on the current month.
- Back stops at the first month with any pages, forward at the current month.
- A day with real logs shows its logged pages, even if another book was filled in on that day.
- A day with only estimated pages shows them in a lighter, clearly different style, with a short note saying so.
- The average beside the name is that month's. For a past month the numbers at the side are that month's pages and
  days read; the streak and year numbers show only with the current month.

### 3. Reading days (Stats)
- "You read on 365 days in 2026": logged and filled-in days of the chosen year, and of that year only.
- The grid shows up to 14 weeks, never days of another year, with a caption when it covers only part of the year.
  Filled-in days are lighter.
- All time keeps the latest 14 weeks.
- Imported books still add no reading days, because their real days aren't known.

### 4. Pages (Stats)
- Books finished stays the first and main section. Pages come straight after it.
- The heading is the year's total ("12 000 pages in 2025"); pages a day moves to the line below.
- A comparison of all years' pages shows on every tab, also when the chosen year has no pages yet.

### 5. Books you couldn't put down (Stats)
- For finished books whose pages were all logged day by day: days read and best day ("read on 3 days, best day:
  155 pages"), ordered by best day. No averages. Logs of the same book on one day are added up.
- "Days read" counts days with logged pages, not the span from start to finish.
- Needs one such book read on 2 days or more; shows four at most.
- Below it, the simpler list for books without full daily logs: "600 pages in 6 days", with no average and no best
  day. Fastest first, as now, and from three books.
- A book is only ever in one of the two lists.

### 6. Your biggest reading days (Stats, new)
- The days of the chosen year (or all time) with the most logged pages, all books together: date, pages, books.
- Needs 3 logged days with pages; shows four at most. Estimated pages are never included.

## Approaches considered

- **Streak.** Chosen: logged days only, with filled-in days kept in the year's reading days. Counting them everywhere
  makes the streak jump; leaving them out everywhere denies real reading.
- **Older books in 5.** Chosen: a separate simpler list. Hiding them loses 2024 and 2025; one mixed ranking would
  compare best days with averages.
- **How it's built.** Chosen: work everything out from the existing logs when a page opens, as all statistics do now.
  Storing daily totals would be faster but needs a migration and can drift from the logs.

## Limits

- A log that covers several days of reading counts for the day it is dated.
- The streak can come out shorter than remembered if filled-in days were part of it.

## Left to the builder

- Drawing of the lighter days and the years comparison, in the current look and fitting a phone.
- How the month changes (link or htmx), as long as it works without JavaScript and keeps the scroll position.

## Done when

- Tests cover each rule, including the one-page-a-day book added on 31 December and the 1 January view.
- Home and Stats are checked at phone size for 2024 to 2027 and all time.
- The README's statistics list matches.
