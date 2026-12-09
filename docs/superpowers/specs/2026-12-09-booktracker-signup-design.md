# BookTracker — sign-up, invites and admin

Date: 2026-12-09. Status: draft for Vitalii's approval.
Builds on: `2026-12-08-booktracker-design.md` (Plan 1 core is live at https://books.appsforlife.online, no users yet).

## Why

Today an account can only be made with a server command (`python -m app.cli create-user`). Other people can't do that,
and Vitalii wants to join through the same sign-up flow as everyone else. The site is on the open internet, so who
can get in has to stay under his control, and the flow has to be safe.

## The whole idea, in three stages

Vitalii is the admin. He controls sign-ups from a small admin page.

1. **Invite links (build now, phase 1).** Vitalii creates a one-time link on the admin page and sends it himself.
   Whoever opens it creates an account and is in at once. Strangers see only the login page — no sign-up option.
2. **Requests (after the MVP, phase 2).** A "Requests" switch on the admin page. On: the login page offers
   "Ask for an account"; Vitalii approves or declines each one. Off: nothing is shown. Invite links keep working.
3. **Open to everyone (after the MVP, phase 3).** A second switch. On: anyone can sign up and use the app at once;
   invite links and the request form stop working while it is on. Off: the previous state comes back (invites, and
   requests if that switch is on). Requests still waiting when it is turned on stay waiting for Vitalii.

Only phase 1 is built now. Phases 2 and 3 are described at the end so the phase 1 skeleton doesn't block them.

## Goals (phase 1)

- Vitalii creates his own account through the sign-up page, using a one-time **setup link** made on the server.
  That account is the admin.
- Admin page: create, list and revoke invite links; see the users; create a **password reset link** for a user.
- A person with a valid invite link signs up (username, display name, password) and is logged in.
- Forgotten passwords are handled with reset links (no email exists).
- The security foundation the later phases also rely on (below).

## Non-goals

- Email of any kind (verification, notifications, self-service "forgot password").
- Login with Google/Apple, two-factor login.
- Several admins or roles beyond "admin / normal user".
- Users deleting their own account (comes with export, Plan 4).
- Phases 2 and 3.

## Anti-goals (failure even if it "works")

- A stranger getting an account while only invites are allowed.
- A link token showing up in server logs, browser history sent to other sites, or the database in readable form.
- The admin page being findable or usable by a normal user.
- A link that can be used twice, or after it expired or was revoked.

## Approaches considered

- **Inside BookTracker (chosen):** new tables and pages in the existing FastAPI app, reusing its login cookie,
  password hashing and rate limiter. Small, fits the server.
- **Separate login service** (Authelia, Keycloak…): a large extra system on a small shared VPS for a handful of users,
  and it replaces the login the app already has. Rejected.
- **Sign-up by email link:** needs a mail sending service the project doesn't have. Rejected for now.

Vitalii chose: invites + requests + an "open" switch, built in that order, invites first.

## Phase 1 design

### Links

- One table for all one-time links, with a `kind`: `setup`, `invite`, `reset`. Later phases add no new link kinds.
- A link holds a random secret (`secrets.token_urlsafe(32)`). Only its SHA-256 hash is stored; the full link is shown
  **once**, right after it is created (with a Copy button), and can't be shown again.
- Each link also stores: created by (user, or none for `setup`), for which user (`reset` only), an optional note
  ("for Anna"), created, expires, used at, used by, revoked at.
- Lifetimes: invite 7 days, reset 24 hours, setup 24 hours.
- Using a link is atomic: it is marked used in the same transaction that creates the account or sets the password,
  with a condition that it is still unused, unexpired and unrevoked. Two tabs racing can't both succeed.
- **The secret travels in the URL fragment**: `https://books.appsforlife.online/join#<secret>` and `/reset#<secret>`.
  Browsers never send the part after `#` to the server, so it can't land in uvicorn's or Caddy's access logs or in a
  Referer header. The page's script reads it, removes it from the address bar, checks it with the server (POST), and
  then shows the form or "This link doesn't work".
- Every failure (unknown, used, expired, revoked) gets the same message: "This link doesn't work. Ask the person who
  sent it for a new one." Nothing tells an outsider which case it was.

### Setup link (Vitalii's own account)

- New CLI command `create-setup-link`. It works only while **no admin exists**. It prints the link once.
- Signing up through a setup link makes that account the admin.
- `create-reset-link USERNAME` (CLI) also exists, so a locked-out admin can get back in from the server.
- `create-user` stays for development and tests. `docs/deploy.md` switches to the setup link for the first user.

### Sign-up form (from an invite or setup link)

- Fields: username, display name, password, repeat password. A hidden field carries the browser's time zone.
- Username: 3–32 characters, lowercase letters, digits, `.`, `_`, `-`; stored lowercase. If it's taken, say so
  (only someone holding a valid link can ask).
- Password: at least 10 characters, at most 256 (long inputs are expensive to hash). It can't equal the username.
  The same rule applies to the existing "change password" form. Existing passwords are not affected.
- Time zone: accepted only if it is a real zone name, otherwise Europe/Warsaw.
- New users start with retellings off and time tracking off. They can turn them on in Preferences.
- On success: the link is used, the user is logged in and lands on Home.

### Reset link

- The admin page shows "Create reset link" next to each user. The link opens a "Choose a new password" form.
- Setting the password signs that user out on every device (this already happens: the session cookie is tied to the
  password).

### Admin page (`/admin`)

- Visible only to the admin. For everyone else, including logged-in normal users, `/admin` and everything under it
  answers **404**, as if it didn't exist.
- Reached from a link on the Account page, shown only to the admin.
- **Invites:** "New invite link" (optional note) → shows the link once. Lists links as active, used (by whom),
  expired or revoked, newest first. Active ones can be revoked.
- **Users:** username, display name, joined date, admin badge, "Create reset link".
- Same look as the rest of the app (Reading lamp), phone-first.

### Activity log

- A table of admin and security events: setup link created/used, invite created/revoked/used, reset link
  created/used. *(Builder call)* Failed link checks are **not** one row each, so bots can't flood the log. One row is
  written when an IP gets blocked by the rate limit ("IP x blocked after 10 bad links"). Each row: time, who did it (if anyone), what,
  which user/link id, and a short detail. **Never** a secret or a password.
- Shown on the admin page as the last 50 entries.

### Security foundation (applies to the whole app, not just sign-up)

- **Cross-site form protection.** Every request that changes something (POST, PUT, PATCH, DELETE) must carry an
  `Origin` header (or, if a browser omits it, a `Referer`) whose host matches the request's `Host`. Otherwise:
  403. This also closes the "no CSRF check" item deferred in Plan 1 (e.g. logout, deleting a book).
  *(Builder call)* One exemption is kept for the future `/api/v1` clients (Jarvis, an ESP32): a request that has an
  `Authorization` header and **no** session cookie skips the check. Cross-site forgery only works through the
  browser's cookie, so this is safe. No token login exists yet, so today such a request is simply unauthenticated.
  Existing tests must send an `Origin` header on every change.
- **Rate limits by visitor IP.** The real IP comes from `X-Forwarded-For` set by the edge Caddy (uvicorn already
  runs with `--proxy-headers`). Limits: link checks and sign-up attempts, 10 failures per 15 minutes per IP; sign-ups,
  5 per hour per IP. Login keeps its per-username limit and also gets a per-IP limit (20 failures per 15 minutes).
  Limits live in memory, so a restart clears them. That's acceptable for one container.
  *(Builder call)* Only a bad link or a filled trap field counts toward the 10 failures. Form mistakes (taken
  username, a password that breaks the rules, a mismatched repeat) do not, so a fumbling invitee isn't locked out.
  Someone holding a valid link can check whether usernames are taken without limit. That's accepted: only invited
  people can do it, the link is single use once they sign up, and logins keep their own per-username limit.
- **Hidden trap field** on the sign-up form: a field people never see. If it's filled in, the request is rejected
  as if the link were bad.
- **Security headers** on every response: `Referrer-Policy: same-origin` (not `no-referrer` on `/join`/`/reset`: that makes browsers send `Origin: null` on form posts; the fragment never enters a Referer anyway),
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and a Content Security Policy that allows scripts
  only from the app itself. Templates use a few inline `style="width: …"` attributes for progress bars, so styles
  allow inline for now.
- **No secrets in logs or pages:** link secrets appear only in the one-time "here's your link" view. Validation
  errors don't echo input (already true).
- The login cookie stays HttpOnly, Secure, SameSite=Lax.

## Prepared for phases 2 and 3 (not built now)

- **Phase 2, requests.** A `signup_settings` row with `requests_enabled` (default off) and `open_signup`
  (default off), editable only on the admin page and logged. Users get a `status`: active, pending, declined, or
  disabled. A request creates a pending user; pending or declined users can log in only to a page that says
  "waiting for approval" or "declined". The admin page gets a Requests list (approve/decline) and a Disable button
  per user (disabling logs them out everywhere). An optional short note to the admin goes on the request form. The
  request form gets the same trap field and per-IP limits, plus a cap on pending requests (e.g. 20) so bots can't
  flood the list.
- **Phase 3, open to everyone.** When `open_signup` is on, the login page offers "Create an account". Sign-up
  creates an active user at once. `/join` links and the request form answer "This link doesn't work" while it's on.
  Turning it off restores the previous state. Turning it on doesn't touch pending requests.
- Phase 1's link table, activity log, admin page, sign-up form, password rules and security foundation are reused
  unchanged. The sign-up form takes a "source" (setup, invite, request, open) so the same code serves every path.

## Left to the builder

- Exact table and column names, the migration, page wording beyond the fixed messages above, admin page layout
  within the existing style, and how the Copy button works.
- Whether the trap field and the Origin check are middleware or dependencies.

## Rollout

1. Deploy phase 1 (push to `main`; the migration runs on start).
2. On the server: `create-setup-link`, run inside the container as in `docs/deploy.md`.
3. Vitalii opens the link, signs up, and becomes the admin. Then Add to Home Screen.
