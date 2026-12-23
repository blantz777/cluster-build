#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Reports one repo's weekly mutation test run (cluster-build#29).

    report.py <repo> <report dir> <run> <seconds> <ok|timed|FAILED> [--no-issues] [--dry-run]

The report dir holds PIT's mutations.xml (and index.html). This:

- records the run for node exporter's textfile collector: textfile_event.py's
  mutation_last_timestamp_seconds{repo, outcome}, mutation_total and mutation_duration_seconds,
  and, for a run that finished, mutation_score{repo} (0-1), mutation_mutants{repo} and
  mutation_survivors{repo} in mutation_score-<repo>.prom;
- keeps one Forgejo issue per repo (label `mutation-testing`, TITLE) in step with the surviving
  mutants, grouped by method: one checkbox per method (its lines and what PIT changed), the
  TOP methods with the most survivors first, and the methods gone since the last run ticked. The
  body is replaced and a comment says what's new and fixed when the set of methods changes;
  nothing is written when it's the same. The issue closes when no more than MUTATION_CLOSE_AT
  (default 0) survivors are left. A run that failed or timed out files nothing.

A survivor is a mutant no test detected: SURVIVED, or NO_COVERAGE (no test ran the line).
The last line printed is the run's one-line summary.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
TITLE = "Surviving mutants (weekly mutation testing)"
LABEL = "mutation-testing"
LABEL_COLOR = "#8e44ad"
MARKER = "<!-- mutation-report: "
TOP = 30
SURVIVED = {"SURVIVED", "NO_COVERAGE"}
TEXTFILE_DIR = Path(os.environ.get("TEXTFILE_DIR", "~/ai-env/node-exporter/textfile")).expanduser()

sys.path.insert(0, str(HERE))
import equivalent  # noqa: E402

# The dependency scan's Forgejo client, loaded by path (its module has a generic name).
_SPEC = importlib.util.spec_from_file_location(
    "depscan_file_issues", HERE.parent / "depscan" / "file_issues.py")
depscan = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(depscan)


def read(xml_path, repo=None):
    """(mutants, survivors): every mutation, and those no test detected, as dicts. With a repo,
    the survivors its ledger accepts as equivalent are left out of both (equivalent.py)."""
    return read_ledger(xml_path, repo)[:2]


def read_ledger(xml_path, repo=None):
    """(mutants, survivors, accepted, stale): as read(), plus the survivors the repo's ledger
    accepted (each with its reason) and the ledger rows that matched fewer than they say."""
    mutants = []
    for m in ET.parse(xml_path).getroot().iter("mutation"):
        mutants.append({
            "status": m.get("status"),
            "class": m.findtext("mutatedClass", ""),
            "method": m.findtext("mutatedMethod", ""),
            "line": int(m.findtext("lineNumber", "0") or 0),
            "description": m.findtext("description", ""),
        })
    accepted, stale = [], []
    if repo:
        mutants, accepted, stale = equivalent.apply(equivalent.load(repo), mutants, short)
    return mutants, [m for m in mutants if m["status"] in SURVIVED], accepted, stale


def short(cls):
    """net.blantz.rag.CollectionAlias → CollectionAlias (a nested class keeps its outer name)."""
    return cls.rsplit(".", 1)[-1].replace("$", ".")


def by_method(survivors):
    """[(key, [survivor, ...])], most survivors first; key is 'Class.method'."""
    groups = defaultdict(list)
    for s in survivors:
        groups[f"{short(s['class'])}.{s['method']}"].append(s)
    return sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))


def method_line(key, group, ticked=False):
    lines = ", ".join(str(n) for n in sorted({s["line"] for s in group}))
    changes = "; ".join(sorted({s["description"] + (" (no test runs it)" if s["status"] ==
                                                     "NO_COVERAGE" else "") for s in group}))
    word = "line" if "," not in lines else "lines"
    return (f"- [{'x' if ticked else ' '}] `{key}` — {len(group)} "
            f"(`{group[0]['class']}`, {word} {lines}): {changes}")


def score(mutants, survivors):
    return (len(mutants) - len(survivors)) / len(mutants) if mutants else 1.0


def accepted_lines(repo, accepted, stale):
    """The issue's section on the ledger: what it accepted and why, and the rows gone stale."""
    if not accepted and not stale:
        return []
    lines = ["", f"**Accepted as equivalent:** {len(accepted)} (the ledger, "
                 f"`cluster-build/ops/mutation/equivalent/{repo}.tsv`; counted out of the score)"]
    reasons = {}
    for s in accepted:
        reasons.setdefault((f"{short(s['class'])}.{s['method']}", s["description"], s["reason"]),
                           []).append(s["line"])
    for (key, description, reason), found in sorted(reasons.items()):
        lines.append(f"- `{key}` ×{len(found)}: {description}. {reason}")
    for key, description, count, got, _ in stale:
        lines.append(f"- **stale:** `{key}` ({description}) says {count} but matched {got}; "
                     "remove or lower the row")
    return lines


def body(repo, run, mutants, survivors, groups, fixed, report_dir, accepted=(), stale=()):
    lines = [
        f"The weekly mutation test run (`cluster-build/ops/mutation`, run `{run}`) changed "
        f"**{repo}**'s code {len(mutants)} times; **{len(survivors)}** of those changes passed "
        f"every test (mutation score {score(mutants, survivors):.0%}). Each one is a line the tests "
        "run without checking what it does: a test that fails on the change is the fix. Grouped by "
        "method, most survivors first.", ""]
    for key, group in groups[:TOP]:
        lines.append(method_line(key, group))
    rest = groups[TOP:]
    if rest:
        lines += ["", f"…and {len(rest)} more methods ({sum(len(g) for _, g in rest)} survivors)."]
    lines += accepted_lines(repo, accepted, stale)
    if fixed:
        lines += ["", "Killed since the last run:"] + [f"- [x] `{k}`" for k in fixed]
    lines += ["", f"Full report on defiant: `{report_dir}/index.html`. The issue is updated after "
              "each weekly run and closes when nothing survives.", "",
              MARKER + json.dumps(sorted(k for k, _ in groups)) + " -->"]
    return "\n".join(lines)


def previous(issue_body):
    at = (issue_body or "").rfind(MARKER)
    if at < 0:
        return None
    try:
        return set(json.loads(issue_body[at + len(MARKER):].split(" -->")[0]))
    except ValueError:
        return None


def label_id(forgejo):
    """The org's `mutation-testing` label, made when it's missing."""
    for label in forgejo.call("GET", f"/orgs/{depscan.OWNER}/labels?limit=50"):
        if label.get("name") == LABEL:
            return label["id"]
    made = forgejo.call("POST", f"/orgs/{depscan.OWNER}/labels", {
        "name": LABEL, "color": LABEL_COLOR,
        "description": "Surviving mutants from the weekly mutation test run (cluster-build#29)"})
    return made.get("id")


def file_issue(forgejo, repo, run, mutants, survivors, report_dir, close_at, accepted=(),
               stale=()):
    """Opens, updates or closes the repo's issue; returns a few words on what it did."""
    owner = depscan.OWNER
    issue = forgejo.open_issue(repo, TITLE)
    groups = by_method(survivors)
    if len(survivors) <= close_at:
        if issue is None:
            return "no issue"
        forgejo.call("POST", f"/repos/{owner}/{repo}/issues/{issue['number']}/comments",
                     {"body": f"Run `{run}`: {len(survivors)} survivors left; closing."})
        forgejo.call("PATCH", f"/repos/{owner}/{repo}/issues/{issue['number']}",
                     {"state": "closed"})
        return f"closed #{issue['number']}"
    now = {k for k, _ in groups}
    before = previous(issue.get("body")) if issue else None
    fixed = sorted((before or set()) - now)
    text = body(repo, run, mutants, survivors, groups, fixed, report_dir, accepted, stale)
    if issue is None:
        new = {"title": TITLE, "body": text}
        label = label_id(forgejo)
        if label is not None:
            new["labels"] = [label]
        made = forgejo.call("POST", f"/repos/{owner}/{repo}/issues", new)
        return f"opened #{made.get('number', '?')}"
    if before == now:
        return f"#{issue['number']} unchanged"
    added = sorted(now - (before or set()))
    forgejo.call("PATCH", f"/repos/{owner}/{repo}/issues/{issue['number']}", {"body": text})
    note = [f"Run `{run}`: {len(added)} new, {len(fixed)} killed."]
    note += [f"- new: `{k}`" for k in added[:TOP]] + [f"- killed: `{k}`" for k in fixed[:TOP]]
    forgejo.call("POST", f"/repos/{owner}/{repo}/issues/{issue['number']}/comments",
                 {"body": "\n".join(note)})
    return f"updated #{issue['number']} (+{len(added)} -{len(fixed)})"


def write_metrics(repo, mutants, survivors, directory=TEXTFILE_DIR):
    """mutation_score-<repo>.prom; nothing when there's no textfile directory."""
    if not directory.is_dir():
        return
    lab = f'{{repo="{repo}"}}'
    text = "\n".join([
        "# HELP mutation_score Share of mutants the tests detected in the last weekly run (0-1)",
        "# TYPE mutation_score gauge", f"mutation_score{lab} {score(mutants, survivors):.4f}",
        "# HELP mutation_mutants Mutants in the last weekly run",
        "# TYPE mutation_mutants gauge", f"mutation_mutants{lab} {len(mutants)}",
        "# HELP mutation_survivors Mutants no test detected in the last weekly run",
        "# TYPE mutation_survivors gauge", f"mutation_survivors{lab} {len(survivors)}", ""])
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, directory / f"mutation_score-{repo}.prom")


def record_event(repo, outcome, seconds):
    subprocess.run([sys.executable, str(HERE.parent / "monitoring" / "textfile_event.py"),
                    "mutation", f"repo={repo}", outcome, str(seconds)], check=False)


def main(argv, opener=urllib.request.urlopen):
    flags = {a for a in argv[1:] if a.startswith("--")}
    args = [a for a in argv[1:] if not a.startswith("--")]
    if len(args) != 5:
        print(__doc__)
        return 2
    repo, report_dir, run, seconds, outcome = args
    record_event(repo, outcome, seconds)
    xml_path = Path(report_dir) / "mutations.xml"
    if outcome != "ok" or not xml_path.is_file():
        print(f"{repo}: {outcome}, nothing reported")
        return 1
    try:
        mutants, survivors, accepted, stale = read_ledger(xml_path, repo)
    except ValueError as e:
        print(f"{repo}: the ledger is wrong, nothing reported: {e}")
        return 1
    write_metrics(repo, mutants, survivors)
    what = "issues off"
    if "--no-issues" not in flags:
        try:
            token = Path(os.path.expanduser(depscan.TOKEN_FILE)).read_text().strip()
            forgejo = depscan.Forgejo(token, "--dry-run" in flags, opener)
            what = file_issue(forgejo, repo, run, mutants, survivors, report_dir,
                              int(os.environ.get("MUTATION_CLOSE_AT", "0")), accepted, stale)
        except (urllib.error.URLError, OSError, ValueError) as e:
            what = f"issue failed: {e}"
    print(f"{repo}: score {score(mutants, survivors):.0%} ({len(mutants) - len(survivors)}/"
          f"{len(mutants)}), {len(survivors)} survivors in {len(by_method(survivors))} methods"
          + (f", {len(accepted)} accepted as equivalent" if accepted else "")
          + (f", {len(stale)} stale ledger rows" if stale else "") + f"; {what}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
