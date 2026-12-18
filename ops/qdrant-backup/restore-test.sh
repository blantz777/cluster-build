#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Monthly restore test (cluster-build#45): a backup nobody has restored is a hope. This uploads a
# collection's newest snapshot from ~/ai-env/qdrant-backups into a scratch collection on the NAS
# (restoretest_<collection>, never the live one), checks that its point count equals the count
# backup.sh wrote beside the snapshot, and deletes the scratch collection again. The result is
# recorded as qdrant_restore_test_*{collection} (ok / failed), which the "Qdrant restore test
# failed" alert reads.
#
#   restore-test.sh [collection]   default: one collection a month, in turn (month number modulo
#                                  the number of collections that have a snapshot here)
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
QDRANT="${QDRANT_URL:-http://10.0.0.254:6333}"
ROOT="${ROOT:-$HOME/ai-env/qdrant-backups}"
KEY_FILE="${KEY_FILE:-$HOME/.config/qdrant/api-key}"
CURL=/usr/bin/curl   # the PATH curl (MacPorts) is blocked from the LAN by Local Network privacy

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
api() { "$CURL" -sS --fail-with-body -H "api-key: $(cat "$KEY_FILE")" "$@"; }
points_of() { /usr/bin/python3 -c 'import json,sys;print(json.load(sys.stdin)["result"]["points_count"])'; }
metric() { python3 "$HERE/../monitoring/textfile_event.py" qdrant_restore_test "collection=$1" "$2" "${3:-}" || true; }

c=${1:-}
if [[ -z $c ]]; then
  # The collections backed up in the last three days, not the old versions kept for rollback.
  have=()
  for dir in "$ROOT"/*/; do
    [[ -n $(find "$dir" -name '*.snapshot' -mtime -3 2>/dev/null | head -1) ]] && have+=("$(basename "$dir")")
  done
  [[ ${#have[@]} -gt 0 ]] || { log "no recent snapshot under $ROOT"; metric none failed 0; exit 1; }
  c=${have[$(( 10#$(date +%m) % ${#have[@]} ))]}
fi

started=$(date +%s)
scratch="restoretest_$c"
fail() { log "$c: restore test FAILED: $*"; api -X DELETE "$QDRANT/collections/$scratch?wait=true" > /dev/null 2>&1; metric "$c" failed $(($(date +%s) - started)); exit 1; }
snap=$(find "$ROOT/$c" -name '*.snapshot' 2>/dev/null | sort | tail -1)
[[ -n $snap && -s $snap.points ]] || fail "no snapshot with a .points file in $ROOT/$c"
want=$(cat "$snap.points")

log "restoring $(basename "$snap") ($want points) into $scratch"
api -X DELETE "$QDRANT/collections/$scratch?wait=true" > /dev/null 2>&1   # a leftover of a failed run
api -X POST "$QDRANT/collections/$scratch/snapshots/upload?priority=snapshot&wait=true" \
  --max-time 7200 -F "snapshot=@$snap" > /dev/null || fail "upload refused"
got=$(api "$QDRANT/collections/$scratch" | points_of) || fail "can't read the scratch collection"
[[ $got == "$want" ]] || fail "restored $got points, the snapshot had $want"
api -X DELETE "$QDRANT/collections/$scratch?wait=true" > /dev/null || fail "can't delete the scratch collection"
log "$c: restored $got points, as backed up; scratch collection deleted"
metric "$c" ok $(($(date +%s) - started))
