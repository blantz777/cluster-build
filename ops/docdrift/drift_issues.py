#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Files the weekly doc drift check's findings as Forgejo issues (cluster-build#15).

Reads the run's findings.json ({repo: [{file, line, name, kind}]}, from check.py) and, per repo,
keeps one issue labelled `bug` titled TITLE in step with it, as the dependency scan does
(ops/depscan/file_issues.py, whose Forgejo client this reuses): opened when there are findings,
its body replaced and a comment naming what's new and gone when they change, nothing written when
they're the same, closed when the repo is clean.

    python3 drift_issues.py <run folder> [--dry-run]
"""

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import importlib.util  # noqa: E402
import os  # noqa: E402

# The dependency scan's Forgejo client, loaded by path (its module has a generic name).
_SPEC = importlib.util.spec_from_file_location(
    "depscan_file_issues", Path(__file__).resolve().parent.parent / "depscan" / "file_issues.py")
depscan = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(depscan)

TITLE = "Docs name things the code no longer has (weekly drift check)"
MARKER = "<!-- docdrift-findings: "


def key(f):
    return f"{f['file']}: {f['name']}"


def body(run, repo, found):
    lines = [f"The weekly doc drift check (`cluster-build/ops/docdrift`, run `{run}`) found names "
             f"in **{repo}**'s docs that the code used to have and no longer does: a deleted or "
             "renamed file or class, a member gone from its class, a property key no longer set, "
             "or a version, collection or model that the build files and cluster.properties "
             "no longer set.",
             ""]
    for f in found:
        lines.append(f"- `{f['file']}:{f['line']}` — `{f['name']}` ({f['kind']})")
    lines += ["", "Fix the doc, or add `<!-- docdrift: ignore NAME -->` to it when the name is "
              "right (say, history worth keeping). The next clean check closes this issue.", "",
              MARKER + json.dumps(sorted(key(f) for f in found)) + " -->"]
    return "\n".join(lines)


def previous(issue_body):
    at = (issue_body or "").rfind(MARKER)
    if at < 0:
        return None
    try:
        return set(json.loads(issue_body[at + len(MARKER):].split(" -->")[0]))
    except ValueError:
        return None


def file_repo(forgejo, run, repo, found, label):
    owner = depscan.OWNER
    issue = forgejo.open_issue(repo, TITLE)
    if not found:
        if issue:
            print(f"{repo}: clean, closing #{issue['number']}")
            forgejo.call("POST", f"/repos/{owner}/{repo}/issues/{issue['number']}/comments",
                         {"body": f"Clean in the doc drift check `{run}`: closing."})
            forgejo.call("PATCH", f"/repos/{owner}/{repo}/issues/{issue['number']}",
                         {"state": "closed"})
        else:
            print(f"{repo}: clean")
        return
    now = {key(f) for f in found}
    text = body(run, repo, found)
    if issue is None:
        print(f"{repo}: {len(found)} finding(s), opening an issue")
        new = {"title": TITLE, "body": text}
        if label is not None:
            new["labels"] = [label]
        forgejo.call("POST", f"/repos/{owner}/{repo}/issues", new)
        return
    before = previous(issue.get("body"))
    if before == now:
        print(f"{repo}: {len(found)} finding(s), unchanged in #{issue['number']}")
        return
    added, gone = sorted(now - (before or set())), sorted((before or set()) - now)
    print(f"{repo}: updating #{issue['number']} (+{len(added)} -{len(gone)})")
    forgejo.call("PATCH", f"/repos/{owner}/{repo}/issues/{issue['number']}", {"body": text})
    note = [f"Doc drift check `{run}`:"] + [f"- new: {k}" for k in added]
    note += [f"- fixed: {k}" for k in gone]
    forgejo.call("POST", f"/repos/{owner}/{repo}/issues/{issue['number']}/comments",
                 {"body": "\n".join(note)})


def main(argv, opener=urllib.request.urlopen):
    args = [a for a in argv[1:] if a != "--dry-run"]
    if len(args) != 1:
        print(__doc__)
        return 2
    run_dir = Path(args[0])
    findings = json.loads((run_dir / "findings.json").read_text())
    token = Path(os.path.expanduser(depscan.TOKEN_FILE)).read_text().strip()
    forgejo = depscan.Forgejo(token, "--dry-run" in argv, opener)
    try:
        label = forgejo.label_id()
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"can't read the labels: {e}")
        label = None
    failed = False
    for repo, found in sorted(findings.items()):
        try:
            file_repo(forgejo, run_dir.name, repo, found, label)
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"{repo}: failed: {e}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
