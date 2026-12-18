#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Planned downtime: silence the cluster's alerts for a while (Grafana silences).

    ops/maintenance.py start <duration> [<host>|all] [reason…]   e.g. start 20m defiant macOS update
    ops/maintenance.py list                                     the silences that are on
    ops/maintenance.py end [<id>|all]                           end one early, or every one of ours

A silence matches every alert of one host (the `host` label: defiant, mini3, nas, m2max, ultra64,
shuttle, mini1, mini2) or, with `all`, of the whole cluster (`cluster=private-ai`). While it is on, those alerts
send no mail and don't reach git-agent's diagnose webhook, so no issue is opened for them. It ends
by itself after <duration> (`20m`, `1h`, `1h30m`; at most 12h), so monitoring can't stay off by
mistake. An alert still firing when it ends is sent then; one that resolved meanwhile is never sent.

Use it before a reboot, an OS update or work that takes a host down. Not for deploys: a deploy
restarts one service, and the "Deploy rolled back or failed" alert should still reach you.

The defiant silence covers the Ollama-node alerts too: they are measured by the router on defiant
(host=defiant), which is down with it.

Token: ~/.config/grafana/token (an Admin service account; never printed).
"""

import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

GRAFANA = os.environ.get("GRAFANA_URL", "http://10.0.0.254:3340")
TOKEN_FILE = Path(os.environ.get("GRAFANA_TOKEN_FILE", Path.home() / ".config/grafana/token"))
API = "/api/alertmanager/grafana/api/v2"
CREATED_BY = "ops/maintenance.py"
MAX = datetime.timedelta(hours=12)


def api(method, path, body=None):
    req = urllib.request.Request(
        GRAFANA + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + TOKEN_FILE.read_text().strip(),
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            text = r.read().decode()
            return json.loads(text) if text else None
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path}: HTTP {e.code} {e.read().decode()[:300]}") from e


def duration(text):
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?", text.strip().lower())
    if not m or not any(m.groups()):
        raise SystemExit(f"not a duration: {text!r} (use 20m, 1h or 1h30m)")
    d = datetime.timedelta(hours=int(m.group(1) or 0), minutes=int(m.group(2) or 0))
    if d <= datetime.timedelta(0) or d > MAX:
        raise SystemExit(f"{text}: the duration must be more than 0 and at most 12h")
    return d


def stamp(t):
    return t.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def local(text):
    t = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.astimezone().strftime("%H:%M")


def start(args):
    if not args:
        raise SystemExit(__doc__)
    length = duration(args[0])
    target = args[1] if len(args) > 1 else "all"
    reason = " ".join(args[2:]) or "planned maintenance"
    matcher = ({"name": "cluster", "value": "private-ai"} if target == "all"
               else {"name": "host", "value": target})
    now = datetime.datetime.now(datetime.timezone.utc)
    body = {"matchers": [dict(matcher, isRegex=False, isEqual=True)],
            "startsAt": stamp(now), "endsAt": stamp(now + length),
            "createdBy": CREATED_BY, "comment": f"{target}: {reason}"}
    sid = api("POST", API + "/silences", body)["silenceID"]
    print(f"silenced {'the whole cluster' if target == 'all' else target} until "
          f"{(now + length).astimezone().strftime('%H:%M')} ({args[0]}): {reason}")
    print(f"id {sid}; end it early with: ops/maintenance.py end {sid}")


def ours():
    return [s for s in api("GET", API + "/silences") or []
            if s.get("createdBy") == CREATED_BY and s["status"]["state"] == "active"]


def list_():
    active = ours()
    if not active:
        print("no maintenance silence is on")
    for s in active:
        print(f"{s['id']}  until {local(s['endsAt'])}  {s.get('comment', '')}")


def end(args):
    which = args[0] if args else "all"
    ids = [s["id"] for s in ours()] if which == "all" else [which]
    if not ids:
        print("no maintenance silence is on")
    for sid in ids:
        api("DELETE", f"{API}/silence/{sid}")
        print(f"ended {sid}")


def main(argv):
    if argv[:1] == ["start"]:
        start(argv[1:])
    elif argv == ["list"]:
        list_()
    elif argv[:1] == ["end"]:
        end(argv[1:])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
