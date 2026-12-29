# Swipeable shelf and clearer month numbers

**Why:** with up to 50 books a year the home shelf hides the names, and the shelf is there to look back at the year.
"pages each day" sat above the year's total, so a month label read as a caption for a year number.
This replaces the shelf and month parts of "Home" in the 2026-12-22 redesign spec.

## Approaches
1. **One shelf you swipe (picked, after trying a prototype):** names stay readable, Home stays compact. The whole year
   is no longer visible at a glance.
2. Several shelves: everything visible, but about four rows on a phone push "Reading now" off the first screen.
3. Thin shelf that opens a full bookcase: both views, but names are always a tap away.

## Shelf
- A book's width is proportional to its pages: one scale for the whole shelf, at least 0.1 px a page. The name never
  changes the width. Only the thinnest books (under 150 pages) share a minimum of 15 px, so a name fits.
- A book without a page count counts as 300 pages, as before.
- If the year fits, the shelf fills its goal share as before (the average book at most 60 px wide). If it doesn't, it
  scrolls sideways and opens at the newest books.
- Every book shows its name: one line, or two where the book is wide enough. A long name may make a book taller.
  Names are never smaller than 8.5 px; what still doesn't fit ends in "…".
- "6 to go" follows the newest book; on a scrolling shelf that gap is 62 px. Tapping still opens Library, Finished.
- The same rules apply on a computer.

## Month
- Under the month name: "pages each day, **41** on average". The average is of all days, also those without reading,
  from the 1st (or the year's first reading day, if later) to today: the yearly rule. It shows only with the words
  "pages each day", that is when a day has a number.
- Beside the calendar, labelled with the year: "pages in 2026", "days in a row", "pages a day in 2026".

## Not changing
Library, Stats, other pictures, how pages are counted.
