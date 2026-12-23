#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Weekly canary for git-agent's pull-request flow (git-agent#36).

    canary.py            run one canary and record its outcome
    canary.py --dry-run  print what it would file

It files a job issue on ai/mcpsample (the smallest repo; a document_file job on StdioConfig.java),
labelled for git-agent's queue, then waits for the whole flow:

  pr        git-agent claims the issue and opens a pull request that closes it
  check     the pull request's CI check goes green
  revision  a /git-agent comment on it gets a new commit

and ends by closing the pull request (never merging it) and the issue, whatever happened. The
outcome is `pass`, or the stage that didn't finish (`no-pr`, `job-failed`, `check-failed`, `no-revision`), and
goes to node exporter's textfile collector as git_agent_canary_*{repo,outcome} (ops/monitoring/
textfile_event.py); Grafana's "PR flow canary" alert fires when no run has passed for 8 days.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("FORGEJO_API", "http://synology.blantz.net:3000/api/v1")
REPO = "mcpsample"
OWNER = "ai"
TARGET = "src/main/java/net/blantz/mcpsample/StdioConfig.java"
LABEL = "git-agent"
POLL = 60
WAIT = {"pr": 90 * 60, "check": 60 * 60, "revision": 60 * 60}
HERE = Path(__file__).resolve().parent


def body(today):
    """The issue text git-agent's IssueForm reads."""
    return (
        f"### Tool\n\ndocument_file\n\n### Ref\n\n{REPO}:master:{TARGET}\n\n"
        f"### Description\n\nCanary of {today}: this issue is filed weekly to prove the pull-request "
        "flow works, and is closed without merging. Make the class comment end with the sentence "
        f"'Checked by the weekly canary on {today}.' and change nothing else.\n"
    )


class Forgejo:
    def __init__(self, token, base=BASE):
        self.token, self.base = token, base

    def call(self, method, path, data=None):
        req = urllib.request.Request(
            self.base + path,
            data=None if data is None else json.dumps(data).encode(),
            method=method,
            headers={"Authorization": "token " + self.token, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode()
        return json.loads(text) if text else None


def wait_for(find, limit, sleep, now, poll=POLL):
    """Polls find() until it returns something truthy or `limit` seconds pass."""
    end = now() + limit
    while True:
        found = find()
        if found:
            return found
        if now() >= end:
            return None
        sleep(poll)


def find_pr(api, issue_number):
    for pr in api.call("GET", f"/repos/{OWNER}/{REPO}/pulls?state=open&limit=50") or []:
        if f"#{issue_number}" in (pr.get("body") or ""):
            return pr
    return None


def check_state(api, sha):
    return (api.call("GET", f"/repos/{OWNER}/{REPO}/commits/{sha}/status") or {}).get("state", "")


def run(api, today, sleep=time.sleep, now=time.time, wait=WAIT, poll=POLL):
    """Runs the canary; returns (outcome, seconds). Always closes what it opened."""
    began = now()
    issue = api.call(
        "POST",
        f"/repos/{OWNER}/{REPO}/issues",
        {"title": f"Canary: pull-request flow {today}", "body": body(today)},
    )
    n = issue["number"]
    pr = None
    try:
        labels = api.call("GET", f"/orgs/{OWNER}/labels?limit=50")
        wanted = [lab["id"] for lab in labels if lab["name"] == LABEL]
        api.call("POST", f"/repos/{OWNER}/{REPO}/issues/{n}/labels", {"labels": wanted})
        def opened():
            found = find_pr(api, n)
            if found:
                return found
            # git-agent labels an issue it could not work needs-you, with a comment saying why
            if "needs-you" in [lab["name"] for lab in api.call("GET", f"/repos/{OWNER}/{REPO}/issues/{n}")["labels"]]:
                return {"failed": True}
            return None

        pr = wait_for(opened, wait["pr"], sleep, now, poll)
        if not pr:
            return "no-pr", now() - began
        if pr.get("failed"):
            pr = None
            return "job-failed", now() - began
        sha = pr["head"]["sha"]

        def checked():
            state = check_state(api, sha)
            return state if state in ("success", "failure", "error") else None

        if wait_for(checked, wait["check"], sleep, now, poll) != "success":
            return "check-failed", now() - began
        api.call(
            "POST",
            f"/repos/{OWNER}/{REPO}/issues/{pr['number']}/comments",
            {"body": "/git-agent canary: add one more sentence to the class comment."},
        )

        def revised():
            now_pr = api.call("GET", f"/repos/{OWNER}/{REPO}/pulls/{pr['number']}")
            return now_pr["head"]["sha"] != sha

        if not wait_for(revised, wait["revision"], sleep, now, poll):
            return "no-revision", now() - began
        return "pass", now() - began
    finally:
        # The issues token may not write to /pulls; a pull request closes as an issue does.
        for number in ([pr["number"]] if pr else []) + [n]:
            try:
                api.call("PATCH", f"/repos/{OWNER}/{REPO}/issues/{number}", {"state": "closed"})
            except (urllib.error.URLError, OSError) as e:
                print(f"canary: could not close #{number}: {e}", file=sys.stderr)


def record(outcome, seconds):
    subprocess.run(
        [
            sys.executable,
            str(HERE.parent / "monitoring" / "textfile_event.py"),
            "git_agent_canary",
            f"repo={REPO}",
            outcome,
            str(int(seconds)),
        ],
        check=False,
    )


def main(argv):
    today = time.strftime("%Y-%m-%d")
    if "--dry-run" in argv:
        print(body(today))
        return 0
    token = Path(os.path.expanduser("~/.config/forgejo/issues-token")).read_text().strip()
    try:
        outcome, seconds = run(Forgejo(token), today)
    except (urllib.error.URLError, OSError, KeyError) as e:
        print(f"canary: {e}", file=sys.stderr)
        outcome, seconds = "error", 0
    print(f"canary {today}: {outcome} after {int(seconds)} s")
    record(outcome, seconds)
    return 0 if outcome == "pass" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
