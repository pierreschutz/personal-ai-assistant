#!/bin/bash
# Installs the launchd agent that pushes sessions.json to the personal-board state repo every minute.
# Run from the main checkout: the installed plist points at this checkout's sync.py.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../../.." && pwd)"
label="com.bob.personal-board-sync"
dest="$HOME/Library/LaunchAgents/$label.plist"

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
sed -e "s|__REPO__|$repo|g" -e "s|__HOME__|$HOME|g" "$here/$label.plist" > "$dest"
launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$dest"
echo "Installed $dest (log: ~/Library/Logs/personal-board-sync.log)"
