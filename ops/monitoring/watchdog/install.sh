#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs (or updates) the monitoring watchdog's login agent on defiant:
# net.blantz.monitoring-watchdog.plist into ~/Library/LaunchAgents. It runs watchdog.py every
# 5 minutes: Grafana, Loki, Tempo and Prometheus asked for their health from outside them.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
LABEL=net.blantz.monitoring-watchdog
DEST=$HOME/Library/LaunchAgents/$LABEL.plist
mkdir -p "$HOME/ai-env/monitoring-watchdog" "$HOME/Library/LaunchAgents"
sed "s|__HOME__|$HOME|g" "$HERE/$LABEL.plist" > "$DEST"
plutil -lint "$DEST" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
for _ in $(seq 1 20); do launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "$LABEL installed: runs watchdog.py every 5 minutes (log: ~/ai-env/monitoring-watchdog/launchd.log)"
