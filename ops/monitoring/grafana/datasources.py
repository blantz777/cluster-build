#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Grafana's Loki and Tempo data sources, linked to each other (Ai-router#1 phase G).

    GRAFANA_URL=… GRAFANA_TOKEN_FILE=… ops/monitoring/grafana/datasources.py   (install.sh runs it)

Creates or updates, by uid:
- `loki` (http://loki:3100, Grafana's container network): a log line's `trace_id` (structured
  metadata, set by Alloy from Spring's `[traceId-spanId]`) links to the trace in Tempo;
- `tempo` (http://tempo:3200): a span links to its service's log lines in Loki that carry its
  trace id, within five minutes of it.
"""

import json
import os
import urllib.request
from pathlib import Path

GRAFANA = os.environ.get("GRAFANA_URL", "http://10.0.1.253:3340")
TOKEN_FILE = Path(os.environ.get("GRAFANA_TOKEN_FILE", Path.home() / ".config/grafana/token"))
# Where Grafana itself reaches them: loopback on mini2 (host networking; phase 8 of
# docs/Container_Hosts_Plan.md). On the Synology they were the Docker network's names,
# http://loki:3100 and http://tempo:3200.
LOKI_URL = os.environ.get("LOKI_URL", "http://127.0.0.1:3100")
TEMPO_URL = os.environ.get("TEMPO_URL", "http://127.0.0.1:3200")

SOURCES = [
    {
        "uid": "loki",
        "name": "Loki",
        "type": "loki",
        "url": LOKI_URL,
        "access": "proxy",
        "jsonData": {
            "maxLines": 1000,
            "derivedFields": [
                {
                    "name": "trace",
                    "matcherType": "label",
                    "matcherRegex": "trace_id",
                    "datasourceUid": "tempo",
                    "url": "${__value.raw}",
                    "urlDisplayLabel": "Trace",
                }
            ],
        },
    },
    {
        "uid": "tempo",
        "name": "Tempo",
        "type": "tempo",
        "url": TEMPO_URL,
        "access": "proxy",
        "jsonData": {
            "tracesToLogsV2": {
                "datasourceUid": "loki",
                "spanStartTimeShift": "-5m",
                "spanEndTimeShift": "5m",
                "filterByTraceID": True,
                "tags": [{"key": "service.name", "value": "service"}],
            },
            "nodeGraph": {"enabled": True},
            "search": {"hide": False},
        },
    },
]


def api(method, path, body=None):
    req = urllib.request.Request(
        GRAFANA + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + TOKEN_FILE.read_text().strip(),
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req) as r:
            return r.status
    except urllib.error.HTTPError as e:
        if method == "GET" and e.code == 404:
            return 404
        raise SystemExit(f"{method} {path}: HTTP {e.code} {e.read().decode()[:300]}") from e


def main():
    for ds in SOURCES:
        path = "/api/datasources/uid/" + ds["uid"]
        if api("GET", path) == 404:
            api("POST", "/api/datasources", ds)
            print("created data source", ds["uid"], "->", ds["url"])
        else:
            api("PUT", path, ds)
            print("data source", ds["uid"], "->", ds["url"], "(updated)")


if __name__ == "__main__":
    main()
