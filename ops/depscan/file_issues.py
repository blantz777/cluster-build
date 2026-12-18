#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Files the nightly dependency scan's findings as Forgejo issues (cluster-build#8, step 3).

Reads summary.json from a run folder (summarize.py) and, for each scanned repo:
- with findings: opens one issue labelled `bug` titled TITLE in that repo, or, when one is already
  open, updates its body and comments on what changed (nothing when the findings are the same);
- clean: closes the open scan issue, if any, with a comment naming the run.

Issues are found by their exact title among the repo's open issues, so renaming one detaches it
(the next run with findings opens a new one). The token is the issues token (write:issue).

    python3 file_issues.py <run folder> [--dry-run]

--dry-run reads Forgejo and prints what it would do. A Forgejo error is printed and the other repos
go on; the exit code is 1 when any repo failed.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = os.environ.get("DEPSCAN_FORGEJO_API", "http://synology.blantz.net:3000/api/v1")
OWNER = os.environ.get("DEPSCAN_FORGEJO_OWNER", "ai")
TOKEN_FILE = os.environ.get("DEPSCAN_TOKEN_FILE", "~/.config/forgejo/issues-token")
TITLE = "Vulnerable dependencies (nightly scan)"
LABEL = "bug"

# summary.json keys are Gradle project names; the repos are named differently in two cases.
REPO_NAMES = {"ai-router": "Ai-router"}


def repo_of(project):
    return REPO_NAMES.get(project, project)


class Forgejo:
    def __init__(self, token, dry_run=False, opener=urllib.request.urlopen):
        self.token = token
        self.dry_run = dry_run
        self.opener = opener

    def call(self, method, path, body=None):
        if self.dry_run and method != "GET":
            print(f"  would {method} {path}: {json.dumps(body)[:200]}")
            return {}
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(API + path, data=data, method=method)
        req.add_header("Authorization", "token " + self.token)
        req.add_header("Content-Type", "application/json")
        with self.opener(req) as resp:
            raw = resp.read()
        return json.loads(raw) if raw else {}

    def open_issue(self, repo, title=TITLE):
        """The open issue with this title in a repo (the scan's by default), or None."""
        page = 1
        while True:
            issues = self.call(
                "GET", f"/repos/{OWNER}/{repo}/issues?state=open&type=issues&limit=50&page={page}")
            for issue in issues:
                if issue.get("title") == title:
                    return issue
            if len(issues) < 50:
                return None
            page += 1

    def label_id(self):
        for label in self.call("GET", f"/orgs/{OWNER}/labels?limit=50"):
            if label.get("name") == LABEL:
                return label["id"]
        return None


def key(finding):
    return f"{finding['package']}: {finding['id']}"


def body(run, project, entry):
    lines = [f"The nightly dependency scan (`cluster-build/ops/depscan`) found these at CVSS 7 or "
             f"more in **{project}**, run `{run}` ({', '.join(entry['scanned'])}):", ""]
    for f in entry["found"]:
        lines.append(f"- {f['package']}: {f['id']} ({f['score']})")
    lines += ["", "Full report: `~/ai-env/depscan/reports/" + run + "/` on defiant. "
              "Fix the dependency, or add a suppression with the reason if it doesn't apply; "
              "the next clean scan closes this issue.",
              "", "<!-- depscan-findings: " + json.dumps(sorted(key(f) for f in entry["found"]))
              + " -->"]
    return "\n".join(lines)


def previous_keys(issue_body):
    marker = "<!-- depscan-findings: "
    at = (issue_body or "").rfind(marker)
    if at < 0:
        return None
    try:
        return set(json.loads(issue_body[at + len(marker):].split(" -->")[0]))
    except ValueError:
        return None


def file_repo(forgejo, run, project, entry, label):
    repo = repo_of(project)
    issue = forgejo.open_issue(repo)
    if not entry["found"]:
        if issue:
            print(f"{repo}: clean, closing #{issue['number']}")
            forgejo.call("POST", f"/repos/{OWNER}/{repo}/issues/{issue['number']}/comments",
                         {"body": f"Clean in the nightly scan `{run}`: closing."})
            forgejo.call("PATCH", f"/repos/{OWNER}/{repo}/issues/{issue['number']}",
                         {"state": "closed"})
        else:
            print(f"{repo}: clean")
        return
    text = body(run, project, entry)
    now = {key(f) for f in entry["found"]}
    if issue is None:
        print(f"{repo}: {len(now)} finding(s), opening an issue")
        new = {"title": TITLE, "body": text}
        if label is not None:
            new["labels"] = [label]
        forgejo.call("POST", f"/repos/{OWNER}/{repo}/issues", new)
        return
    before = previous_keys(issue.get("body"))
    if before == now:
        print(f"{repo}: {len(now)} finding(s), unchanged in #{issue['number']}")
        return
    added = sorted(now - (before or set()))
    gone = sorted((before or set()) - now)
    print(f"{repo}: updating #{issue['number']} (+{len(added)} -{len(gone)})")
    forgejo.call("PATCH", f"/repos/{OWNER}/{repo}/issues/{issue['number']}", {"body": text})
    note = [f"Nightly scan `{run}`:"]
    note += [f"- new: {k}" for k in added]
    note += [f"- gone: {k}" for k in gone]
    forgejo.call("POST", f"/repos/{OWNER}/{repo}/issues/{issue['number']}/comments",
                 {"body": "\n".join(note)})


def main(argv, opener=urllib.request.urlopen):
    args = [a for a in argv[1:] if a != "--dry-run"]
    dry_run = "--dry-run" in argv
    if len(args) != 1:
        print(__doc__)
        return 2
    run_dir = Path(args[0])
    repos = json.loads((run_dir / "summary.json").read_text())
    token = Path(os.path.expanduser(TOKEN_FILE)).read_text().strip()
    forgejo = Forgejo(token, dry_run, opener)
    failed = False
    try:
        label = forgejo.label_id()
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"can't read the labels: {e}")
        label = None
    for project, entry in sorted(repos.items()):
        try:
            file_repo(forgejo, run_dir.name, project, entry, label)
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"{repo_of(project)}: failed: {e}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
