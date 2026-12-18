#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs (or updates) Alloy on a container host as a container of its own, from defiant:
#   ops/monitoring/alloy/container/install.sh mini1
# Copies common.alloy (the pipelines, with the host's name put in) and containers.alloy to
# /srv/ai/alloy/config and compose.yml to /srv/ai/stacks/alloy, then starts or recreates it.
# Rerun after changing any of them.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
HOST=${1:?usage: install.sh <host> (a name in ops/containers/hosts)}
ADDR=$(awk -v h="$HOST" '$1 == h { print $2 }' "$HERE/../../../containers/hosts")
[[ -n $ADDR ]] || { echo "install.sh: no host '$HOST' in ops/containers/hosts" >&2; exit 2; }
TMP=$(mktemp -d)
trap 'rm -rf "${TMP:?}"' EXIT
sed -e "s|__HOST__|$HOST|g" "$HERE/../common.alloy" > "$TMP/common.alloy"

ssh -o BatchMode=yes "ai@$ADDR" 'mkdir -p /srv/ai/alloy/config /srv/ai/alloy/data /srv/ai/stacks/alloy &&
  printf "AI_UID=%s\nDOCKER_GID=%s\n" "$(id -u)" "$(getent group docker | cut -d: -f3)" > /srv/ai/stacks/alloy/.env'
scp -q -o BatchMode=yes "$TMP/common.alloy" "$HERE/containers.alloy" "ai@$ADDR:/srv/ai/alloy/config/"
scp -q -o BatchMode=yes "$HERE/compose.yml" "ai@$ADDR:/srv/ai/stacks/alloy/compose.yml"
ssh -o BatchMode=yes "ai@$ADDR" 'cd /srv/ai/stacks/alloy && docker compose pull -q &&
  docker compose up -d --force-recreate 2>&1 | tail -2 && sleep 8 &&
  docker ps --filter name=^alloy$ --format "{{.Names}} {{.Status}}" &&
  docker logs alloy 2>&1 | grep -i -e "level=error" -e "level=warn" | tail -5'
echo "Alloy runs on $HOST; in Grafana: {host=\"$HOST\"}"
