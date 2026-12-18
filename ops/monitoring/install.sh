#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs the monitoring config on mini3 and reloads Prometheus (enhancement #7).
# Usage: ops/monitoring/install.sh
#
# Copies prometheus.yml (with Ai-router's Qdrant API key put in) and blackbox.yml to
# /opt/prometheus on mini3, checks the config with the container's promtool, and reloads
# Prometheus (--web.enable-lifecycle). The containers themselves are the stack in compose.yml,
# run by the stack manager (/app/data/stacks/mini3/prometheus); a missing blackbox container
# is reported, not started.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
HOST=${MONITORING_HOST:-mini3}
PROM=${PROMETHEUS_URL:-http://10.0.1.248:9090}
CURL=/usr/bin/curl   # MacPorts curl is blocked by Local Network privacy for LAN hosts
QDRANT_KEY_FILE=${QDRANT_KEY_FILE:-$HOME/.config/qdrant/api-key}

"$HERE/gen-prometheus.py" --check

TMP=$(mktemp -d)
trap 'rm -rf "${TMP:?}"' EXIT
chmod 700 "$TMP"
KEY=$(tr -d '[:space:]' < "$QDRANT_KEY_FILE")
[ -n "$KEY" ] || { echo "no Qdrant API key in $QDRANT_KEY_FILE" >&2; exit 1; }
# The key goes into the copy only, never on a command line.
KEY="$KEY" python3 - "$HERE/prometheus.yml" "$TMP/prometheus.yml" <<'EOF'
import os, sys
text = open(sys.argv[1]).read().replace("__QDRANT_API_KEY__", os.environ["KEY"])
open(sys.argv[2], "w").write(text)
EOF
cp "$HERE/blackbox.yml" "$TMP/blackbox.yml"

# scp writes into the existing files, so the containers' single-file bind mounts see the change.
scp -q "$TMP/prometheus.yml" "$TMP/blackbox.yml" "$HOST:/opt/prometheus/"
ssh "$HOST" 'export PATH=/usr/local/bin:$PATH
  chmod 600 /opt/prometheus/prometheus.yml   # it holds the Qdrant key
  chmod 644 /opt/prometheus/blackbox.yml
  docker exec prometheus promtool check config /etc/prometheus/prometheus.yml
  docker ps --format "{{.Names}}" | grep -qx blackbox ||
    echo "NOTE: no blackbox container: update the stack from ops/monitoring/compose.yml" >&2'

"$CURL" -sf -X POST "$PROM/-/reload"
echo "Prometheus reloaded. Targets:"
/bin/sleep 20
"$CURL" -s "$PROM/api/v1/targets?state=active" | python3 -c '
import json, sys
for t in json.load(sys.stdin)["data"]["activeTargets"]:
    l = t["labels"]
    print("%-7s %-15s %s" % (t["health"], l.get("job"), l.get("service", l.get("instance"))))'
