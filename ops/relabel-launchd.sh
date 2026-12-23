#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# One time per Mac (cluster-build#87): moves this Mac's launchd jobs from com.lantz.<name> to
# net.blantz.<name>. Each installed plist is copied under its new name with the label (and the
# two paths that carry it: /tmp/com.lantz.*.log, /etc/pf.lantz.conf) rewritten, the old job is
# stopped and removed, and the new one is loaded. Nothing else in a plist changes, so what an
# install script once filled in (paths, ports, keys) is kept. A job that wasn't loaded stays so.
#
#   relabel-launchd.sh --dry-run    what it would do, changing nothing
#   relabel-launchd.sh              the login agents (~/Library/LaunchAgents); no sudo
#   sudo relabel-launchd.sh         the system daemons (/Library/LaunchDaemons) and pf's rules
#
# Run both forms on defiant; the other Macs have login agents only. Every job restarts once, so
# do it when nothing is being asked of the cluster: the runner must be idle (a running CI check
# is refused), and the main Ollama restarts with net.blantz.ollama-env. Before it, silence the
# alerts: ops/maintenance.py start 15m <host>. Running it again does nothing.
set -euo pipefail

dry=false
[[ ${1:-} == --dry-run ]] && dry=true

if [[ $(id -u) -eq 0 ]]; then
  dir=/Library/LaunchDaemons
  domain=system
else
  dir=$HOME/Library/LaunchAgents
  domain=gui/$(id -u)
fi

if ! $dry && pgrep -f 'ops/ci/ci-check\.sh' >/dev/null; then
  echo "A CI check is running; try again when the runner is idle." >&2
  exit 1
fi

run() {
  if $dry; then echo "  would run: $*"; else "$@"; fi
}

moved=0
shopt -s nullglob
for old in "$dir"/com.lantz.*.plist; do
  name=$(basename "$old" .plist)
  name=${name#com.lantz.}
  new=$dir/net.blantz.$name.plist
  echo "com.lantz.$name -> net.blantz.$name ($domain)"
  tmp=$(mktemp)
  sed -e 's/com\.lantz\./net.blantz./g' -e 's/pf\.lantz\.conf/pf.blantz.conf/g' "$old" >"$tmp"
  plutil -lint "$tmp" >/dev/null
  if [[ $name == pf && -f /etc/pf.lantz.conf ]]; then
    run install -m 644 -o root -g wheel /etc/pf.lantz.conf /etc/pf.blantz.conf
    run rm /etc/pf.lantz.conf
  fi
  # A job that is installed but not loaded (an app whose original was stopped when it moved to a
  # container host) keeps that state: its plist is renamed and nothing is started.
  loaded=false
  launchctl print "$domain/com.lantz.$name" >/dev/null 2>&1 && loaded=true
  if $loaded; then run launchctl bootout "$domain/com.lantz.$name" || true; fi
  # The old process must be gone before the new job takes its port.
  if ! $dry; then
    for _ in $(seq 1 60); do
      launchctl print "$domain/com.lantz.$name" >/dev/null 2>&1 || break
      sleep 1
    done
  fi
  run install -m 644 "$tmp" "$new"
  run rm "$old"
  if $loaded; then
    run launchctl bootstrap "$domain" "$new"
  else
    echo "  was not loaded; left stopped"
  fi
  rm -f "$tmp"
  moved=$((moved + 1))
done

echo "$moved job(s) moved in $dir."
if [[ $domain != system ]] && compgen -G "/Library/LaunchDaemons/com.lantz.*.plist" >/dev/null; then
  echo "System daemons are still under the old name: run this again with sudo."
fi
