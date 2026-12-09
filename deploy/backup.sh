#!/usr/bin/env bash
# Nightly backup of BookTracker (run by books-backup.service at 03:30 UTC).
# Writes a consistent SQLite copy and a covers archive to /var/backups/books, keeps 14 days.
# The image has no sqlite3 CLI, so the copy uses Python's sqlite3 backup API inside the container.
set -euo pipefail

app_dir=/opt/books
dest=/var/backups/books
stamp="$(date -u +%Y%m%d-%H%M)"
compose=(docker compose --env-file "$app_dir/image.env" -f "$app_dir/compose.yaml")

install -d -m 700 "$dest"
cd "$app_dir"

tmp="/data/.backup-$stamp.db"
"${compose[@]}" exec -T web python -c "
import sqlite3, sys
src = sqlite3.connect('/data/books.db'); dst = sqlite3.connect(sys.argv[1])
with dst: src.backup(dst)
dst.close(); src.close()" "$tmp"
"${compose[@]}" cp "web:$tmp" "$dest/books-$stamp.db"
"${compose[@]}" exec -T web rm -f "$tmp"

"${compose[@]}" exec -T web sh -c 'cd /data && if [ -d covers ]; then tar -cz covers; else tar -cz --files-from /dev/null; fi' \
  > "$dest/covers-$stamp.tar.gz"

chmod 600 "$dest/books-$stamp.db" "$dest/covers-$stamp.tar.gz"
find "$dest" -maxdepth 1 -type f \( -name 'books-*.db' -o -name 'covers-*.tar.gz' \) -mtime +13 -delete
echo "backup ok: $dest/books-$stamp.db"
