#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs `fm serve` as the login agent net.blantz.fm-serve on this Mac (run it on the Mac itself,
# in a login session, as the user who will run it). See README.md.
#
#   ./install.sh loopback   # defiant: 127.0.0.1 only (the router runs there)
#   ./install.sh lan        # shuttle: 0.0.0.0, reachable from the router (no auth: LAN only)
#   ./install.sh --remove   # stop it and remove the agent
set -euo pipefail

LABEL=net.blantz.fm-serve
PORT=${FM_SERVE_PORT:-1976}
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

case "${1:-}" in
  loopback) HOST=127.0.0.1 ;;
  lan) HOST=0.0.0.0 ;;
  --remove)
    launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "removed $LABEL"
    exit 0
    ;;
  *)
    echo "usage: $0 loopback|lan|--remove" >&2
    exit 2
    ;;
esac

[ -x /usr/bin/fm ] || { echo "no /usr/bin/fm (needs macOS 27.2+)" >&2; exit 1; }
# The terms must be accepted once per Mac before the model answers.
if ! grep -q "already agreed" <<<"$(fm license </dev/null 2>&1)"; then
  echo "accept Apple's terms first: sudo fm license" >&2
  exit 1
fi

mkdir -p "$HOME/fm-serve/logs" "$HOME/Library/LaunchAgents"
sed -e "s|{{HOST}}|$HOST|" -e "s|{{PORT}}|$PORT|" -e "s|{{HOME}}|$HOME|g" \
  "$(dirname "$0")/$LABEL.plist.template" > "$PLIST"
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"

for _ in $(seq 1 20); do
  if grep -q '"available":true' <<<"$(/usr/bin/curl -s -m 2 "http://127.0.0.1:$PORT/health")"; then
    echo "$LABEL: fm serve on $HOST:$PORT, model 'system' available"
    exit 0
  fi
  sleep 0.5
done
echo "$LABEL started but /health did not answer; see $HOME/fm-serve/logs/server.log" >&2
exit 1
