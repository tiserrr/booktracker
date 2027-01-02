# Deploying BookTracker

Production runs on the VPS (`162.19.255.143`) as the Compose project **`books`** in `/opt/books`, behind the shared
edge Caddy (`/opt/edge`) at **https://books.appsforlife.online**. MealPlan and its files are never touched.

## How a deploy works

Every push to `main` runs `.github/workflows/deploy.yml`:

1. **test** — `ruff` and `pytest`.
2. **build** — builds the image and pushes `ghcr.io/tiserrr/booktracker:<commit sha>`.
3. **deploy** — copies `compose.yaml` and `deploy/*` to `/opt/books`, then runs
   `deploy/remote-deploy.sh <sha>` over SSH as `deploy` (the GHCR token goes in on stdin only). The script:
   pulls the image, `up -d`, waits for `/healthz`, installs `/opt/edge/sites/books.caddy`, validates and reloads the
   edge Caddy (restoring the previous site file if that fails), and prunes old BookTracker images (keeps the current
   and previous one).

Migrations run automatically when the container starts (`alembic upgrade head`).

**Rollback:** on the server, set `IMAGE_TAG=<previous sha>` in `/opt/books/image.env`, then
`docker compose --env-file image.env -f compose.yaml up -d`.

## One-time setup

### On GitHub (Vitalii)

1. Create the repository `tiserrr/booktracker` and push `main`.
2. Add repository secrets:
   - `DEPLOY_HOST` — `162.19.255.143`
   - `DEPLOY_SSH_KEY` — BookTracker's **own** deploy key (`~/.ssh/booktracker_deploy` on the Mac, comment
     `booktracker-deploy`). Its public half is in `deploy`'s `authorized_keys` with `restrict`. MealPlan's key is
     never reused; to revoke BookTracker's deploys, delete that one line.
   - The server's ed25519 host key is pinned in `deploy.yml`; if the server is ever rebuilt, update it there.
3. Optionally create an environment called `production` (the deploy job uses it; add a required reviewer there if
   you want to approve each deploy).

### DNS (Vitalii)

- A record: `books.appsforlife.online` → `162.19.255.143`. Caddy gets the certificate on the first request.

### On the server (with Vitalii's OK, as `ubuntu` with sudo)

```bash
sudo install -d -o deploy -g deploy /opt/books
# Secret key: generated on the server, written straight to the file, never printed.
sudo -u deploy sh -c 'umask 077; printf "BT_SECRET_KEY=%s\n" "$(openssl rand -hex 32)" > /opt/books/.env'
```

After the first deploy has copied `deploy/` into `/opt/books`:

```bash
sudo install -m 644 /opt/books/deploy/books-backup.service /opt/books/deploy/books-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now books-backup.timer
```

### First user (the admin)

Accounts are made only through one-time links. The first one comes from the server (as `ubuntu`; docker runs as
`deploy`):

```bash
cd /opt/books && sudo -u deploy docker compose --env-file image.env -f compose.yaml exec web \
  python -m app.cli create-setup-link
```

It prints a `https://books.appsforlife.online/join#…` link that works once, for 24 hours, and only while no admin
exists. Open it, sign up, and that account is the admin. Then on the iPhone use **Share → Add to Home Screen**.
Everyone else joins with invite links from the admin page (Account → Admin).

### Locked out

Admins reset other users from the admin page. If the admin is locked out:

```bash
cd /opt/books && sudo -u deploy docker compose --env-file image.env -f compose.yaml exec web \
  python -m app.cli create-reset-link vitalii
```

`create-user` still exists for development and tests.

### Google Books (covers for Ukrainian books)

Book search asks Google Books as well as Open Library, but only with an API key: Google allows no keyless
requests. Make a key in Google Cloud (enable the Books API, then create an API key restricted to it), and add it
to the server's `.env` without printing it:

```bash
sudo -u deploy sh -c 'umask 077; read -r -s -p "Key: " k && printf "BT_GOOGLE_BOOKS_API_KEY=%s\n" "$k" >> /opt/books/.env'
cd /opt/books && sudo -u deploy docker compose --env-file image.env -f compose.yaml up -d
```

To find covers for books that have none (try `--dry-run` first: it saves nothing):

```bash
cd /opt/books && sudo -u deploy docker compose --env-file image.env -f compose.yaml exec web \
  python -m app.cli fix-covers vitalii --dry-run
```

## Checks after a deploy

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://books.appsforlife.online/healthz     # 200
curl -s -o /dev/null -w "%{http_code}\n" https://mealplan.appsforlife.online/        # still 200
```

## Backups

`books-backup.timer` runs `deploy/backup.sh` daily at **03:30 UTC** (MealPlan's runs at 03:00). It writes to
`/var/backups/books`:

- `books-YYYYMMDD-HHMM.db` — a consistent SQLite copy (SQLite's online backup API, safe while the app runs);
- `covers-YYYYMMDD-HHMM.tar.gz` (UTC; date and time, so several backups a day never overwrite each other) — the downloaded covers;

and deletes files older than 14 days. Run one now with `sudo systemctl start books-backup.service`; see the log with
`journalctl -u books-backup.service`.

### Daily copy to the Mac

```bash
bash deploy/install-backup-pull.sh ubuntu@162.19.255.143:/var/backups/books/
```

installs a launchd agent that runs `deploy/pull-backups.sh` daily at **09:45** (a run missed while the Mac sleeps
happens at the next wake). It copies new databases and cover archives to `~/BookTrackerBackups/`, keeps them 30 days,
and logs to `pull.log` there. A macOS notification appears if the pull fails or the newest copy is over 2 days old.
The server's folder is root-only, so the pull reads it with `sudo rsync`. The copies are not encrypted.

The agent runs a copy of the script: run the installer again after changing it. Pull now with
`launchctl kickstart gui/$(id -u)/local.booktracker.backup-pull`; remove the agent with
`launchctl bootout gui/$(id -u)/local.booktracker.backup-pull` and delete
`~/Library/LaunchAgents/local.booktracker.backup-pull.plist`.

### Restore

```bash
cd /opt/books
dc="docker compose --env-file image.env -f compose.yaml"
$dc stop web
$dc run --rm --no-deps --user root web sh -c 'rm -f /data/books.db-wal /data/books.db-shm'
$dc cp /var/backups/books/books-YYYYMMDD-HHMM.db web:/data/books.db
$dc run --rm --no-deps --user root web chown 10001:10001 /data/books.db   # the app runs as uid 10001
$dc start web
```

## One-time import

Vitalii's Bookmory history and Doc retellings are loaded once, from a bundle made on the Mac
(`scripts/importer/`: `propose` → review page → `bundle`). The bundle holds private text: it sits in
`/tmp` (mode 600, owned by `ubuntu`) only for the load and is deleted straight after. All commands run as `ubuntu`; the CLI prints counts and
bundle keys (`bm:12`, `gd:7.2`), never titles or text.

```bash
# 1. Back up first (time-stamped, so each load has its own restore point)
sudo systemctl start books-backup.service && ls -l /var/backups/books | tail -2

# 2. From the Mac: copy the bundle
scp imports/work/bundle/bundle.json ubuntu@162.19.255.143:/tmp/bundle.json

# 3. On the server: feed it to the container over stdin (no copy inside the container), then delete it
chmod 600 /tmp/bundle.json
cd /opt/books
sudo -u deploy docker compose --env-file image.env -f compose.yaml exec -T web \
  python -m app.cli import-bundle vitaliis - < /tmp/bundle.json        # add --replace to redo
rm /tmp/bundle.json
```

- A second load needs `--replace`. It replaces only imported books; any imported book changed in the
  app since (a new session, an edited retelling, an edited book) is kept as it is and listed.
- If a bundle book matches a book added in the app (same title and first author), nothing is loaded
  and its key is printed: remove or rename one of them, then load again.
- `import-finalize vitaliis` marks the import final; after that a load needs `--force`.
- To undo a load completely, restore the backup taken in step 1 (see Backups).

## Local development

```bash
./scripts/dev.sh          # http://localhost:8765, demo user: see scripts/dev_seed.py
.venv/bin/pytest -q       # unit and UI tests
.venv/bin/pytest -m docker  # builds and runs the production image (needs Docker)
```
