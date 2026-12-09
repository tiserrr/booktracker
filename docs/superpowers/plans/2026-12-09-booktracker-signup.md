# BookTracker Sign-up (Phase 1: invite links) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** People join BookTracker only through one-time links (setup, invite, reset) managed on an admin page, on top of an app-wide security foundation.

**Architecture:**
- One `auth_links` table serves every link kind. Only the SHA-256 of the secret is stored, and the secret travels in the URL fragment: a small page script posts it to the server.
- Pure domain modules (`accounts`, `links`, `activity`) hold the rules. The UI routes are thin.
- A middleware adds the Origin check and security headers to the whole app.

**Tech Stack:** FastAPI, Jinja2, SQLAlchemy 2, Alembic, argon2, pytest + TestClient. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-09-booktracker-signup-design.md` (phase 1 only; phases 2–3 are not built).

## Global Constraints

- Link secret: `secrets.token_urlsafe(32)`. The DB stores only `hashlib.sha256(secret).hexdigest()`. The full link is shown once.
- Lifetimes: invite 7 days, reset 24 hours, setup 24 hours.
- Link URLs: `/join#<secret>` (setup and invite) and `/reset#<secret>`. The secret never appears in a path or query string.
- Every bad link gets exactly: `This link doesn't work. Ask the person who sent it for a new one.`
- Username: 3–32 characters from `[a-z0-9._-]`, after `strip().lower()`.
- Password (new or changed): 10–256 characters, and not equal to the username. Existing hashes are untouched.
- New users: retellings off, time tracking off, time zone from the browser if it's a valid zone, else `Europe/Warsaw`.
- `/admin*` answers 404 to anyone who isn't the admin, including logged-out visitors (no redirect to login).
- Rate limits by IP (`request.client.host`):
  - bad links and trap hits: 10 per 15 min;
  - sign-ups: 5 per hour;
  - failed logins: 20 per 15 min (the existing per-username limit stays).
  - Form mistakes don't count.
- Activity log: never a secret or a password. Failed link checks are not logged per attempt; one `ip_blocked` row is written when an IP hits the link limit.
- Origin check on POST, PUT, PATCH and DELETE: the `Origin` host, else the `Referer` host, must equal the `Host` header, otherwise 403. A request with an `Authorization` header and no `bt_session` cookie is exempt.
- Headers on every response:
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: same-origin`, or `no-referrer` on `/join` and `/reset`
  - `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https://covers.openlibrary.org; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'`
- UI copy: sentence case, Reading-lamp styles from `app/static/css/app.css`, phone-first.

## Review Focus

1. **Reloading the join page after the script has removed `#secret` from the address bar.** The form must still work: the script keeps the secret in `sessionStorage` for that tab. Task 4 has the browser check.
2. **Link expiry against SQLite's naive datetimes.** A link one second past `expires_at` is rejected, and one second before is accepted. Compare in UTC on both sides (Task 2 tests).
3. **The same invite used twice,** in two tabs or by a resubmitted form. The second attempt gets the bad-link message and creates no user (Task 4 test).
4. **A logged-in normal user POSTing straight to `/admin/invites` or `/admin/users/{id}/reset-link`.** This gets 404 and changes nothing (Task 6 test).
5. **`"Anna "` vs `"anna"`.** Both resolve to the same username, so the second sign-up is told it's taken, not given a duplicate (Task 2 test).

---

### Task 1: Security foundation (Origin check, headers, login limit per IP)

**Files:**
- Create: `app/security.py`
- Modify:
  - `app/main.py`: register the middleware; add `app.state.ip_login_limiter`
  - `app/auth.py`: `login()` also checks the IP limiter
  - `tests/conftest.py`: every `TestClient` sends `Origin: http://testserver`
- Test: `tests/test_security.py`

**Interfaces:**
- Produces:
  - `client_ip(request: Request) -> str`, in `app/security.py`
  - `SecurityMiddleware`, a pure-ASGI or `BaseHTTPMiddleware` class, in `app/security.py`
  - `app.state.ip_login_limiter: RateLimiter(20, 900)`

- [ ] **Step 1: Write the failing tests** (use a raw `TestClient(app)` with no default Origin for the negative cases)

```python
def test_post_without_origin_is_403(app, user): ...          # POST /login with no Origin/Referer → 403
def test_post_cross_origin_is_403(app, user): ...            # Origin: https://evil.example → 403
def test_referer_fallback_same_host_ok(app, user): ...       # no Origin, Referer: http://testserver/login → 303
def test_authorization_without_cookie_is_exempt(app): ...    # POST /api/v1/books with Authorization: Bearer x, no cookie → 401 (not 403)
def test_get_needs_no_origin(app): ...                       # GET /login with no Origin → 200
def test_security_headers_present(client): ...               # GET /login: nosniff, DENY, Referrer-Policy same-origin, CSP == Global Constraints string
def test_login_ip_limit(client, user): ...                   # 20 wrong logins spread over 4 usernames → 21st (right password) gets 429
```

- [ ] **Step 2: Run them.** `pytest tests/test_security.py -v` → expect FAIL (the middleware doesn't exist).
- [ ] **Step 3: Implement.**
  - `SecurityMiddleware` follows the Origin and header rules in Global Constraints. A rejection is `PlainTextResponse("Cross-site request blocked.", 403)`.
  - `Referrer-Policy` is `no-referrer` when the path is `/join`, `/reset`, or starts with `/join/` or `/reset/`.
  - `login()` checks `ip_login_limiter.blocked(client_ip(request))` before the username limiter, and calls `fail()` on both after a bad password.
  - Update `tests/conftest.py`: `TestClient(app, headers={"Origin": "http://testserver"})` in `client` and `other_client`.
- [ ] **Step 4: Run the whole suite.** `pytest -q -m "not docker"` → expect all passing (183 + 7).
- [ ] **Step 5: Check in the browser.** Start the dev server (`scripts/dev.sh`) and open Home, Library, Record, Stats and a book page. Expect `read_console_messages` to show no CSP violation, htmx book lookup to work, and Open Library covers in lookup results to show.
- [ ] **Step 6: Commit.** `feat: origin check, security headers, per-IP login limit`

### Task 2: Data model and account/link/activity rules

**Files:**
- Modify: `app/models.py`. Add `User.is_admin: bool` (default False), plus two new models:
  - `AuthLink`: id, kind, token_hash (unique), created_by_id?, for_user_id?, note?, created_at, expires_at, used_at?, used_by_id?, revoked_at?
  - `ActivityEvent`: id, at, actor_id?, action, target?, detail?
- Create:
  - `migrations/versions/0002_signup.py`: add the column with `server_default=sa.false()`, create both tables, index `auth_links.token_hash`.
  - `app/domain/accounts.py`, `app/domain/links.py`, `app/domain/activity.py`
- Test: `tests/test_accounts.py`, `tests/test_links.py`

**Interfaces:**
- Produces, in `app/domain/accounts.py`:
  - `normalize_username(raw: str) -> str`
  - `username_error(username: str) -> str | None`
  - `password_error(password: str, username: str) -> str | None`
  - `safe_timezone(raw: str | None) -> str`
  - `register_user(db, username, display_name, password, timezone, is_admin=False) -> models.User`. It doesn't commit. It raises `UsernameTaken`.
- Produces, in `app/domain/links.py`:
  - `LIFETIMES = {"setup": timedelta(hours=24), "invite": timedelta(days=7), "reset": timedelta(hours=24)}`
  - `create_link(db, kind, created_by=None, for_user=None, note=None, now=None) -> tuple[models.AuthLink, str]`. It returns the link row and the plain secret. A new `reset` link revokes the user's older active reset links. A new `setup` link revokes older active setup links.
  - `find_active(db, secret, kinds: set[str], now=None) -> models.AuthLink | None`
  - `consume(db, link, used_by, now=None) -> bool`. This is the atomic `UPDATE … WHERE id=? AND used_at IS NULL AND revoked_at IS NULL AND expires_at > now`. It returns rowcount == 1.
  - `revoke(db, link, now=None) -> None`
  - `link_state(link, now=None) -> str`. Returns `"active"`, `"used"`, `"expired"` or `"revoked"`.
  - `link_url(base: str, link_kind: str, secret: str) -> str`. Gives `…/join#…` for setup and invite, and `…/reset#…` for reset.
- Produces, in `app/domain/activity.py`:
  - `log_event(db, action, actor=None, target=None, detail=None, now=None) -> None`
  - `recent_events(db, limit=50) -> list[models.ActivityEvent]`

Error copy:
- `"Usernames are 3–32 characters: letters, digits, dot, dash or underscore."`
- `"That username is taken."`
- `"The password needs at least 10 characters."`
- `"The password is too long."`
- `"The password can't be the same as the username."`

- [ ] **Step 1: Write the failing tests**

```python
def test_normalize_and_duplicate(db): ...      # register "Anna " then "anna" → UsernameTaken
def test_username_rules(): ...                 # "ab", "a"*33, "an na", "ann@" rejected; "anna.k_1-x" ok
def test_password_rules(): ...                 # 9 chars rejected, 10 ok, 257 rejected, == username rejected
def test_safe_timezone(): ...                  # "Europe/Kyiv" kept; "Mars/Base", None, "" → "Europe/Warsaw"
def test_register_defaults(db): ...            # prefs retellings False, time tracking False, tz as given
def test_secret_not_stored(db): ...            # create_link → secret not in any column; token_hash == sha256(secret)
def test_expiry_boundary(db): ...              # find_active at expires_at-1s → link; at expires_at+1s → None
def test_consume_once(db): ...                 # consume True then False; find_active then None
def test_revoked_not_found(db): ...
def test_kind_filter(db): ...                  # reset secret not found with kinds={"setup","invite"}
def test_new_reset_revokes_older(db): ...
def test_log_event_recent(db): ...             # newest first, limit respected
```

- [ ] **Step 2: Run them.** `pytest tests/test_accounts.py tests/test_links.py -v` → expect FAIL (import errors).
- [ ] **Step 3: Implement** the models, the migration and the three modules. Store datetimes the same way `models.utcnow` does, and compare with an aware UTC `now` (if SQLite hands back naive values, attach UTC before comparing).
- [ ] **Step 4: Run the whole suite.** `pytest -q -m "not docker"`, then `alembic upgrade head` on a fresh `.dev` copy → expect PASS.
- [ ] **Step 5: Commit.** `feat: auth links, activity log, account rules`

### Task 3: CLI setup and reset links; deploy doc

**Files:**
- Modify:
  - `app/cli.py`: add `create-setup-link` and `create-reset-link USERNAME`; both take `--base-url`, default `https://books.appsforlife.online`.
  - `docs/deploy.md`: "First user" now uses `create-setup-link`, run as `sudo -u deploy docker compose … exec web python -m app.cli create-setup-link`; add a "Locked out" section.
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `create_link`, `link_url`, `log_event` from Task 2.

- [ ] **Step 1: Write the failing tests** (call `cli.main([...])` with `BT_DATABASE_URL` and `BT_SECRET_KEY` set through `monkeypatch.setenv`, and capture stdout)

```python
def test_setup_link_printed_once_and_logged(...): ...   # stdout has "/join#"; activity has "setup_link_created"
def test_setup_refused_when_admin_exists(...): ...       # returns 1, stderr mentions an admin exists
def test_reset_link_for_unknown_user(...): ...           # returns 1
def test_reset_link_printed(...): ...                    # stdout has "/reset#"
```

- [ ] **Step 2: Run** `pytest tests/test_cli.py -v` → expect FAIL.
- [ ] **Step 3: Implement.** Print only the URL line plus one line naming its expiry. Log `setup_link_created` / `reset_link_created` (actor none, detail "cli").
- [ ] **Step 4: Run** `pytest -q -m "not docker"` → expect PASS.
- [ ] **Step 5: Commit.** `feat: CLI setup and reset links`

### Task 4: Join flow (setup and invite sign-up)

**Files:**
- Create:
  - `app/ui/signup.py`: router with `GET /join`, `POST /join/check`, `POST /join`
  - `app/ui/templates/join.html`
  - `app/static/js/link.js`, shared with Task 5
- Modify:
  - `app/ui/routes.py`: include the router
  - `app/main.py`: `app.state.link_limiter = RateLimiter(10, 900)` and `app.state.signup_limiter = RateLimiter(5, 3600)`
  - `app/static/css/app.css`: only if the form needs it
- Test: `tests/test_ui_signup.py`

**Interfaces:**
- Consumes:
  - `find_active`, `consume`, `register_user`, `username_error`, `password_error`, `safe_timezone`, `log_event` (Task 2)
  - `client_ip` (Task 1)
  - `set_session_cookie` (auth)
- Produces:
  - `bad_link(request, ip) -> Response`, in `app/ui/signup.py`. It records a limiter failure, writes `ip_blocked` once on the call that reaches the limit, and returns the template with the fixed bad-link message at status 404. Task 5 reuses it.

**Behaviour:**
- **`GET /join`** renders the page with no secret. `link.js`:
  - reads `location.hash`;
  - stores it in `sessionStorage["bt-link"]`;
  - calls `history.replaceState` to drop the hash;
  - POSTs `{secret}` as a form to `/join/check`;
  - shows the form on `200 {"ok": true, "kind": …}`, or the bad-link message on 404. It also fills the hidden `timezone` field from `Intl.DateTimeFormat().resolvedOptions().timeZone`.
- **`POST /join`** takes secret, username, display_name, password, repeat, timezone and `website` (the trap field, hidden from people with CSS and `tabindex=-1` + `autocomplete=off`). Order of checks:
  1. IP blocked by `link_limiter` → bad link.
  2. Trap filled → bad link.
  3. `find_active(kinds={"setup","invite"})` is None → bad link.
  4. `signup_limiter` blocked → 429 `"Too many sign-ups from this network. Try again later."`.
  5. Form errors → re-render with the error, status 400, no limiter hit.
  6. `register_user` (with `is_admin=True` for setup), then `consume`. If `consume` returns False, roll back → bad link.
  7. `log_event("setup_used"|"invite_used", actor=new_user, target=link id)`, `signup_limiter.fail(ip)`, commit, set the session cookie, 303 to `/`.
- **When an admin already exists,** a `setup` link is treated as bad.

- [ ] **Step 1: Write the failing tests** (a helper makes links straight through `create_link`)

```python
def test_check_valid_invite(client, db): ...            # 200 {"ok": true, "kind": "invite"}
def test_check_bad_secret_404_same_message(client): ...
def test_signup_with_invite_logs_in(client, db): ...    # 303 → "/", GET / is 200, user not admin, link used, event "invite_used"
def test_signup_with_setup_makes_admin(client, db): ...
def test_setup_link_dead_once_admin_exists(client, db): ...
def test_invite_used_twice(client, db): ...             # second POST → 404 bad-link message, user count unchanged
def test_expired_invite(client, db, monkeypatch): ...
def test_trap_field_rejects(client, db): ...            # no user created, 404
def test_form_errors_not_counted(client, db): ...       # 12 short-password attempts → still 400 each, then a valid one → 303
def test_bad_links_block_ip_and_log_once(client, db): ... # 10 bad → 11th even with a valid secret → 404; exactly one "ip_blocked" event
def test_signup_limit_per_ip(client, db): ...           # 5 sign-ups OK, 6th → 429
def test_join_has_no_referrer(client): ...              # GET /join → Referrer-Policy no-referrer
def test_secret_never_in_html(client, db): ...          # rendered /join contains no secret
```

- [ ] **Step 2: Run** `pytest tests/test_ui_signup.py -v` → expect FAIL.
- [ ] **Step 3: Implement** the router, template and `link.js` as described.
- [ ] **Step 4: Run** `pytest -q -m "not docker"` → expect PASS.
- [ ] **Step 5: Check in the browser.** Make an invite in the dev DB with a short Python snippet calling `create_link`. Open `/join#<secret>` at mobile width and confirm the hash leaves the address bar. **Reload** and confirm the form still works (Review Focus 1). Then sign up and land on Home. Expect no console errors.
- [ ] **Step 6: Commit.** `feat: sign up with setup and invite links`

### Task 5: Reset flow and the new password rule

**Files:**
- Modify:
  - `app/ui/signup.py`: `GET /reset`, `POST /reset/check` (returns `{"ok": true, "username": …}`), `POST /reset`
  - `app/ui/account.py`: change-password uses `password_error` (min 10)
  - `app/ui/templates/preferences.html`: `minlength="10"`
- Create: `app/ui/templates/reset.html`
- Test: `tests/test_ui_signup.py` (reset section), `tests/test_ui_preferences.py` (update the 8 → 10 expectation)

**Interfaces:**
- Consumes: `bad_link` (Task 4), `find_active(kinds={"reset"})`, `consume`, `password_error`, `log_event`.

**Behaviour:**
- `POST /reset` takes secret, password, repeat and `website`. It uses the same checks as join (steps 1–3, 5).
- It sets `for_user.password_hash`, consumes the link, logs `reset_used`, commits, sets the session cookie for that user, and redirects 303 to `/`.
- The old sessions of that user stop working (fingerprint).

- [ ] **Step 1: Write the failing tests**

```python
def test_reset_sets_password_and_logs_in(client, db, user): ...
def test_reset_signs_out_other_devices(app, db, user): ...   # a client logged in before the reset → GET / redirects to /login
def test_reset_link_single_use(client, db, user): ...
def test_invite_secret_rejected_on_reset(client, db): ...
def test_change_password_needs_10(auth_client): ...
```

- [ ] **Step 2: Run** → expect FAIL. **Step 3: Implement.** **Step 4: Run** `pytest -q -m "not docker"` → expect PASS.
- [ ] **Step 5: Commit.** `feat: password reset links; 10-character passwords`

### Task 6: Admin page

**Files:**
- Create: `app/ui/admin.py`, `app/ui/templates/admin.html`
- Modify:
  - `app/ui/routes.py`
  - `app/ui/templates/preferences.html`: an "Admin" link, admin only
  - `app/static/css/app.css`
  - `app/static/js/app.js`: a Copy button (`data-copy` → `navigator.clipboard.writeText`)
- Test: `tests/test_ui_admin.py`

**Interfaces:**
- Consumes: `create_link`, `revoke`, `link_state`, `link_url`, `recent_events`, `log_event`.
- Produces: `admin_user(request, db) -> models.User`, a dependency that raises `HTTPException(404)` unless the user is logged in and `is_admin`.

**Routes** (all through `admin_user`):
- `GET /admin`: invites (newest first, with state and used-by), users, last 50 events.
- `POST /admin/invites` (form `note`, max 100 chars): logs `invite_created`, renders `/admin` with the new link shown once.
- `POST /admin/invites/{id}/revoke`: only invites, logs `invite_revoked`, 303 to `/admin`.
- `POST /admin/users/{id}/reset-link`: logs `reset_link_created`, renders `/admin` with the link shown once.
- The link base is `str(request.base_url).rstrip("/")`.

- [ ] **Step 1: Write the failing tests**

```python
def test_admin_404_logged_out(client): ...                 # 404, not a redirect
def test_admin_404_normal_user(auth_client): ...
def test_normal_user_cannot_post_admin(auth_client, db): ...  # POST /admin/invites and /admin/users/1/reset-link → 404, no link rows
def test_admin_creates_invite_shown_once(admin_client, db): ...  # response contains "/join#"; GET /admin afterwards doesn't contain that secret
def test_admin_revokes_invite(admin_client, db): ...
def test_admin_reset_link(admin_client, db, user): ...
def test_admin_sees_events_without_secrets(admin_client, db): ...
def test_account_shows_admin_link_only_to_admin(auth_client, admin_client): ...
```

Add an `admin_client` fixture to `tests/conftest.py`: an admin user `"boss"` (via `register_user(..., is_admin=True)` + commit), logged in.

- [ ] **Step 2: Run** → expect FAIL. **Step 3: Implement.** **Step 4: Run** `pytest -q -m "not docker"` and `ruff check app tests scripts` → expect PASS.
- [ ] **Step 5: Check in the browser** at mobile and laptop width:
  1. Log in as the dev admin. Make `demo` the admin in `scripts/dev_seed.py` (`is_admin=True`).
  2. Create an invite, copy it, open it in a new tab and sign up.
  3. Check that the admin list shows it as used and the events show `invite_used`.
  4. Take a screenshot.
- [ ] **Step 6: Commit.** `feat: admin page for invites, users, reset links and activity`

### Task 7: Finish

- [ ] Run `pytest -q` (including `-m docker` if Docker is running) and `ruff check app tests scripts`.
- [ ] Do the final whole-branch review as the execution skill describes.
- [ ] **Stop.** Deploying (push to `main`) and running `create-setup-link` on the server happen only with Vitalii's go-ahead.
