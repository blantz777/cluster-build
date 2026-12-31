#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Restarts one cluster service through launchd and waits until its health URL answers.
#
#   restart-service.sh <launchd-label> <health-url> [process-pattern] [fallback-command]
#
# - System daemon (/Library/LaunchDaemons/<label>.plist): `sudo -n launchctl kickstart -k`
#   when passwordless sudo is available; otherwise sends SIGTERM to the service's own process
#   (it runs as this user) and lets launchd's KeepAlive start it again. If it isn't running at all
#   (crashed), it just waits: KeepAlive relaunches a crashed daemon every ThrottleInterval (30 s).
# - Login agent (~/Library/LaunchAgents/<label>.plist): `launchctl kickstart -k gui/<uid>/<label>`
#   (no sudo needed).
# - Neither installed: runs fallback-command if given (e.g. the router's run.sh), else fails.
#
# Output goes to the terminal; redirect it to a file rather than piping it if a tool runs this.
set -euo pipefail

label=${1:?usage: restart-service.sh <launchd-label> <health-url> [process-pattern]}
health=${2:?health url required}
pattern=${3:-}
fallback=${4:-}
timeout_s=${RESTART_TIMEOUT:-180}

# The running instance, so the health wait below can't be answered by the old process.
old_pids=""
[[ -n "$pattern" ]] && old_pids=$(pgrep -u "$(id -u)" -f "$pattern" || true)

if [[ -f /Library/LaunchDaemons/$label.plist ]]; then
  if sudo -n true 2>/dev/null; then
    echo "$label: kickstart (system daemon)"
    sudo -n launchctl kickstart -k "system/$label"
  elif [[ -n "$pattern" ]] && pgrep -u "$(id -u)" -f "$pattern" >/dev/null; then
    echo "$label: stopping $(pgrep -u "$(id -u)" -f "$pattern" | tr '\n' ' ')— launchd restarts it"
    pkill -TERM -u "$(id -u)" -f "$pattern"
  else
    # Not running: it crashed (e.g. a broken jar that activate.sh is rolling back from), and the
    # plists' KeepAlive (SuccessfulExit=false, ThrottleInterval 30) relaunches it on its own.
    echo "$label: not running; waiting for launchd's KeepAlive to start it (or run:" \
      "sudo launchctl kickstart -k system/$label)"
  fi
elif [[ -f "$HOME/Library/LaunchAgents/$label.plist" ]]; then
  echo "$label: kickstart (login agent)"
  launchctl kickstart -k "gui/$(id -u)/$label"
elif [[ -n "$fallback" ]]; then
  echo "$label: not under launchd — running $fallback"
  $fallback
else
  echo "$label is not installed under launchd. Install its plist (see the plist's header)." >&2
  exit 1
fi

# A planned restart (a deploy, a rollback, restart.sh): recorded for node exporter's textfile
# collector as restart_*{service} (the launchd label without net.blantz., e.g. ai-router: the
# alert matches it to the service's Prometheus job), so the "Service restarting" alert counts only
# restarts nothing explains (git-agent#25). The labels were com.lantz.* until 2026-12-23; the
# prefix here stayed behind then, and every deploy on defiant counted as unexplained.
python3 "$(cd "$(dirname "$0")" && pwd)/monitoring/textfile_event.py" restart "service=${label#net.blantz.}" ok || true

for pid in $old_pids; do
  for _ in $(seq 1 60); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
done

for _ in $(seq 1 $((timeout_s / 2))); do
  sleep 2
  if /usr/bin/curl -fs -o /dev/null --max-time 2 "$health"; then
    echo "$label is up ($health)"
    exit 0
  fi
done
echo "$label did not answer $health within ${timeout_s}s" >&2
exit 1
