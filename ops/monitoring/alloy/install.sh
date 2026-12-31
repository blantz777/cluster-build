#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs Grafana Alloy on a host of the cluster (Ai-router#1 phase G): alloy from Homebrew, run by
# the login agent net.blantz.alloy, shipping the host's service logs to Loki on the Synology.
# Runs from this folder on any host (no checkout needed): copy the folder over and run it.
#   ./install.sh defiant
#   ./install.sh mini3
#   ./install.sh studio3
#   ./install.sh <host> --config-only     only the config (what install-daemon.sh runs as you)
# On mini3 and studio3 Alloy runs as a system daemon instead (install-daemon.sh, run once with sudo): a
# login agent started over ssh is refused LAN connections by macOS Local Network privacy ("no route
# to host"), as the JVM services were. Once the daemon is installed this script only renders the
# config and says how to restart it.
# The config is common.alloy plus <host>.alloy, put in ~/ai-env/alloy/config (Alloy runs the
# folder as one config). Rerun after changing either; it reloads Alloy.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
HOST=${1:?usage: install.sh <host> [--config-only] (a <host>.alloy beside this script)}
CONFIG_ONLY=${2:-}
[ -f "$HERE/$HOST.alloy" ] || { echo "no $HERE/$HOST.alloy" >&2; exit 1; }
DIR=$HOME/ai-env/alloy
LABEL=net.blantz.alloy
BREW=$(command -v brew || true)
# A plain `ssh host cmd` has no Homebrew on PATH.
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  [ -z "$BREW" ] && [ -x "$b" ] && BREW=$b
done
[ -n "$BREW" ] || { echo "Homebrew not found" >&2; exit 1; }
"$BREW" list grafana-alloy >/dev/null 2>&1 || "$BREW" install grafana-alloy
PREFIX=$("$BREW" --prefix)
# Homebrew's own service would run a second Alloy with its default config.
"$BREW" services stop grafana-alloy >/dev/null 2>&1 || true

mkdir -p "$DIR/config" "$DIR/data" "$HOME/Library/LaunchAgents"
rm -f "$DIR"/config/*.alloy
for f in common "$HOST"; do
  sed -e "s|__HOME__|$HOME|g" -e "s|__HOST__|$HOST|g" "$HERE/$f.alloy" > "$DIR/config/$f.alloy"
done
"$PREFIX/bin/alloy" fmt "$DIR/config/common.alloy" >/dev/null
"$PREFIX/bin/alloy" fmt "$DIR/config/$HOST.alloy" >/dev/null

[ "$CONFIG_ONLY" = "--config-only" ] && { echo "config in $DIR/config"; exit 0; }
if [ -f "/Library/LaunchDaemons/$LABEL.plist" ]; then
  echo "config in $DIR/config; Alloy runs as a system daemon here: sudo launchctl kickstart -k system/$LABEL"
  exit 0
fi

dest=$HOME/Library/LaunchAgents/$LABEL.plist
sed -e "s|__HOME__|$HOME|g" -e "s|__BREW__|$PREFIX|g" "$HERE/$LABEL.plist" > "$dest"
plutil -lint "$dest" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
for _ in $(seq 1 20); do launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap "gui/$(id -u)" "$dest"

for _ in $(seq 1 20); do
  if /usr/bin/curl -sf -m 2 http://127.0.0.1:12345/-/ready >/dev/null; then
    echo "Alloy up ($("$PREFIX/bin/alloy" --version 2>&1 | head -1)); config in $DIR/config"
    echo "Check it reaches Loki: curl -s 127.0.0.1:12345/metrics | grep loki_write_sent_entries_total"
    exit 0
  fi
  sleep 2
done
echo "Alloy didn't come up; see $DIR/alloy.log" >&2
tail -20 "$DIR/alloy.log" >&2 || true
exit 1
