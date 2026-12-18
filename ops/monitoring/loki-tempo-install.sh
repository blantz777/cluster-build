#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Puts Loki's and Tempo's config on the Synology (Ai-router#1 phase G).
# Usage: ops/monitoring/loki-tempo-install.sh
#
# Copies loki/loki.yaml and tempo/tempo.yaml to /volume1/docker/grafana/{loki,tempo}/ and makes
# their data folders (owned by the NAS user, uid 1026, which the containers run as). The
# containers are the `loki` and `tempo` services of the Dockhand stack synology-dashboard
# (loki-tempo.compose.yml is the copy in git): after a config change, restart them in Dockhand.
# Then grafana/install.sh adds the Loki and Tempo data sources.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
NAS=${NAS_HOST:-synology}
DIR=/volume1/docker/grafana

ssh -o BatchMode=yes "$NAS" "mkdir -p $DIR/loki/data $DIR/tempo/data"
scp -q -O "$HERE/loki/loki.yaml" "$NAS:$DIR/loki/loki.yaml"
scp -q -O "$HERE/tempo/tempo.yaml" "$NAS:$DIR/tempo/tempo.yaml"
ssh -o BatchMode=yes "$NAS" "chmod 644 $DIR/loki/loki.yaml $DIR/tempo/tempo.yaml; ls -l $DIR/loki $DIR/tempo"
for url in http://10.0.0.254:3100/ready http://10.0.0.254:3200/ready; do
  printf '%s: ' "$url"
  /usr/bin/curl -s -m 5 "$url" || printf 'no answer (is the container up?)'
  echo
done
