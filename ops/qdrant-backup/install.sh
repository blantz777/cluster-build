#!/bin/bash
# Installs (or updates) the nightly documents backup (documents_v3) on defiant as a login agent.
# Needs Qdrant's API key in ~/.config/qdrant/api-key (mode 600).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PLIST="$HOME/Library/LaunchAgents/com.lantz.qdrant-backup.plist"
[[ -s "$HOME/.config/qdrant/api-key" ]] || { echo "missing ~/.config/qdrant/api-key" >&2; exit 1; }
mkdir -p "$HOME/ai-env/qdrant-backups"
cp "$HERE/com.lantz.qdrant-backup.plist" "$PLIST"
launchctl bootout "gui/$(id -u)/com.lantz.qdrant-backup" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed: runs daily at 03:30; log ~/ai-env/qdrant-backups/backup.log"
