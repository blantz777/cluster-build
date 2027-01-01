#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Nightly backup of what the container hosts keep (docs/Container_Hosts_Plan.md, phase 5).
# On defiant ~/ai-env/<app> is in Time Machine; on the Minis nothing is. This pulls each host's
# /srv/ai (songs, slideshows, posters, puzzles, makers' keys, and the stacks' tags) to
# ~/ai-env/container-backup/<host>/ on defiant, which Time Machine then keeps with its history.
#
#   backup.sh [host...]      default: every host in ../hosts
#
# Left out: /srv/ai/secrets (defiant has them in ~/.config/ai-secrets), /srv/ai/fonts (defiant's own,
# ops/containers/fonts.sh) and the apps' tmp folders.
# The copy mirrors the host (rsync --delete), so a file deleted there goes here the next night;
# an older day is Time Machine's. A host that can't be reached, or whose /srv/ai has no stacks
# folder (a wrong or empty disk), is skipped with an error and its last copy is left alone.
# Restore: rsync -a ~/ai-env/container-backup/<host>/<app>/ ai@<address>:/srv/ai/<app>/, then
# ops/container-deploy.sh <app>.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OPS="$(cd "$HERE/../.." && pwd)"
DEST=${DEST:-$HOME/ai-env/container-backup}
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
metric() { python3 "$OPS/monitoring/textfile_event.py" container_backup "host=$1" "$2" "$3" || true; }

hosts=("$@")
if [[ ${#hosts[@]} -eq 0 ]]; then
  while read -r name _; do
    [[ -n $name && $name != \#* ]] && hosts+=("$name")
  done < "$HERE/../hosts"
fi
rc=0
for host in "${hosts[@]}"; do
  addr=$(awk -v h="$host" '$1 == h { print $2 }' "$HERE/../hosts")
  [[ -n $addr ]] || { log "$host: not in ops/containers/hosts"; rc=1; continue; }
  started=$(date +%s)
  if ! ssh -n -o BatchMode=yes -o ConnectTimeout=10 "ai@$addr" 'test -d /srv/ai/stacks'; then
    # mini2 has no stacks until phase 7; say so without calling it a failure of a backup.
    log "$host: no /srv/ai/stacks there (or not reachable); nothing copied"
    [[ -d $DEST/$host ]] && { metric "$host" failed 0; rc=1; }
    continue
  fi
  mkdir -p "$DEST/$host"
  # Alloy rewrites positions.yml through a short-lived .positions.yml<number> every few seconds.
  # rsync exits 24 when a file it listed is gone before it is copied: everything that still
  # existed was copied, so that is a finished backup, said in the log.
  rsync -a --delete --exclude '/secrets/' --exclude '/fonts/' --exclude '/loki/data/' --exclude '/tempo/data/' --exclude '/*/tmp/' --exclude '/*/shows/tmp/' \
    --exclude '/alloy/data/**/.positions.yml*' \
    -e 'ssh -o BatchMode=yes -o ConnectTimeout=10' "ai@$addr:/srv/ai/" "$DEST/$host/"
  copied=$?
  if [[ $copied -eq 24 ]]; then
    log "$host: some files vanished on the host while they were copied (rsync 24); the rest is copied"
    copied=0
  fi
  if [[ $copied -eq 0 ]]; then
    log "$host: copied, $(du -sh "$DEST/$host" | cut -f1) in $DEST/$host"
    metric "$host" ok "$(($(date +%s) - started))"
  else
    log "$host: rsync FAILED ($copied)"
    metric "$host" failed "$(($(date +%s) - started))"
    rc=1
  fi
done
exit $rc
