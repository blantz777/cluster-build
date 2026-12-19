#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Where git-agent's run time goes, and how its runs end (git-agent#34, #36).

    run_stages.py [records-dir]

Reads the run folders in ~/ai-env/git-agent/records (kept 14 days) and `history.jsonl` beside them
(one line per run pruned, kept for good) and prints, per tool: the runs and their outcomes, the
median and slowest run, how much of a run is model calls and how much is builds and everything
else (run.json totals), the build outcomes (`PASSED`, `PASSED_WITH_TESTS_DROPPED`, `FAILED`),
and how pull requests ended (merged or closed, and revisions).
"""

import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path


def load(root):
    """Every run: the folders first, then the history lines of runs already pruned."""
    runs = []
    for run_json in sorted(root.glob("*/run.json")):
        j = json.loads(run_json.read_text())
        totals = j.get("totals", {})
        runs.append(
            {
                "tool": j.get("tool", "?"),
                "outcome": j.get("outcome", "?"),
                "millis": j.get("millis", 0),
                "model_millis": totals.get("model_millis"),
                "builds": totals.get("builds"),
                "build_outcome": j.get("build_outcome", ""),
                "pull": j.get("pull", {}).get("outcome", ""),
                "revisions": j.get("pull", {}).get("revisions"),
            }
        )
    history = root / "history.jsonl"
    if history.exists():
        for line in history.read_text().splitlines():
            j = json.loads(line)
            runs.append(
                {
                    "tool": j.get("tool", "?"),
                    "outcome": j.get("outcome", "?"),
                    "millis": j.get("millis", 0),
                    "model_millis": None,
                    "builds": None,
                    "build_outcome": j.get("build_outcome", ""),
                    "pull": j.get("pull", ""),
                    "revisions": j.get("revisions"),
                }
            )
    return runs


def minutes(ms):
    return f"{ms / 60000:.1f} min"


def report(runs):
    if not runs:
        return "no runs recorded"
    by_tool = defaultdict(list)
    for r in runs:
        by_tool[r["tool"]].append(r)
    out = []
    for tool, rs in sorted(by_tool.items()):
        outcomes = Counter(r["outcome"] for r in rs)
        times = [r["millis"] for r in rs if r["millis"]]
        line = f"{tool}: {len(rs)} runs ({', '.join(f'{n} {o}' for o, n in outcomes.items())})"
        if times:
            line += f"; median {minutes(statistics.median(times))}, slowest {minutes(max(times))}"
        out.append(line)
        timed = [r for r in rs if r["model_millis"] is not None and r["millis"]]
        if timed:
            model = sum(r["model_millis"] for r in timed)
            total = sum(r["millis"] for r in timed)
            out.append(
                f"  model calls {100 * model / total:.0f}% of the run time, builds and the rest"
                f" {100 - 100 * model / total:.0f}% ({sum(r['builds'] or 0 for r in timed)} builds"
                f" in {len(timed)} runs)"
            )
        builds = Counter(r["build_outcome"] for r in rs if r["build_outcome"])
        if builds:
            out.append("  builds: " + ", ".join(f"{n} {o}" for o, n in builds.items()))
        pulls = Counter(r["pull"] for r in rs if r["pull"])
        if pulls:
            revs = [r["revisions"] for r in rs if r["pull"] and r["revisions"] is not None]
            out.append(
                "  pull requests: " + ", ".join(f"{n} {o}" for o, n in pulls.items())
                + (f"; {sum(revs)} revisions in all" if revs else "")
            )
    return "\n".join(out)


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "~/ai-env/git-agent/records").expanduser()
    print(report(load(root)))
