#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2027 Brian Lantz

# Installs (or updates) the daily usage report's login agent on defiant:
# net.blantz.usage-daily.plist into ~/Library/LaunchAgents. It runs usage.py at 07:15.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
LABEL=net.blantz.usage-daily
DEST=$HOME/Library/LaunchAgents/$LABEL.plist
mkdir -p "$HOME/ai-env/usage" "$HOME/Library/LaunchAgents"
sed "s|__HOME__|$HOME|g" "$HERE/$LABEL.plist" > "$DEST"
plutil -lint "$DEST" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
for _ in $(seq 1 20); do launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "$LABEL installed: mails yesterday's usage at 07:15 (log and history in ~/ai-env/usage)"
