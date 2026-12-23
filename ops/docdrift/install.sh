#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs (or updates) the weekly doc drift check's login agent on defiant:
# net.blantz.docdrift-weekly.plist into ~/Library/LaunchAgents. It runs weekly.sh on Mondays at 06:00.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
LABEL=net.blantz.docdrift-weekly
DEST=$HOME/Library/LaunchAgents/$LABEL.plist
mkdir -p "$HOME/ai-env/docdrift" "$HOME/Library/LaunchAgents"
sed "s|__HOME__|$HOME|g" "$HERE/$LABEL.plist" > "$DEST"
plutil -lint "$DEST" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
for _ in $(seq 1 20); do launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "$LABEL installed: runs ops/docdrift/weekly.sh on Mondays at 06:00 (runs in ~/ai-env/docdrift/runs)"
