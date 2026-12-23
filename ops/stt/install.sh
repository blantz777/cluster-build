#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Builds stt-serve (Apple's on-device speech to text over a WebSocket) and installs it as the
# login agent net.blantz.stt on defiant, on loopback: Spock's server, on the same host, relays the
# browser's dictation to it (spock#13). See README.md.
#
#   ./install.sh            # build, copy to ~/ai-env/stt, agent; then check it answers
#   ./install.sh --remove   # stop it and remove the agent
set -euo pipefail

LABEL=net.blantz.stt
PORT=${STT_PORT:-1977}
LOCALE=${STT_LOCALE:-en-US}
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$HOME/ai-env/stt"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

if [ "${1:-}" = "--remove" ]; then
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi

(cd "$HERE" && swift build -c release >/dev/null)
mkdir -p "$ROOT/logs" "$HOME/Library/LaunchAgents"
cp "$HERE/.build/release/stt-serve" "$ROOT/stt-serve.new"
mv -f "$ROOT/stt-serve.new" "$ROOT/stt-serve"

sed -e "s|{{PORT}}|$PORT|" -e "s|{{LOCALE}}|$LOCALE|" -e "s|{{HOME}}|$HOME|g" \
  "$HERE/$LABEL.plist.template" > "$PLIST"
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"

# The first start may download the language model; wait for the listener.
for _ in $(seq 1 120); do
  grep -q "listening on 127.0.0.1:$PORT" "$ROOT/logs/stt.log" 2>/dev/null && break
  sleep 0.5
done
if nc -z 127.0.0.1 "$PORT"; then
  echo "$LABEL: stt-serve on 127.0.0.1:$PORT ($LOCALE)"
else
  echo "$LABEL started but isn't listening; see $ROOT/logs/stt.log" >&2
  exit 1
fi
