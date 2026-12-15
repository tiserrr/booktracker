# BookTracker: log progress and finish a book on the day it happened

Date: 2026-12-15 · Size: small change · Approved by Vitalii in conversation

## Why
Finishing a book always used today's date and never added a reading log, so the last pages were missing from
page counts and the streak. Saved progress was always dated today too. Reading is often logged the next
morning; history and the streak should show the day it was actually read.

## Goals
1. **Progress:** a "When" choice: Today (preselected), Yesterday, Another date. Future dates are rejected.
2. **Finish:** the same choice sets the finish date and adds a log, on that day, from the last saved page to
   the end of the book. No duplicate if the last page is already logged.
3. **Unknown book length:** Finish asks for the last page. Empty is allowed and adds no log.
4. **Conflicts:** a book can't be finished before its start date or its latest log; the message says why.
5. **Books already finished:** "Change" next to the finish date corrects it and adds the final log if it is
   missing. Imported books get only the new date, so their estimated page stats stay as they are.

## Non-goals
- Spreading skipped days: the remaining pages all count on the finish day, as with saved progress today.
- Backdating Pause or Abandon; a separate "add past entry" screen.

## Approaches considered
- Only add a log on Finish: it would still land on the wrong day.
- A separate "add past entry" screen: extra steps for something done in the moment.
- **Chosen:** one "When" choice on both forms.

## Builder's calls
- A final log dated the old finish date moves with it when the date is changed.
- "Imported" in (5) means an imported read with no saved progress. One with progress logged here gets the log.
- Imported retellings have made-up dates, so they don't count as a "latest log".
- The JSON API's finish follows the same rules (a bad date is a 422).
- A running timer's time is attached to a backdated log only if the timer started on that day.
