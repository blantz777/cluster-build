#!/bin/bash
# Nightly backup of Qdrant's live documents collection (cluster-build#7): Qdrant runs on the NAS, so a
# snapshot left there is no backup. This asks Qdrant for a snapshot, downloads it to defiant,
# checks its SHA-256 against Qdrant's, deletes it from the NAS and keeps the newest $KEEP here.
# code_v1 is left out: the router rebuilds it in minutes. Restore: README.md.
set -euo pipefail

QDRANT="${QDRANT_URL:-http://10.0.0.254:6333}"
COLLECTION="${COLLECTION:-documents_v3}"
DEST="${DEST:-$HOME/ai-env/qdrant-backups/$COLLECTION}"
KEEP="${KEEP:-3}"
KEY_FILE="${KEY_FILE:-$HOME/.config/qdrant/api-key}"
CURL=/usr/bin/curl   # the PATH curl (MacPorts) is blocked from the LAN by Local Network privacy

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
api() { "$CURL" -sS --fail-with-body -H "api-key: $(cat "$KEY_FILE")" "$@"; }

mkdir -p "$DEST"
log "snapshot of $COLLECTION on $QDRANT"
created=$(api -X POST "$QDRANT/collections/$COLLECTION/snapshots?wait=true" --max-time 7200)
name=$(printf '%s' "$created" | /usr/bin/python3 -c 'import json,sys;print(json.load(sys.stdin)["result"]["name"])')
sum=$(printf '%s' "$created" | /usr/bin/python3 -c 'import json,sys;print(json.load(sys.stdin)["result"].get("checksum") or "")')
log "created $name; downloading"
part="$DEST/$name.part"
api -o "$part" --max-time 7200 "$QDRANT/collections/$COLLECTION/snapshots/$name"
if [[ -n "$sum" ]]; then
  got=$(shasum -a 256 "$part" | cut -d' ' -f1)
  if [[ "$got" != "$sum" ]]; then
    log "checksum mismatch ($got, Qdrant said $sum); keeping the snapshot on the NAS"
    rm -f "$part"
    exit 1
  fi
fi
mv "$part" "$DEST/$name"
log "saved $DEST/$name ($(du -h "$DEST/$name" | cut -f1)); deleting it from the NAS"
api -X DELETE "$QDRANT/collections/$COLLECTION/snapshots/$name?wait=true" > /dev/null

# Keep the newest $KEEP snapshots here; leftover .part files of failed runs go too.
find "$DEST" -name '*.part' -mmin +600 -delete
ls -1t "$DEST"/*.snapshot 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do
  log "removing old $old"
  rm -f "$old"
done
log "done"
