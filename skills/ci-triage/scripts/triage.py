#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Reads a failed CI run's log and says what kind of failure it is, with the line that shows it.

    triage.py <repo> [<commit>]        the run of that commit (default: the repo's last FAIL)
    triage.py --log <file> [--repo R]  any saved log
    triage.py --recent [N]             the last N failures in the results log, one line each

CI here is cluster-build/ops/ci/ci-check.sh: a secrets scan, the script lint, check-all.sh
(Gradle, npm, pytest) and the mutation gate, in that order, each only if the one before passed.
Its output is ~/ai-env/ci/logs/<repo>-<full sha>.log (a rerun of the same commit overwrites it;
kept 7 days) and one line per run in ~/ai-env/ci/results.log.

Classes, in the order they are looked for (the first that matches wins, because a later stage
never runs after an earlier one fails, and an infrastructure fault makes every later line noise):

    infrastructure  the machine or the network, not the push: rerun after fixing the cause
    secrets         gitleaks found something in the pushed commits
    lint            ShellCheck, ruff or an ops test
    code            does not compile, or a static gate (format, PMD, unused dependency, coverage)
    test            a test failed
    mutation        the mutation gate: tests pass but assert too little
    unknown         nothing recognised: read the log's end

History (results.log) then says whether the failure is new, recurring, or a flake: the same
commit passing in another run is the mark of a flake or of an infrastructure fault since fixed.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

CI = Path.home() / "ai-env" / "ci"
LIVE = Path.home() / "git" / "ai"

# (class, cause, regex). Order matters: see the module text.
SIGNS = [
    ("infrastructure", "shared Node install damaged (two builds unpacked it at once): wait for "
     "CI to be idle, repair ~/.gradle/nodejs, rerun",
     r"Cannot find module .*/\.gradle/nodejs/|\.gradle/nodejs/.*(No such file|ENOENT)"
     r"|problem occurred starting process .*/\.gradle/nodejs/"),
    ("infrastructure", "disk full", r"No space left on device|ENOSPC"),
    ("infrastructure", "out of memory, or the build daemon died",
     r"OutOfMemoryError|Gradle build daemon disappeared|Daemon will be stopped .*expired"),
    ("infrastructure", "the git server or the Maven registry could not be reached",
     r"Could not (resolve|GET|HEAD|download) .*(synology|:3000|repo\.maven|plugins\.gradle)"
     r"|Connection (refused|reset|timed out)|Could not read from remote repository"
     r"|Temporary failure in name resolution|Read timed out|unable to access 'http"),
    ("infrastructure", "CI's own scripts failed (an uncommitted or broken edit in "
     "cluster-build/ops/ci or ops/lint runs for every repo)",
     r"^(ci-check|ci-scope|ci-env|lint|check-all)(\.sh)?: .*(isn't installed|not found|usage:"
     r"|No such file)|ops/ci/[\w.-]+: line \d+:|ops/lint/[\w.-]+: line \d+:"),
    ("infrastructure", "a lock held by another build, or a port already in use",
     r"Timeout waiting to lock|Address already in use|BindException"),
    ("secrets", "gitleaks found a secret in the pushed commits", r"leaks found: [1-9]"),
    ("lint", "ShellCheck, ruff or an ops test", r"^lint: FAILED|^lint [\w.-]+: FAILED"),
    ("code", "does not compile",
     r"> Task :[\w.-]+:compile\w*(Java|Groovy|Kotlin) FAILED|: error: |Compilation failed"
     r"|error TS\d+:|SyntaxError:"),
    ("code", "formatting (run ./gradlew spotlessApply)",
     r"> Task :[\w.-]+:spotless\w* FAILED|format violations"),
    ("code", "PMD", r"> Task :[\w.-]+:pmd\w* FAILED|PMD rule violations were found"),
    ("code", "unused or misdeclared dependency (buildHealth)",
     r"> Task :[\w.-]+:buildHealth FAILED|There were dependency violations"),
    ("code", "coverage below the gate",
     r"> Task :[\w.-]+:jacocoTestCoverageVerification FAILED|Rule violated for bundle"
     r"|Required test coverage of \d+% not reached|ERROR: Coverage for"),
    ("code", "architecture rule (ArchUnit)", r"Architecture Violation"),
    ("test", "a test failed",
     r"> Task :[\w.-]+:test FAILED|\d+ tests? completed, \d+ failed|^\S+ > .* FAILED$"
     r"|^FAILED \S+\.py::|^ FAIL  \S+|Tests:? +\d+ failed|AssertionError"),
    ("mutation", "mutation gate: the changed classes' tests detect too few mutants "
     "(skill kill-mutants)", r"^mutation gate [\w.-]+: .*: FAIL"),
    ("code", "an npm step failed", r"> Task :[\w.-]+:npm\w* FAILED|npm (ERR!|error) "),
    ("unknown", "a Gradle task failed", r"> Task :\S+ FAILED|FAILURE: Build failed|BUILD FAILED"),
]
COMPILED = [(cls, cause, re.compile(rx, re.M)) for cls, cause, rx in SIGNS]

# Lines that look like failures and are not.
NOISE = re.compile(r"non-fatal dependency violations|no leaks found|0 failed|: pass\b")


def classify(text):
    """(class, cause, line number, line) of the first sign in SIGNS' order, else unknown."""
    lines = text.splitlines()
    for cls, cause, rx in COMPILED:
        for n, line in enumerate(lines, 1):
            if rx.search(line) and not NOISE.search(line):
                return cls, cause, n, line.strip()
    last = next((ln.strip() for ln in reversed(lines) if ln.strip()), "")
    return "unknown", "nothing recognised; the log's last line is shown", len(lines), last


def details(text, cls):
    """A few more lines of evidence for the class: the failed tasks, tests or survivors."""
    lines = text.splitlines()
    if cls == "test":
        rx = re.compile(r"^\S+ > .* FAILED$|^FAILED \S+|^ FAIL  \S+|> Task :\S+:test FAILED")
    elif cls == "mutation":
        rx = re.compile(r"^  \S+\.\S+ L\d+: ")
    elif cls == "code":
        rx = re.compile(r": error: |> Task :\S+ FAILED|Rule violated|PMD rule|"
                        r"^(Unused|Used transitive|Existing) dependenc")
    else:
        rx = re.compile(r"> Task :\S+ FAILED")
    seen = []
    for line in lines:
        if rx.search(line) and not NOISE.search(line) and line.strip() not in seen:
            seen.append(line.strip())
    return seen[:12]


def since(text):
    """The base commit the mutation gate compared with, when the log names one."""
    m = re.search(r"changed class\(es\) since ([0-9a-f]{7,40})", text)
    return m.group(1) if m else None


def history(results, repo):
    """The repo's check results, oldest first: (time, sha, outcome) with outcome pass or fail."""
    out = []
    for line in results.splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or parts[1] != repo:
            continue
        if parts[3].startswith("pass"):
            out.append((parts[0], parts[2], "pass"))
        elif parts[3].startswith("FAIL"):
            out.append((parts[0], parts[2], "fail"))
    return out


def verdict(runs, sha):
    """What the history says about a failed commit: (word, sentence)."""
    sha = sha[:7]
    mine = [r for r in runs if r[1] == sha]
    if not mine:
        return "no history", "the results log has no run of this commit"
    if any(r[2] == "pass" for r in mine) and any(r[2] == "fail" for r in mine):
        return "passed on a rerun", (
            f"{sha} failed and passed without a change ({len(mine)} runs): a flake or an "
            "infrastructure fault, not the push")
    first = next(i for i, r in enumerate(runs) if r[1] == sha)
    before = runs[:first]
    last_pass = next((r for r in reversed(before) if r[2] == "pass"), None)
    streak = 0
    for r in reversed(before):
        if r[2] != "fail":
            break
        streak += 1
    later_pass = next((r for r in runs[first + 1:] if r[2] == "pass"), None)
    if streak:
        word, text = "recurring", f"the {streak} run(s) before it failed too: an older break"
    else:
        word, text = "new", "the run before it passed: this push broke it"
    if last_pass:
        text += f"; last pass {last_pass[1]} ({last_pass[0]})"
    if later_pass:
        text += f"; fixed by {later_pass[1]} ({later_pass[0]})"
    return word, text


def last_pass_before(runs, sha):
    sha = sha[:7]
    idx = next((i for i, r in enumerate(runs) if r[1] == sha), None)
    if idx is None:
        return None
    return next((r[1] for r in reversed(runs[:idx]) if r[2] == "pass"), None)


def commits(repo_dir, base, sha):
    """The commits a push added, newest first, each with the files it touched."""
    if not (repo_dir / ".git").exists():
        return []
    cmd = ["git", "-C", str(repo_dir), "log", "--format=%h %an: %s", "--name-only",
           f"{base}..{sha}" if base else f"{sha}", "-n", "15"]
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return done.stdout.strip().splitlines() if done.returncode == 0 else []


def suspects(evidence, commit_lines):
    """Commits whose files are named in the evidence (a class or file name in both)."""
    names = set(re.findall(r"\b([A-Z]\w+)(?:Test)?\b", " ".join(evidence)))
    names |= {n[:-4] for n in names if n.endswith("Test")}
    hits, current = [], None
    for line in commit_lines:
        if re.match(r"^[0-9a-f]{7,} ", line):
            current = line
        elif current and Path(line).stem in names and current not in hits:
            hits.append(current)
    return hits


def find_log(logs, repo, sha):
    found = sorted(logs.glob(f"{repo}-{sha}*.log"))
    return found[0] if found else None


def report(repo, sha, text, results, repo_dir):
    cls, cause, n, line = classify(text)
    runs = history(results, repo)
    word, sentence = verdict(runs, sha)
    if cls == "unknown" and word == "passed on a rerun":
        return [f"{repo} {sha[:7]}: unknown (the saved log is the passing rerun's)",
                f"  history: {word}: {sentence}",
                "  the failed run's output is gone here; its job page in Forgejo still has it"]
    out = [f"{repo} {sha[:7]}: {cls}", f"  cause: {cause}", f"  evidence, line {n}: {line[:220]}"]
    more = [d for d in details(text, cls) if d != line]
    out += [f"    {d[:220]}" for d in more]
    out.append(f"  history: {word}: {sentence}")
    base = since(text) or last_pass_before(runs, sha)
    log = commits(repo_dir, base, sha)
    if log:
        out.append(f"  commits in the push ({base or 'no base'}..{sha[:7]}):")
        heads = [ln for ln in log if re.match(r"^[0-9a-f]{7,} ", ln)]
        out += [f"    {h}" for h in heads]
        hits = suspects([line] + more, log)
        if hits and len(heads) > 1:
            out.append("  touches what failed: " + "; ".join(hits))
    return out


def recent(results, logs, count):
    out = []
    fails = [ln.split("\t") for ln in results.splitlines() if "\tFAIL" in ln][-count:]
    for when, repo, sha, *_ in fails:
        log = find_log(logs, repo, sha)
        if log is None:
            out.append(f"{when}  {repo} {sha}: (log gone)")
            continue
        cls, cause, _, _ = classify(log.read_text(errors="replace"))
        word, _ = verdict(history(results, repo), sha)
        out.append(f"{when}  {repo} {sha}: {cls} ({word}) - {cause.split(':')[0].split('(')[0]}")
    return out


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("repo", nargs="?")
    ap.add_argument("commit", nargs="?")
    ap.add_argument("--log")
    ap.add_argument("--repo", dest="repo_opt")
    ap.add_argument("--recent", nargs="?", const=15, type=int)
    ap.add_argument("--ci", default=str(CI), help="folder with results.log and logs/")
    args = ap.parse_args(argv)
    ci = Path(args.ci)
    results_file = ci / "results.log"
    results = results_file.read_text(errors="replace") if results_file.exists() else ""
    if args.recent:
        print("\n".join(recent(results, ci / "logs", args.recent)))
        return 0
    repo = args.repo or args.repo_opt
    if args.log:
        path = Path(args.log)
        m = re.match(r"(.+)-([0-9a-f]{40})\.log$", path.name)
        repo = repo or (m.group(1) if m else "?")
        sha = args.commit or (m.group(2) if m else "?")
    else:
        if not repo:
            ap.print_usage(sys.stderr)
            return 2
        sha = args.commit
        if not sha:
            fails = [r for r in history(results, repo) if r[2] == "fail"]
            if not fails:
                print(f"triage: {repo} has no failed run in {results_file}", file=sys.stderr)
                return 2
            sha = fails[-1][1]
        path = find_log(ci / "logs", repo, sha)
        if path is None:
            word, sentence = verdict(history(results, repo), sha)
            print(f"triage: no log for {repo} {sha} in {ci / 'logs'} (kept 7 days); "
                  f"history: {word}: {sentence}", file=sys.stderr)
            return 2
    print("\n".join(report(repo, sha, path.read_text(errors="replace"), results, LIVE / repo)))
    print(f"  log: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
