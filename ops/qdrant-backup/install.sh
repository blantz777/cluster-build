#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs (or updates) the nightly Qdrant backup and the monthly restore test on defiant as login agents.
# Needs Qdrant's API key in ~/.config/qdrant/api-key (mode 600).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
[[ -s "$HOME/.config/qdrant/api-key" ]] || { echo "missing ~/.config/qdrant/api-key" >&2; exit 1; }
mkdir -p "$HOME/ai-env/qdrant-backups"
for job in qdrant-backup qdrant-restore-test; do
  plist="$HOME/Library/LaunchAgents/net.blantz.$job.plist"
  cp "$HERE/net.blantz.$job.plist" "$plist"
  launchctl bootout "gui/$(id -u)/net.blantz.$job" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$plist"
done
echo "installed: backup daily at 03:30 (log ~/ai-env/qdrant-backups/backup.log), restore test on the 1st at 05:00 (restore-test.log)"
