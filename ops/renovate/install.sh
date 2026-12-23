#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs (or updates) Renovate for the ai org (cluster-build#22): renovate@44.224.2 into
# ~/ai-env/renovate, and the login agent net.blantz.renovate-weekly into ~/Library/LaunchAgents.
# Pass --no-agent to install Renovate only (for a dry run before the agent goes live).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
VERSION=44.224.2
ENV=$HOME/ai-env/renovate
LABEL=net.blantz.renovate-weekly
NODE_DIR=$(ls -d "$HOME"/.gradle/nodejs/node-v26.* 2>/dev/null | sort -V | tail -1)
[ -n "$NODE_DIR" ] || { echo "no Node 26 in ~/.gradle/nodejs" >&2; exit 1; }
export PATH="$NODE_DIR/bin:$PATH"
mkdir -p "$ENV"
if [ "$("$ENV/node_modules/.bin/renovate" --version 2>/dev/null)" != "$VERSION" ]; then
  npm install --prefix "$ENV" --no-fund --no-audit --ignore-scripts "renovate@$VERSION" > "$ENV/npm-install.log" 2>&1
fi
echo "renovate $("$ENV/node_modules/.bin/renovate" --version) in $ENV"
[ "${1:-}" = "--no-agent" ] && exit 0
DEST=$HOME/Library/LaunchAgents/$LABEL.plist
mkdir -p "$HOME/Library/LaunchAgents"
sed "s|__HOME__|$HOME|g" "$HERE/$LABEL.plist" > "$DEST"
plutil -lint "$DEST" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
for _ in $(seq 1 20); do launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "$LABEL installed: runs ops/renovate/run.sh Saturdays 10:05-13:05"
