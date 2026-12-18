#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Keeps the last few deployed jars of a service and switches between them. Runs locally or on
# another host through `ssh host bash -s -- <args> < release.sh` (ingest-watcher on mini3).
#
#   release.sh save     <releases-dir> <active-jar> <new-jar> <tag>
#   release.sh rollback <releases-dir> <active-jar> [--drop]
#   release.sh list     <releases-dir>
#
# save: copies <new-jar> to <releases-dir>/<yyyyMMdd-HHmmss>-<tag>.jar, makes it current and puts it
#   at <active-jar> (the path run.sh starts). The first save also keeps the jar that was running as
#   a "pre" release, so there is always something to go back to. Keeps the newest $KEEP (3).
# rollback: makes the release before the current one current and puts it at <active-jar>; run it
#   again to go further back. --drop also deletes the release it left (activate.sh passes it after
#   a failed deploy, so a broken jar is never picked by a later rollback or keeps a slot).
# The active jar is replaced with a rename, never overwritten in place, so a running JVM keeps
# reading its own file until the restart.
set -euo pipefail

cmd=${1:?usage: release.sh save|rollback|list ...}
dir=${2:?releases dir required}
KEEP=${KEEP:-3}
mkdir -p "$dir"

# shellcheck disable=SC2010 # release names are ours: yyyyMMdd-HHmmss-<tag>.jar
releases() { ls -1 "$dir" | grep -E '^[0-9]{8}-[0-9]{6}-.*\.jar$' | sort || true; }
current() { cat "$dir/current" 2>/dev/null || true; }

activate() { # <release file name> <active jar>
  cp "$dir/$1" "$2.new"
  mv -f "$2.new" "$2"
  echo "$1" > "$dir/current"
  echo "release: $(basename "$2") is now $1"
}

case $cmd in
  save)
    active=${3:?active jar required}; new=${4:?new jar required}; tag=${5:?tag required}
    stamp=$(date +%Y%m%d-%H%M%S)
    if [[ -z $(releases) && -f $active ]]; then
      cp "$active" "$dir/$(date -r "$active" +%Y%m%d-%H%M%S)-pre.jar"
      echo "release: kept the running jar as $(date -r "$active" +%Y%m%d-%H%M%S)-pre.jar"
    fi
    name="$stamp-$tag.jar"
    cp "$new" "$dir/$name"
    activate "$name" "$active"
    count=$(releases | wc -l | tr -d ' ')
    if (( count > KEEP )); then
      for f in $(releases | head -n $((count - KEEP))); do rm -f "$dir/$f"; echo "release: removed old $f"; done
    fi
    ;;
  rollback)
    active=${3:?active jar required}
    cur=$(current)
    prev=$(releases | awk -v c="$cur" '$0 == c { print p; exit } { p = $0 }')
    if [[ -z $cur || -z $prev ]]; then
      echo "release: nothing older than '${cur:-none}' in $dir" >&2
      exit 1
    fi
    activate "$prev" "$active"
    if [[ ${4:-} == --drop ]]; then rm -f "$dir/$cur"; echo "release: deleted the failed $cur"; fi
    ;;
  list)
    cur=$(current)
    for f in $(releases); do [[ $f == "$cur" ]] && echo "* $f" || echo "  $f"; done
    ;;
  *) echo "release.sh: unknown command $cmd" >&2; exit 2 ;;
esac
