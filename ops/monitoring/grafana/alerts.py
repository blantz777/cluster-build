#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Grafana alert rules, email contact point and notification policy (Ai-router#1 phase F).

    ops/monitoring/grafana/alerts.py --print        the rule group as JSON
    GRAFANA_DS=<uid> ops/monitoring/grafana/alerts.py --install   (install.sh runs this)

--install puts the rules in folder "Private AI" (uid private-ai), group "cluster", evaluated every
minute; makes contact point "email" whose address is `to` in the router's mailer settings
(~/ai-env/router/smtp.properties, read here, never written to git); makes contact point "diagnose",
a webhook to git-agent's /api/alerts with the token in ~/ai-env/git-agent/alerts-token (made here
when missing, mode 600; git-agent reads the same file), which turns each alert into an explained
issue (cluster-build#13); and sends every alert to both.
Grafana sends mail only once its own SMTP is configured (GF_SMTP_* on its container; see
ops/monitoring/README.md). Rules are installed editable in Grafana's UI, but the next install
overwrites them: edit them here.

Token: ~/.config/grafana/token (an Admin service account; never printed).
"""

import json
import os
import secrets
import sys
import urllib.request
from pathlib import Path

GRAFANA = os.environ.get("GRAFANA_URL", "http://10.0.1.253:3340")
TOKEN_FILE = Path(os.environ.get("GRAFANA_TOKEN_FILE", Path.home() / ".config/grafana/token"))
SMTP = Path(os.environ.get("MAILER_SETTINGS", Path.home() / "ai-env/router/smtp.properties"))
ALERTS_TOKEN = Path(os.environ.get("ALERTS_TOKEN_FILE", Path.home() / "ai-env/git-agent/alerts-token"))
DIAGNOSE_URL = os.environ.get("DIAGNOSE_URL", "http://10.0.0.247:8082/api/alerts")
FOLDER = {"uid": "private-ai", "title": "Private AI"}
GROUP = "cluster"

_STARTS = 'changes(process_start_time_seconds{job!~"prometheus|blackbox|node"}[1h])'
_PLANNED = ('sum by (job) (label_replace(changes(restart_last_timestamp_seconds[1h]),'
            ' "job", "$1", "service", "(.*)"))')
UNPLANNED_RESTARTS = (f"({_STARTS} - on(job) group_left() {_PLANNED})"
                      f" or ({_STARTS} unless on(job) {_PLANNED})")

# A repo's .ua graph whose latest update needed a full rebuild or failed (ops/ci/ua-update.sh
# records ua_update_*{repo, outcome}; cluster-build#25).
_UA_BAD = 'max by (repo) (ua_update_last_timestamp_seconds{outcome=~"full-needed|failed"})'
_UA_OK = 'max by (repo) (ua_update_last_timestamp_seconds{outcome="ok"})'
GRAPH_STUCK = f"({_UA_BAD} > {_UA_OK}) or ({_UA_BAD} unless {_UA_OK})"

# Qdrant's nightly backup (ops/qdrant-backup/backup.sh records qdrant_backup_*{collection}) and its
# monthly restore test (restore-test.sh records qdrant_restore_test_*{collection}; cluster-build#45).
# A collection whose newest good snapshot is over 36 hours old, a restore test that failed after
# its last pass, or none that passed for 40 days (one collection is tested a month).
_BACKUP_AGE = 'time() - max by (collection) (qdrant_backup_last_timestamp_seconds{outcome="ok"})'
_RESTORE_BAD = 'max by (collection) (qdrant_restore_test_last_timestamp_seconds{outcome="failed"})'
_RESTORE_OK = 'max by (collection) (qdrant_restore_test_last_timestamp_seconds{outcome="ok"})'
RESTORE_FAILED = f"({_RESTORE_BAD} > {_RESTORE_OK}) or ({_RESTORE_BAD} unless {_RESTORE_OK})"
# defiant's nightly pull of each container host's /srv/ai (ops/containers/backup records
# container_backup_*{host}): a host whose newest good copy is over 36 hours old. Prometheus
# sets "host" to the scraped machine (defiant) and keeps the metric's own as "exported_host";
# grouped by the scraped one, the rule saw a single series holding the newest copy of any host,
# so one host's old backup was hidden by another's fresh one (found 2027-01-01). label_replace
# puts the container host back in "host", which the summary and the notification policy use.
_CONTAINER_BACKUP_AGE = (
    'time() - max by (host) (label_replace('
    'container_backup_last_timestamp_seconds{outcome="ok"},'
    ' "host", "$1", "exported_host", "(.+)"))'
)
# Swap in use above a quarter of the host's memory: models and services no longer fit
# (cluster-build#47). In the two weeks to 2026-12-15 only defiant got there, four times
# (74 GB on 12-05). Not the rate of node_memory_swapped_in_bytes_total: on macOS that counts
# every page-in, file reads too, and sits above 5 MB/s on defiant most of the day.
# studio3 (36 GB) swaps as a matter of course: every song peaks at 38 GB and leaves 7 to 12 GB in
# swap, a cover 6 GB (cluster-build#93), and macOS gives swap back slowly. Its limit is half its
# memory (18 GB), which a song or a picture alone doesn't reach; both servers' models loaded at
# once would. The value is the ratio minus the host's limit, so the rule fires above 0.
_SWAP = "node_memory_swap_used_bytes{%s} / node_memory_total_bytes{%s}"
SWAP_OVER = (f"({_SWAP % (('host!=\"studio3\"',) * 2)} - 0.25)"
             f" or ({_SWAP % (('host=\"studio3\"',) * 2)} - 0.5)")
CANARY_OLD = 'time() - max(git_agent_canary_last_timestamp_seconds{outcome="pass"})'
# "or vector(0)": with no passing test on record at all (never run, or the metric file lost) the
# age is the whole of time, so the rule fires instead of seeing no data, which counts as fine.
RESTORE_OLD = ('time() - (max(qdrant_restore_test_last_timestamp_seconds{outcome="ok"})'
               ' or vector(0))')

# (uid, title, expr returning the firing series' value, threshold: fires when value > it,
#  for, summary). The expressions keep the labels the summary names.
RULES = [
    ("service-down", "Service down", "1 - probe_success", 0, "2m",
     "{{ $labels.service }} on {{ $labels.host }} fails its health check"),
    ("scrape-down", "Metrics scrape down", "1 - up", 0, "5m",
     "Prometheus can't scrape {{ $labels.job }} ({{ $labels.instance }})"),
    ("ollama-down", "Ollama node down", "1 - ollama_up", 0, "2m",
     "Ollama on {{ $labels.node }} doesn't answer the router's /api/ps"),
    # Restarts nothing explains: a start of the process minus the planned restarts
    # (ops/restart-service.sh records each as restart_*{service}, the service named as the job;
    # deploys and rollbacks go through it too). git-agent#25: four deploys in an hour fired it.
    ("restarts", "Service restarting", UNPLANNED_RESTARTS, 1, "0s",
     "{{ $labels.job }} on {{ $labels.host }} restarted more than once in an hour without a"
     " deploy or a planned restart"),
    ("memory-critical", "Memory pressure critical", "macos_memory_pressure_level", 3, "5m",
     "{{ $labels.host }} is at critical memory pressure"),
    ("swap-high", "Swap in heavy use", SWAP_OVER, 0, "10m",
     "{{ $labels.host }} has more swap in use than its limit (a quarter of its memory; half on"
     " studio3): what runs there no longer fits"),
    ("disk-low", "Disk almost full",
     '1 - node_filesystem_avail_bytes{mountpoint="/System/Volumes/Data"} / '
     'node_filesystem_size_bytes{mountpoint="/System/Volumes/Data"}', 0.9, "15m",
     "{{ $labels.host }}'s data volume is over 90% full"),
    ("deploy-failed", "Deploy rolled back or failed",
     'sum by (service, outcome) (increase(deploy_total{outcome=~"rolled-back|failed"}[15m]))', 0,
     "0s", "A deploy of {{ $labels.service }} ended {{ $labels.outcome }}"),
    ("graph-stuck", "Code graph not updating", GRAPH_STUCK, 0, "1h",
     "The .ua knowledge graph of {{ $labels.repo }} isn't updating: its latest update needed a"
     " full rebuild (/understand --full in that repo) or failed; see ~/ai-env/ci/ua-logs"),
    # A visitor reported a picture, song or slideshow on a public app (cluster-build#51). It is
    # hidden already; the owner looks at it on the app's page and deletes it or puts it back. Each
    # app counts creations.reported from zero at startup, so the first report shows as a rise.
    ("creation-reported", "Creation reported",
     "sum by (app, host) (increase(creations_reported_total[15m]))", 0, "0s",
     "Someone reported a creation on {{ $labels.app }}. It is hidden from visitors; open the"
     " app from the home network to delete it or put it back"),
    ("qdrant-backup-old", "Qdrant backup old", _BACKUP_AGE, 129600, "10m",
     "The newest good backup of Qdrant's {{ $labels.collection }} is over 36 hours old; see"
     " ~/ai-env/qdrant-backups/backup.log"),
    ("container-backup-old", "Container host backup old", _CONTAINER_BACKUP_AGE, 129600, "10m",
     "The newest good copy of {{ $labels.host }}'s /srv/ai on defiant is over 36 hours old; see"
     " ~/ai-env/container-backup/ and ops/containers/backup/backup.sh"),
    ("qdrant-restore-failed", "Qdrant restore test failed", RESTORE_FAILED, 0, "0s",
     "Restoring {{ $labels.collection }}'s latest backup into a scratch collection failed; see"
     " ~/ai-env/qdrant-backups/restore-test.log"),
    ("qdrant-restore-old", "Qdrant restore test not run", RESTORE_OLD, 3456000, "1h",
     "No restore test of a Qdrant backup has passed for 40 days (monthly,"
     " ops/qdrant-backup/restore-test.sh)"),
    # The weekly canary of git-agent's pull-request flow (git-agent#36, ops/canary): no run has
    # passed for 8 days, or none ever has.
    ("pr-canary", "PR flow canary", CANARY_OLD, 691200, "1h",
     "git-agent's pull-request flow hasn't passed its weekly canary for 8 days; see"
     " ~/ai-env/git-agent-canary/launchd.log and ops/canary/README.md"),
    ("cloud-budget", "Cloud budget spent", "0.01 - router_cloud_budget_remaining_usd", 0, "0s",
     "Today's cloud budget is spent: cloud calls are refused until tomorrow"),
]

# The repo a rule's alerts belong to, when its labels don't name a service (git-agent files the
# diagnosis there; cluster-build#13).
REPO = {"cloud-budget": "Ai-router", "pr-canary": "git-agent", "qdrant-backup-old": "cluster-build",
        "qdrant-restore-failed": "cluster-build", "qdrant-restore-old": "cluster-build",
        "container-backup-old": "cluster-build"}

# Rules that only mail the owner: there is nothing for git-agent to diagnose.
MAIL_ONLY = {"creation-reported"}


def rule(uid, title, expr, threshold, wait, summary, ds):
    return {
        "uid": uid,
        "title": title,
        "folderUID": FOLDER["uid"],
        "ruleGroup": GROUP,
        "condition": "B",
        "data": [
            {
                "refId": "A",
                "relativeTimeRange": {"from": 600, "to": 0},
                "datasourceUid": ds,
                "model": {"refId": "A", "expr": expr, "instant": True, "range": False},
            },
            {
                "refId": "B",
                "datasourceUid": "__expr__",
                "model": {
                    "refId": "B",
                    "type": "threshold",
                    "expression": "A",
                    "conditions": [{"evaluator": {"type": "gt", "params": [threshold]}}],
                },
            },
        ],
        "for": wait,
        "noDataState": "OK",
        # A query that fails once (Grafana on the NAS stalls now and then, 2026-12-18) keeps the rule's
        # last state instead of raising a DatasourceError alert; a Grafana or Prometheus that stays
        # down is caught by the probes ("Service down"), which don't go through Grafana's queries.
        "execErrState": "KeepLast",
        "labels": {"cluster": "private-ai", **({"repo": REPO[uid]} if uid in REPO else {}),
                   **({"notify": "mail"} if uid in MAIL_ONLY else {})},
        "annotations": {"summary": summary},
    }


def group(ds):
    return {"title": GROUP, "interval": 60, "rules": [rule(*r, ds) for r in RULES]}


def mail_to(path=SMTP):
    for line in path.read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "to" and value.strip():
            return value.strip()
    raise SystemExit(f"no 'to' in {path}")


def alerts_token(path=ALERTS_TOKEN):
    """The token Grafana sends git-agent; made (mode 600) when missing. Never printed."""
    if not path.exists() or not path.read_text().strip():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(32) + "\n")
        path.chmod(0o600)
        print("made", path)
    return path.read_text().strip()


def api(method, path, body=None, ok=(200, 201, 202, 204)):
    req = urllib.request.Request(
        GRAFANA + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Authorization": "Bearer " + TOKEN_FILE.read_text().strip(),
            "Content-Type": "application/json",
            "X-Disable-Provenance": "true",
        },
    )
    try:
        with urllib.request.urlopen(req) as r:
            text = r.read().decode()
            return r.status, (json.loads(text) if text else None)
    except urllib.error.HTTPError as e:
        if e.code in ok:
            return e.code, None
        raise SystemExit(f"{method} {path}: HTTP {e.code} {e.read().decode()[:300]}") from e


def install(ds):
    folders = api("GET", "/api/folders")[1]
    if not any(f["uid"] == FOLDER["uid"] for f in folders):
        api("POST", "/api/folders", FOLDER)
        print("created folder", FOLDER["title"])
    contact = {"uid": "email", "name": "email", "type": "email",
               "settings": {"addresses": mail_to(), "singleEmail": True}}
    points = api("GET", "/api/v1/provisioning/contact-points")[1]
    if any(p.get("uid") == "email" for p in points):
        api("PUT", "/api/v1/provisioning/contact-points/email", contact)
    else:
        api("POST", "/api/v1/provisioning/contact-points", contact)
    print("contact point email (the mailer's 'to')")
    diagnose = {"uid": "diagnose", "name": "diagnose", "type": "webhook",
                "settings": {"url": DIAGNOSE_URL, "httpMethod": "POST",
                             "authorization_scheme": "Bearer",
                             "authorization_credentials": alerts_token()}}
    if any(p.get("uid") == "diagnose" for p in points):
        api("PUT", "/api/v1/provisioning/contact-points/diagnose", diagnose)
    else:
        api("POST", "/api/v1/provisioning/contact-points", diagnose)
    print("contact point diagnose ->", DIAGNOSE_URL)
    # Two child routes: the first continues, so every alert reaches both. Grouped by host, so a
    # host going down sends one mail and one webhook batch, not one per rule (2026-12-01: a
    # reboot of defiant mailed per rule and git-agent filed an issue per service; git-agent now
    # also groups a host's alerts into one issue, and ops/maintenance.py silences planned work).
    api("PUT", "/api/v1/provisioning/policies",
        {"receiver": "email", "group_by": ["grafana_folder", "host"],
         "group_wait": "30s", "group_interval": "5m", "repeat_interval": "12h",
         "routes": [{"receiver": "diagnose", "continue": True,
                     "object_matchers": [["notify", "!=", "mail"]]},
                    {"receiver": "email"}]})
    print("notification policy: every alert to email, and to diagnose unless it only mails")
    api("PUT", f"/api/v1/provisioning/folder/{FOLDER['uid']}/rule-groups/{GROUP}", group(ds))
    print(f"rule group {GROUP}: {len(RULES)} rules")


def main(argv):
    if argv == ["--print"]:
        print(json.dumps(group("${DS_PROMETHEUS}"), indent=2))
        return 0
    if argv == ["--install"]:
        install(os.environ["GRAFANA_DS"])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
