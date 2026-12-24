#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Summarizes one nightly dependency scan (cluster-build#8, step 2).

Reads the reports nightly.sh left in a run folder (dependency-check JSON per Gradle project,
npm audit JSON per frontend, pip-audit JSON per Python repo) and writes summary.json and
summary.md there, plus one line to results.log:

    <time> <run> clean|findings <n> high+ (<repo>=<n>, ...)

"High+" is CVSS 7 or more for dependency-check (its failBuildOnCVSS), severity high or critical
for npm, and every known vulnerability for pip-audit (its JSON carries no score). Suppressed
findings (dependency-check's own, and pip-audit's by the repo's depscan-suppressions.tsv) are
listed apart and not counted.

    python3 summarize.py <run folder> <results.log>
"""

import json
import sys
from datetime import datetime
from pathlib import Path


def cvss(vuln):
    """The best score a dependency-check vulnerability carries, or 0."""
    for key in ("cvssv4", "cvssv3", "cvssv2"):
        block = vuln.get(key) or {}
        score = block.get("baseScore", block.get("score"))
        if score is not None:
            return float(score)
    return 0.0


def dependency_check(path):
    report = json.loads(path.read_text())
    found, suppressed = [], []
    for dep in report.get("dependencies", []):
        for v in dep.get("vulnerabilities", []):
            if cvss(v) >= 7:
                found.append({"package": dep.get("fileName", "?"), "id": v.get("name", "?"),
                              "score": cvss(v)})
        for v in dep.get("suppressedVulnerabilities", []):
            suppressed.append({"package": dep.get("fileName", "?"), "id": v.get("name", "?")})
    return found, suppressed


def npm_audit(path):
    report = json.loads(path.read_text() or "{}")
    found = []
    for name, v in (report.get("vulnerabilities") or {}).items():
        if v.get("severity") in ("high", "critical"):
            ids = [x.get("url", x.get("title", "?")) for x in v.get("via", []) if isinstance(x, dict)]
            found.append({"package": name, "id": ", ".join(ids) or "?", "score": v["severity"]})
    return found, []


def pip_suppressions(path):
    """The (package, advisory id) pairs a repo's depscan-suppressions.tsv allows, lower case.

    nightly.sh copies that file beside the pip-audit report as pip-<repo>.suppressions. One line
    per advisory: package, id (the GHSA or PYSEC id pip-audit reports, or one of its aliases such
    as the CVE), and why and when, separated by tabs; blank lines and # comments are skipped. A
    line without a reason allows nothing.
    """
    file = path.with_suffix(".suppressions")
    allowed = set()
    if file.is_file():
        for line in file.read_text().splitlines():
            parts = [p.strip() for p in line.split("\t")]
            if line.lstrip().startswith("#") or len(parts) < 3 or not all(parts[:3]):
                continue
            allowed.add((parts[0].lower(), parts[1].lower()))
    return allowed


def pip_audit(path):
    report = json.loads(path.read_text() or "{}")
    allowed = pip_suppressions(path)
    found, suppressed = [], []
    for dep in report.get("dependencies", []):
        for v in dep.get("vulns", []):
            package = f"{dep.get('name')} {dep.get('version')}"
            ids = [v.get("id", "?"), *v.get("aliases", [])]
            if any((str(dep.get("name")).lower(), i.lower()) in allowed for i in ids):
                suppressed.append({"package": package, "id": v.get("id", "?")})
            else:
                found.append({"package": package, "id": v.get("id", "?"),
                              "score": "fix: " + (", ".join(v.get("fix_versions", [])) or "none")})
    return found, suppressed


READERS = {"dc-": dependency_check, "npm-": npm_audit, "pip-": pip_audit}


def summarize(run_dir):
    repos = {}
    for path in sorted(run_dir.glob("*.json")):
        for prefix, read in READERS.items():
            if path.name.startswith(prefix):
                repo = path.stem[len(prefix):]
                try:
                    found, suppressed = read(path)
                except (ValueError, KeyError, TypeError) as e:
                    found, suppressed = [{"package": path.name, "id": f"unreadable: {e}",
                                          "score": "?"}], []
                entry = repos.setdefault(repo, {"found": [], "suppressed": [], "scanned": []})
                entry["found"] += found
                entry["suppressed"] += suppressed
                entry["scanned"].append(prefix.rstrip("-"))
    return repos


def markdown(run, repos):
    total = sum(len(r["found"]) for r in repos.values())
    lines = [f"# Dependency scan {run}", "",
             f"**{total} finding(s) at CVSS 7 or more** across {len(repos)} scanned repo(s)." if total
             else f"Clean: nothing at CVSS 7 or more across {len(repos)} scanned repo(s).", ""]
    for repo, r in sorted(repos.items()):
        lines.append(f"## {repo} ({', '.join(r['scanned'])}): {len(r['found'])}")
        for f in r["found"]:
            lines.append(f"- {f['package']}: {f['id']} ({f['score']})")
        for s in r["suppressed"]:
            lines.append(f"- suppressed: {s['package']}: {s['id']}")
        lines.append("")
    return "\n".join(lines)


def main(argv):
    run_dir, results_log = Path(argv[1]), Path(argv[2])
    repos = summarize(run_dir)
    (run_dir / "summary.json").write_text(json.dumps(repos, indent=2, sort_keys=True))
    (run_dir / "summary.md").write_text(markdown(run_dir.name, repos))
    total = sum(len(r["found"]) for r in repos.values())
    detail = ", ".join(f"{k}={len(v['found'])}" for k, v in sorted(repos.items()) if v["found"])
    line = (f"{datetime.now():%Y-%m-%d %H:%M:%S}\t{run_dir.name}\t"
            + (f"findings\t{total} high+ ({detail})" if total else "clean\t0") + "\n")
    with results_log.open("a") as log:
        log.write(line)
    print(line, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
