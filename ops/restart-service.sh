#!/bin/bash
# Restarts one cluster service through launchd and waits until its health URL answers.
#
#   restart-service.sh <launchd-label> <health-url> [process-pattern] [fallback-command]
#
# - System daemon (/Library/LaunchDaemons/<label>.plist): `sudo -n launchctl kickstart -k`
#   when passwordless sudo is available; otherwise sends SIGTERM to the service's own process
#   (it runs as this user) and lets launchd's KeepAlive start it again.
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
    echo "$label: no passwordless sudo and no running process to stop; run:" >&2
    echo "  sudo launchctl kickstart -k system/$label" >&2
    exit 1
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
