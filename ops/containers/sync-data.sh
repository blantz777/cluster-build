#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Before the cutover only (docs/Container_Hosts_Plan.md, phase 6): makes what the apps keep on a
# container host the same as on defiant, where the originals still serve the public.
#
#   sync-data.sh [app...]       default: every app below that has a stack
#
# Copies ~/ai-env/<app>/<what it keeps> to /srv/ai/<app>/ on the app's host with rsync --delete,
# then restarts the app's container if it runs, so it reads the copy. defiant's files are only
# read. Run it once when the containers are first started and once more just before Apache is
# pointed at the host, so nothing made in between is lost.
#
# It REFUSES an app whose cluster.<app>.url in config/cluster.properties no longer names defiant:
# after the cutover the container's data is the real one, and this would overwrite it.
set -euo pipefail
OPS="$(cd "$(dirname "$0")/.." && pwd)"
C=$OPS/containers
PROPS=$OPS/../config/cluster.properties

kept() { # what an app keeps, relative to its home
  case $1 in
    music-maker) echo "songs shows makers demo-day reports records" ;;
    poster-maker) echo "posters makers demo-day reports records" ;;
    spot-the-difference) echo "puzzles" ;;
    spock) echo "conversations" ;;
    *) echo "" ;;
  esac
}

apps=("$@")
[[ ${#apps[@]} -gt 0 ]] || apps=(music-maker poster-maker spot-the-difference)
rc=0
for app in "${apps[@]}"; do
  what=$(kept "$app")
  [[ -n $what ]] || { echo "sync-data: $app keeps nothing"; continue; }
  stack=$(find "$C" -mindepth 3 -maxdepth 3 -path "*/$app/compose.yml" | head -1)
  [[ -n $stack ]] || { echo "sync-data: no stack for $app" >&2; rc=1; continue; }
  host=$(basename "$(dirname "$(dirname "$stack")")")
  addr=$(awk -v h="$host" '$1 == h { print $2 }' "$C/hosts")
  url=$(sed -n "s/^cluster\.$app\.url=//p" "$PROPS")
  if [[ $url != *defiant* ]]; then
    echo "sync-data: REFUSED for $app: cluster.$app.url is $url, so $host has the real data now" >&2
    rc=1
    continue
  fi
  echo "sync-data: $app: defiant -> $host ($addr)"
  ssh -o BatchMode=yes "ai@$addr" "mkdir -p /srv/ai/$app"
  for item in $what; do
    src=$HOME/ai-env/$app/$item
    if [[ -d $src ]]; then
      # shows/tmp holds uploads still waiting to be made into a show: nothing to keep.
      rsync -a --delete --exclude '/tmp/' -e 'ssh -o BatchMode=yes' "$src/" "ai@$addr:/srv/ai/$app/$item/"
    elif [[ -f $src ]]; then
      rsync -a -e 'ssh -o BatchMode=yes' "$src" "ai@$addr:/srv/ai/$app/$item"
    fi
  done
  ssh -o BatchMode=yes "ai@$addr" "du -sh /srv/ai/$app | cut -f1; if docker ps -q -f name=^$app\$ | grep -q .; then docker restart $app >/dev/null && echo restarted; fi"
done
exit $rc
