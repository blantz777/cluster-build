#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs the node exporter on a Mac of the cluster (Ai-router#1 phase B): node_exporter from
# Homebrew, run by the login agent net.blantz.node-exporter on :9100, and textfile.sh every 30 s
# (net.blantz.node-textfile) for memory pressure and, with --fm-url, fm serve's health.
# Runs from this folder on any host (no checkout needed): copy the folder over and run it.
#   ./install.sh                                  # ultra64, m2max
#   ./install.sh --fm-url http://127.0.0.1:1976   # defiant (fm serve on loopback)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
DIR=$HOME/ai-env/node-exporter
FM_URL=""
[ "${1:-}" = "--fm-url" ] && FM_URL=${2:?--fm-url needs a URL}
BREW=$(command -v brew || true)
# A plain `ssh host cmd` has no Homebrew on PATH.
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  [ -z "$BREW" ] && [ -x "$b" ] && BREW=$b
done
[ -n "$BREW" ] || { echo "Homebrew not found" >&2; exit 1; }
"$BREW" list node_exporter >/dev/null 2>&1 || "$BREW" install node_exporter
PREFIX=$("$BREW" --prefix)
# Homebrew's own service would start a second exporter on :9100.
"$BREW" services stop node_exporter >/dev/null 2>&1 || true
mkdir -p "$DIR/textfile" "$HOME/Library/LaunchAgents"
cp "$HERE/textfile.sh" "$DIR/textfile.sh"
chmod +x "$DIR/textfile.sh"
if [ -n "$FM_URL" ]; then echo "$FM_URL" > "$DIR/fm-url"; else rm -f "$DIR/fm-url"; fi
for label in net.blantz.node-textfile net.blantz.node-exporter; do
  dest=$HOME/Library/LaunchAgents/$label.plist
  sed -e "s|__HOME__|$HOME|g" -e "s|__BREW__|$PREFIX|g" "$HERE/$label.plist" > "$dest"
  plutil -lint "$dest" >/dev/null
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  for _ in $(seq 1 20); do launchctl print "gui/$(id -u)/$label" >/dev/null 2>&1 || break; sleep 1; done
  launchctl bootstrap "gui/$(id -u)" "$dest"
done
for _ in $(seq 1 15); do
  if grep -q '^macos_memory_pressure_level' <<<"$(/usr/bin/curl -s -m 2 http://127.0.0.1:9100/metrics)"; then
    echo "node exporter up on :9100 ($("$PREFIX/bin/node_exporter" --version 2>&1 | head -1)); macOS metrics present"
    exit 0
  fi
  sleep 2
done
echo "node exporter didn't come up with the macOS metrics; see $DIR/*.log" >&2
exit 1
