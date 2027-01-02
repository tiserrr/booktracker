#!/usr/bin/env bash
# Installs the launchd agent that runs deploy/pull-backups.sh daily at 09:45 (a missed run
# happens at the next wake).
#
#   bash deploy/install-backup-pull.sh <user>@<server>:/var/backups/books/ [--print]
#
# The source is stored in the agent's plist, on this Mac only. --print writes the plist to
# stdout and installs nothing.
set -euo pipefail

source_arg="${1:?usage: install-backup-pull.sh <user>@<server>:/var/backups/books/ [--print]}"
[[ "$source_arg" == *@*:/* ]] || { echo "expected <user>@<server>:/path/, got: $source_arg" >&2; exit 2; }

label="local.booktracker.backup-pull"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
plist="$HOME/Library/LaunchAgents/$label.plist"
# launchd-spawned bash cannot read ~/Desktop or ~/Documents (macOS privacy protection), so the
# agent runs a copy kept outside the repository. Re-running this installer refreshes the copy.
installed_dir="$HOME/Library/Application Support/BookTracker"
installed="$installed_dir/pull-backups.sh"

xml_escape() { sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

render() {
  local script_xml source_xml
  script_xml="$(printf '%s' "$installed" | xml_escape)"
  source_xml="$(printf '%s' "$source_arg" | xml_escape)"
  cat <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$label</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$script_xml</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>BACKUP_SOURCE</key>
    <string>$source_xml</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>9</integer>
    <key>Minute</key>
    <integer>45</integer>
  </dict>
</dict>
</plist>
PLIST
}

if [ "${2:-}" = "--print" ]; then
  render
  exit 0
fi

mkdir -p "$(dirname "$plist")" "$installed_dir"
cp "$here/pull-backups.sh" "$installed"
chmod 0755 "$installed"
render >"$plist"
launchctl bootout "gui/$(id -u)" "$plist" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$plist"
echo "Installed $plist (daily at 09:45) running $installed"
