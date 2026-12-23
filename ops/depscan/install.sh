#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs (or updates) the nightly dependency scan's login agent on defiant:
# net.blantz.depscan-nightly.plist into ~/Library/LaunchAgents. It runs nightly.sh at 04:30.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
LABEL=net.blantz.depscan-nightly
DEST=$HOME/Library/LaunchAgents/$LABEL.plist
mkdir -p "$HOME/ai-env/depscan" "$HOME/Library/LaunchAgents"
sed "s|__HOME__|$HOME|g" "$HERE/$LABEL.plist" > "$DEST"
plutil -lint "$DEST" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
for _ in $(seq 1 20); do launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "$LABEL installed: runs ops/depscan/nightly.sh at 04:30 (reports in ~/ai-env/depscan/reports)"
