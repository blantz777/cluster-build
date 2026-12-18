#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Puts the Prometheus data source and the dashboards into Grafana on the Synology (enhancement #7).
# Usage: ops/monitoring/grafana/install.sh
#
# Uses the Grafana HTTP API with a service-account token (Admin) read from
# ~/.config/grafana/token (mode 600; never echoed). The data source pointing at mini3's
# Prometheus is reused if one exists, else created with uid "prometheus". Each *-dashboard.json
# here is uploaded with that data source and overwrites the copy in Grafana: edit them here.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
GRAFANA=${GRAFANA_URL:-http://10.0.0.254:3340}
PROM=${PROMETHEUS_URL:-http://10.0.1.248:9090}
TOKEN_FILE=${GRAFANA_TOKEN_FILE:-$HOME/.config/grafana/token}
CURL=/usr/bin/curl   # MacPorts curl is blocked by Local Network privacy for LAN hosts

[ -r "$TOKEN_FILE" ] || { echo "no Grafana token in $TOKEN_FILE" >&2; exit 1; }
HDR=$(mktemp)
trap 'rm -f "${HDR:?}"' EXIT
chmod 600 "$HDR"
printf 'Authorization: Bearer %s\nContent-Type: application/json\n' "$(cat "$TOKEN_FILE")" > "$HDR"
api() { "$CURL" -sS -f -H @"$HDR" "$@"; }

UID_=$(api "$GRAFANA/api/datasources" | PROM="$PROM" python3 -c '
import json, os, sys
want = os.environ["PROM"].rstrip("/")
for d in json.load(sys.stdin):
    if d.get("type") == "prometheus" and d.get("url", "").rstrip("/") == want:
        print(d["uid"]); break')
if [ -z "$UID_" ]; then
  UID_=prometheus
  api -X POST "$GRAFANA/api/datasources" --data "{\"name\":\"Prometheus (mini3)\",\"type\":\"prometheus\",\"uid\":\"$UID_\",\"url\":\"$PROM\",\"access\":\"proxy\",\"isDefault\":true,\"jsonData\":{\"timeInterval\":\"15s\"}}" > /dev/null
  echo "created data source $UID_ -> $PROM"
else
  echo "data source $UID_ -> $PROM (kept)"
fi

for f in "$HERE"/*-dashboard.json; do
  DS="$UID_" python3 - "$f" > "${HDR}.body" <<'EOF'
import json, os, sys
dash = json.loads(open(sys.argv[1]).read().replace("${DS_PROMETHEUS}", os.environ["DS"]))
dash.pop("id", None)
print(json.dumps({"dashboard": dash, "overwrite": True, "message": "ops/monitoring/grafana"}))
EOF
  api -X POST "$GRAFANA/api/dashboards/db" --data @"${HDR}.body" | python3 -c '
import json, sys; d = json.load(sys.stdin); print("dashboard", d.get("status"), d.get("url"))'
  rm -f "${HDR}.body"
done

# Ai-router#1 phase F: alert rules, the email contact point and the notification policy.
GRAFANA_DS="$UID_" GRAFANA_URL="$GRAFANA" GRAFANA_TOKEN_FILE="$TOKEN_FILE" python3 "$HERE/alerts.py" --install

# Ai-router#1 phase G: the Loki and Tempo data sources, linked to each other.
GRAFANA_URL="$GRAFANA" GRAFANA_TOKEN_FILE="$TOKEN_FILE" python3 "$HERE/datasources.py"
