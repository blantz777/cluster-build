#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs defiant's firewall rules (cluster-build#56 phase 7): the reranker's port is for this
# machine and mini2 only. Run it with sudo, from anywhere:
#   sudo ops/pf/install.sh
# It puts pf.blantz.conf at /etc/pf.blantz.conf and the launchd daemon net.blantz.pf in
# /Library/LaunchDaemons, which loads the rules at every boot, then loads them now and shows the
# 8090 rules. Safe to run again. To take the rules out: `sudo launchctl bootout
# system/net.blantz.pf`, delete the two files and `sudo pfctl -f /etc/pf.conf`.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "install.sh: run it with sudo" >&2; exit 1; }
here="$(cd "$(dirname "$0")" && pwd)"
plist=/Library/LaunchDaemons/net.blantz.pf.plist

/sbin/pfctl -n -f "$here/pf.blantz.conf"   # a syntax check first; nothing is loaded
install -m 644 -o root -g wheel "$here/pf.blantz.conf" /etc/pf.blantz.conf
install -m 644 -o root -g wheel "$here/net.blantz.pf.plist" "$plist"
launchctl bootout system/net.blantz.pf 2>/dev/null || true
launchctl bootstrap system "$plist"
sleep 1
echo "the 8090 rules now loaded:"
/sbin/pfctl -sr 2>/dev/null | grep 8090
