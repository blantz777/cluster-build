#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Runs Alloy as a system daemon (as you) in place of the login agent: macOS Local Network privacy
# refuses a login agent started over ssh its LAN connections ("dial tcp ...: no route to host"), and
# a system daemon isn't subject to it (the JVM services run the same way). Run on the Mac itself,
# once, with sudo, from a copy of this folder (install.sh and the configs beside it; nothing needs a
# checkout):
#   scp -r ~/git/ai/cluster-build/ops/monitoring/alloy mini3:/tmp/alloy
#   ssh -t mini3 sudo /tmp/alloy/install-daemon.sh mini3
# It renders the config as you (install.sh --config-only), stops your login agent and deletes its
# plist, installs /Library/LaunchDaemons/net.blantz.alloy.plist and starts it. Safe to run again.
# Restart later: sudo launchctl kickstart -k system/net.blantz.alloy
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
HOST=${1:?usage: sudo install-daemon.sh <host>}
LABEL=net.blantz.alloy
[ "$(id -u)" -eq 0 ] || { echo "run with sudo: sudo $0 $HOST" >&2; exit 1; }
USER_NAME=${SUDO_USER:?run it with sudo from your own account, not as root}
USER_ID=$(id -u "$USER_NAME")
USER_HOME=$(dscl . -read "/Users/$USER_NAME" NFSHomeDirectory | awk '{print $2}')
BREW_PREFIX=
for p in /opt/homebrew /usr/local; do
  [ -z "$BREW_PREFIX" ] && [ -x "$p/bin/alloy" ] && BREW_PREFIX=$p
done
[ -n "$BREW_PREFIX" ] || { echo "no alloy under /opt/homebrew or /usr/local: run install.sh $HOST as $USER_NAME first" >&2; exit 1; }

sudo -H -u "$USER_NAME" "$HERE/install.sh" "$HOST" --config-only

# Your login agent out, so there are not two Alloys on :12345.
launchctl bootout "gui/$USER_ID/$LABEL" 2>/dev/null || true
rm -f "$USER_HOME/Library/LaunchAgents/$LABEL.plist"

dest=/Library/LaunchDaemons/$LABEL.plist
sed -e "s|__USER__|$USER_NAME|g" -e "s|__HOME__|$USER_HOME|g" -e "s|__BREW__|$BREW_PREFIX|g" \
  "$HERE/$LABEL.daemon.plist" > "$dest"
chown root:wheel "$dest"
chmod 644 "$dest"
plutil -lint "$dest" >/dev/null
launchctl bootout "system/$LABEL" 2>/dev/null || true
for _ in $(seq 1 20); do launchctl print "system/$LABEL" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap system "$dest"

for _ in $(seq 1 20); do
  if /usr/bin/curl -sf -m 2 http://127.0.0.1:12345/-/ready >/dev/null; then
    echo "Alloy runs as a system daemon on $HOST (user $USER_NAME); config in $USER_HOME/ai-env/alloy/config"
    echo "Check it reaches Loki: curl -s 127.0.0.1:12345/metrics | grep loki_write_sent_entries_total"
    exit 0
  fi
  sleep 2
done
echo "Alloy didn't come up; see $USER_HOME/ai-env/alloy/alloy.log" >&2
tail -20 "$USER_HOME/ai-env/alloy/alloy.log" >&2 || true
exit 1
