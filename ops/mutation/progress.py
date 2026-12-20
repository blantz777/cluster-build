#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tracks the mutation scores of every repo, week by week, in one cluster-build issue.

    progress.py <run dir> [--no-issues] [--dry-run]

weekly.sh runs it once at the end of a run. The run dir holds summary.tsv (one line per repo:
repo, outcome word, seconds) and each finished repo's PIT report (<repo>/mutations.xml).

The issue (TITLE, label `auto`, in cluster-build) has one row per repo: this week's score, last
week's, the change, mutants and survivors, and whether the repo meets its target. The target is
the "**Target:** N%" line in the issue body, so editing that line changes it; a new issue starts
at MUTATION_TARGET (default 95). The "**Higher targets:**" line gives some repos their own
("mcpclient 100%, mcpserver 100%"); a new issue starts with HIGHER. A repo that failed or timed out keeps its last score, marked.
Each run replaces the body and adds a comment with what moved. The issue stays open: its job is
keeping every repo at its target, so the body names any repo below its target and the comment
flags a repo that fell below it this run. The history lives in a marker at the end of the body.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report  # noqa: E402

TITLE = "Mutation scores: keep every repo at its target"
REPO = "cluster-build"
LABEL = "auto"
MARKER = "<!-- mutation-progress: "
HISTORY = 12  # runs kept per repo
TARGET_LINE = re.compile(r"\*\*Target:\*\*\s*(\d+(?:\.\d+)?)\s*%")
HIGHER_LINE = re.compile(r"\*\*Higher targets:\*\*([^\n]*)")
HIGHER_ITEM = re.compile(r"([\w.-]+)\s+(\d+(?:\.\d+)?)\s*%")
# The libraries every service is built on (2026-12-02): held to 100%.
HIGHER = {"mcp-api": 1.0, "mcpclient": 1.0, "mcpserver": 1.0}

depscan = report.depscan


def results(run_dir):
    """{repo: {"outcome": word, "score", "mutants", "survivors"}} for this run."""
    out = {}
    summary = Path(run_dir) / "summary.tsv"
    if not summary.is_file():
        return out
    for line in summary.read_text().splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        repo, outcome = parts[0], parts[1]
        entry = {"outcome": outcome}
        xml_path = Path(run_dir) / repo / "mutations.xml"
        if outcome == "ok" and xml_path.is_file():
            mutants, survivors = report.read(xml_path, repo)
            entry.update(score=round(report.score(mutants, survivors), 4),
                         mutants=len(mutants), survivors=len(survivors))
        out[repo] = entry
    return out


def history_of(issue_body):
    """{repo: [[run, score, mutants, survivors], ...]} from the marker, oldest first."""
    at = (issue_body or "").rfind(MARKER)
    if at < 0:
        return {}
    try:
        return json.loads(issue_body[at + len(MARKER):].split(" -->")[0])
    except ValueError:
        return {}


class Targets:
    """The default target and the repos with their own, as shares (0-1)."""

    def __init__(self, default, higher):
        self.default = default
        self.higher = dict(higher)

    def of(self, repo):
        return self.higher.get(repo, self.default)

    def lines(self):
        out = [f"**Target:** {self.default * 100:g}% for every repo (edit this line to change it)"]
        if self.higher:
            items = ", ".join(f"{r} {t * 100:g}%" for r, t in sorted(self.higher.items()))
            out += ["", f"**Higher targets:** {items}"]
        return out


def target_of(issue_body):
    """The body's Target and Higher targets lines; a new issue's from MUTATION_TARGET and HIGHER."""
    m = TARGET_LINE.search(issue_body or "")
    percent = float(m.group(1)) if m else float(os.environ.get("MUTATION_TARGET", "95"))
    if issue_body is None:
        higher = HIGHER
    else:
        line = HIGHER_LINE.search(issue_body)
        higher = {r: float(p) / 100 for r, p in HIGHER_ITEM.findall(line.group(1))} if line else {}
    return Targets(percent / 100, higher)


def merge(history, run, now):
    """The history with this run's finished repos added (HISTORY newest kept)."""
    merged = {repo: list(rows) for repo, rows in history.items()}
    for repo, entry in now.items():
        if "score" in entry:
            rows = [r for r in merged.get(repo, []) if r[0] != run]
            rows.append([run, entry["score"], entry["mutants"], entry["survivors"]])
            merged[repo] = rows[-HISTORY:]
    return merged


def pct(share):
    return f"{share * 100:.0f}%"


def change(rows):
    if len(rows) < 2:
        return "—"
    points = round((rows[-1][1] - rows[-2][1]) * 100)
    return "±0" if points == 0 else f"{points:+d} pts"


def met(history, targets):
    return {repo: rows[-1][1] >= targets.of(repo) for repo, rows in history.items() if rows}


def below(history, targets):
    """Repos whose latest score is under their target, as "repo 93% (target 95%)", lowest first."""
    low = [(rows[-1][1], repo) for repo, rows in history.items()
           if rows and rows[-1][1] < targets.of(repo)]
    return [f"{repo} {pct(score)} (target {pct(targets.of(repo))})" for score, repo in sorted(low)]


def body(run, history, now, targets):
    reached = met(history, targets)
    ok = sum(reached.values())
    low = below(history, targets)
    lines = [
        "Weekly mutation testing (cluster-build#29, `ops/mutation`) changes each JVM repo's code "
        "in small ways and reruns its tests; the score is the share of changes some test "
        "caught. Every repo has reached its target; this issue is how we keep it there. The "
        "weekly job updates it after each run (Saturdays 22:00) and leaves it open. A repo "
        "below its target needs tests until it's back; its `mutation-testing` issue lists what "
        "survives.", "",
        *targets.lines(), "",
        f"**Run `{run}`:** {ok} of {len(reached)} repos at their targets.", "",
        ("**Below target:** " + ", ".join(low)) if low else "**Below target:** none", "",
        "| Repo | Score | Last run | Change | Mutants | Survivors | Target |",
        "|---|---|---|---|---|---|---|"]
    order = sorted(history, key=lambda r: (history[r][-1][1] if history[r] else 0, r))
    for repo in order:
        rows = history[repo]
        if not rows:
            continue
        last = rows[-1]
        note = ""
        outcome = now.get(repo, {}).get("outcome")
        if outcome and outcome != "ok":
            note = f" ({outcome} this run; score from `{last[0]}`)"
        elif outcome is None:
            note = f" (not in this run; score from `{last[0]}`)"
        before = pct(rows[-2][1]) if len(rows) > 1 else "—"
        lines.append(f"| {repo}{note} | {pct(last[1])} | {before} | {change(rows)} | {last[2]:,} | "
                     f"{last[3]:,} | {pct(targets.of(repo))}{' ✅' if reached[repo] else ''} |")
    lines += ["", "Full reports on defiant: `~/ai-env/mutation/runs/<run>/<repo>/index.html` "
              "(newest 4 runs); one line per repo in `~/ai-env/mutation/results.log`; Grafana's CI "
              "dashboard has a \"Mutation testing\" row.", "",
              MARKER + json.dumps(history, separators=(",", ":")) + " -->"]
    return "\n".join(lines)


def comment(run, before, after, now, targets):
    """What moved this run, a line per repo whose score changed or that didn't finish."""
    lines = [f"Run `{run}`: {sum(met(after, targets).values())} of {len(after)} repos at their "
             "targets."]
    was, now_met = met(before, targets), met(after, targets)
    for repo in sorted(after):
        if was.get(repo) and not now_met.get(repo):
            lines.append(f"- ⚠️ {repo} fell below its target: {pct(after[repo][-1][1])} "
                         f"(target {pct(targets.of(repo))})")
    for repo in sorted(after):
        rows, old = after[repo], before.get(repo, [])
        if now.get(repo, {}).get("outcome") not in (None, "ok"):
            lines.append(f"- {repo}: {now[repo]['outcome']}, kept {pct(rows[-1][1])}")
        elif old and rows[-1][0] != old[-1][0] and rows[-1][1] != old[-1][1]:
            lines.append(f"- {repo}: {pct(old[-1][1])} → {pct(rows[-1][1])}")
        elif not old and rows:
            lines.append(f"- {repo}: first score {pct(rows[-1][1])}")
    if len(lines) == 1:
        lines.append("No score changed.")
    return "\n".join(lines)


def label_id(forgejo):
    for label in forgejo.call("GET", f"/orgs/{depscan.OWNER}/labels?limit=50"):
        if label.get("name") == LABEL:
            return label["id"]
    return None


def track(forgejo, run, now, history=None):
    """Opens or updates the tracking issue; returns a few words on what it did."""
    owner = depscan.OWNER
    issue = forgejo.open_issue(REPO, TITLE)
    before = history_of(issue.get("body")) if issue else (history or {})
    targets = target_of(issue.get("body") if issue else None)
    after = merge(before, run, now)
    text = body(run, after, now, targets)
    if issue is None:
        new = {"title": TITLE, "body": text}
        label = label_id(forgejo)
        if label is not None:
            new["labels"] = [label]
        made = forgejo.call("POST", f"/repos/{owner}/{REPO}/issues", new)
        return f"opened {REPO}#{made.get('number', '?')}"
    number = issue["number"]
    forgejo.call("PATCH", f"/repos/{owner}/{REPO}/issues/{number}", {"body": text})
    forgejo.call("POST", f"/repos/{owner}/{REPO}/issues/{number}/comments",
                 {"body": comment(run, before, after, now, targets)})
    return f"updated {REPO}#{number}"


def main(argv, opener=urllib.request.urlopen):
    flags = {a for a in argv[1:] if a.startswith("--")}
    args = [a for a in argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    run_dir = Path(args[0])
    now = results(run_dir)
    if not now:
        print(f"progress: no summary in {run_dir}")
        return 1
    if "--no-issues" in flags:
        print("progress: issues off")
        return 0
    try:
        token = Path(os.path.expanduser(depscan.TOKEN_FILE)).read_text().strip()
        forgejo = depscan.Forgejo(token, "--dry-run" in flags, opener)
        print("progress: " + track(forgejo, run_dir.name, now))
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"progress: issue failed: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
