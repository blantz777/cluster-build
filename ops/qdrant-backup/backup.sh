#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Nightly backup of Qdrant's collections (cluster-build#7, #45): Qdrant runs on the NAS, so a
# snapshot left there is no backup. For each collection this asks Qdrant for a snapshot, downloads
# it to defiant, checks its SHA-256 against Qdrant's, deletes it from the NAS and keeps the newest
# $KEEP here, beside a .points file with the point count at that moment (restore-test.sh checks a
# restore against it). One collection failing does not stop the others; the exit status is 1 then.
# Which collections: every alias's target (documents -> documents_v4), every collection declared in
# cluster.properties (ingest-watcher#12: cluster.rag.collections.*, read by ops/qdrant/declared.py,
# whether or not its alias exists or names that version) plus $EXTRA (bible, code_v3). A declared
# collection that Qdrant does not have FAILS the run: a backup that covers less than the
# configuration says must not look healthy (cluster-build#45).
# Each run records qdrant_backup_*{collection} (ops/monitoring/textfile_event.py), which the
# "Qdrant backup old" alert reads. Restore: README.md.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
QDRANT="${QDRANT_URL:-http://10.0.0.254:6333}"
ROOT="${ROOT:-$HOME/ai-env/qdrant-backups}"
EXTRA="${EXTRA:-bible code_v3}"
KEEP="${KEEP:-3}"
KEY_FILE="${KEY_FILE:-$HOME/.config/qdrant/api-key}"
CURL=/usr/bin/curl   # the PATH curl (MacPorts) is blocked from the LAN by Local Network privacy

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
api() { "$CURL" -sS --fail-with-body -H "api-key: $(cat "$KEY_FILE")" "$@"; }
json() { /usr/bin/python3 -c "import json,sys;d=json.load(sys.stdin);print($1)"; }
metric() { python3 "$HERE/../monitoring/textfile_event.py" qdrant_backup "collection=$1" "$2" "${3:-}" || true; }

# The collections to back up, each once: COLLECTIONS when set, else the aliases' targets, the
# declared collections and $EXTRA.
collections() {
  if [[ -n "${COLLECTIONS:-}" ]]; then echo "$COLLECTIONS"; return; fi
  local targets declared
  targets=$(api "$QDRANT/aliases" | json '" ".join(a["collection_name"] for a in d["result"]["aliases"])') || return 1
  declared=$(python3 "$HERE/../qdrant/declared.py" collections) || return 1
  # shellcheck disable=SC2086 # three lists of names, split on purpose
  printf '%s\n' $targets $declared $EXTRA | awk 'NF && !seen[$0]++' | tr '\n' ' '
}

# backup_one <collection>: the steps above; returns 1 on any failure, leaving the NAS copy if the
# checksum failed.
backup_one() {
  local c=$1 dest="$ROOT/$1" created name sum part got points
  mkdir -p "$dest"
  log "snapshot of $c on $QDRANT"
  created=$(api -X POST "$QDRANT/collections/$c/snapshots?wait=true" --max-time 7200) || return 1
  name=$(printf '%s' "$created" | json 'd["result"]["name"]') || return 1
  sum=$(printf '%s' "$created" | json 'd["result"].get("checksum") or ""') || return 1
  points=$(api "$QDRANT/collections/$c" | json 'd["result"]["points_count"]') || return 1
  log "created $name ($points points); downloading"
  part="$dest/$name.part"
  api -o "$part" --max-time 7200 "$QDRANT/collections/$c/snapshots/$name" || { rm -f "$part"; return 1; }
  if [[ -n "$sum" ]]; then
    got=$(shasum -a 256 "$part" | cut -d' ' -f1)
    if [[ "$got" != "$sum" ]]; then
      log "checksum mismatch ($got, Qdrant said $sum); keeping the snapshot on the NAS"
      rm -f "$part"
      return 1
    fi
  fi
  mv "$part" "$dest/$name"
  echo "$points" > "$dest/$name.points"
  log "saved $dest/$name ($(du -h "$dest/$name" | cut -f1)); deleting it from the NAS"
  api -X DELETE "$QDRANT/collections/$c/snapshots/$name?wait=true" > /dev/null || return 1
  # Keep the newest $KEEP snapshots here; leftover .part files of failed runs go too.
  find "$dest" -name '*.part' -mmin +600 -delete
  ls -1t "$dest"/*.snapshot 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do
    log "removing old $old"
    rm -f "$old" "$old.points"
  done
}

list=$(collections) || { log "can't list the collections"; exit 1; }
rc=0
for c in $list; do
  started=$(date +%s)
  if backup_one "$c"; then
    metric "$c" ok $(($(date +%s) - started))
  else
    log "$c: FAILED"
    metric "$c" failed $(($(date +%s) - started))
    rc=1
  fi
done
log "done (rc=$rc)"
exit $rc
