#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Gets mini2 ready for the monitoring stack (phase 8 of docs/Container_Hosts_Plan.md), from
# defiant, and starts nothing:
#   ops/monitoring/mini2/prepare.sh
# Makes /srv/ai/{grafana,loki,tempo}/data and copies Loki's and Tempo's config (ops/monitoring/loki,
# tempo) to /srv/ai/{loki,tempo}. Checks that the secrets are there; they are yours, made by hand:
#   /srv/ai/secrets/grafana/{smtp-user,smtp-from,smtp-password}, mode 600, owner ai
# The stack itself (ops/containers/mini2/monitoring/compose.yml) is created in Dockhand by pasting
# it. Data copied over from the Synology goes in the data folders before the first start. Rerun
# after changing Loki's or Tempo's config, then restart that container in Dockhand.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OPS=$(cd "$HERE/../.." && pwd)
HOST=mini2
ADDR=$(awk -v h="$HOST" '$1 == h { print $2 }' "$OPS/containers/hosts")
[[ -n $ADDR ]] || { echo "prepare.sh: no host '$HOST' in ops/containers/hosts" >&2; exit 2; }
SSH=(ssh -o BatchMode=yes "ai@$ADDR")

"${SSH[@]}" 'mkdir -p /srv/ai/grafana/data /srv/ai/loki/data /srv/ai/tempo/data'
scp -q -o BatchMode=yes "$OPS/monitoring/loki/loki.yaml" "ai@$ADDR:/srv/ai/loki/loki.yaml"
scp -q -o BatchMode=yes "$OPS/monitoring/tempo/tempo.yaml" "ai@$ADDR:/srv/ai/tempo/tempo.yaml"
echo "folders and config are in place on $HOST"
missing=0
for f in smtp-user smtp-from smtp-password; do
  if ! "${SSH[@]}" "test -s /srv/ai/secrets/grafana/$f"; then
    echo "missing /srv/ai/secrets/grafana/$f (make it by hand, mode 600, owner ai)" >&2
    missing=1
  fi
done
[[ $missing == 0 ]] && echo "secrets are there" || exit 1
