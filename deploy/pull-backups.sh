#!/usr/bin/env bash
# Mac-side pull of the server's nightly backups, run daily by the launchd agent that
# install-backup-pull.sh installs. Copies new databases and cover archives over SSH into
# ~/BookTrackerBackups/, then deletes local copies older than 30 days. Shows a macOS notification
# and exits 1 when the pull fails or the newest copy is older than 2 days. Logs to pull.log there.
#
# BACKUP_SOURCE is the server's backup folder as an rsync source, e.g.
# <user>@<server>:/var/backups/books/ (set by install-backup-pull.sh).
set -uo pipefail
umask 077

BACKUP_SOURCE="${BACKUP_SOURCE:?set BACKUP_SOURCE, e.g. user@server:/var/backups/books/}"
BACKUP_DEST="${BACKUP_DEST:-$HOME/BookTrackerBackups/}"
BACKUP_DEST="${BACKUP_DEST%/}/"
log="${BACKUP_DEST}pull.log"

mkdir -p "$BACKUP_DEST"
chmod 700 "$BACKUP_DEST"

STALE=0
run() {
  # The server's folder is root-only, so the remote side reads it through sudo.
  # -rt, not -a: the server's permissions must not replace this private folder's.
  rsync -rt -e "ssh -o BatchMode=yes -o ConnectTimeout=30" --rsync-path="sudo -n rsync" \
    --include='books-*.db' --include='covers-*.tar.gz' --exclude='*' \
    "$BACKUP_SOURCE" "$BACKUP_DEST" || return 1
  # A pull that succeeds but brings nothing recent means the server stopped backing up. Fail
  # before pruning, so the old copies are kept.
  local pattern
  for pattern in 'books-*.db' 'covers-*.tar.gz'; do
    if [ -z "$(find "$BACKUP_DEST" -maxdepth 1 -name "$pattern" -mtime -2)" ]; then
      echo "newest $pattern is older than 2 days (or there is none)"
      STALE=1
      return 1
    fi
  done
  find "$BACKUP_DEST" -maxdepth 1 -type f \( -name 'books-*.db' -o -name 'covers-*.tar.gz' \) -mtime +30 -delete
}

echo "$(date '+%F %T') pull start" >>"$log"
if run >>"$log" 2>&1; then
  echo "$(date '+%F %T') pull ok" >>"$log"
else
  echo "$(date '+%F %T') pull FAILED" >>"$log"
  msg="Backup pull failed"
  [ "$STALE" = 0 ] || msg="BookTracker backups are stale"
  osascript -e "display notification \"$msg\" with title \"BookTracker\"" >/dev/null 2>&1 || true
  exit 1
fi
