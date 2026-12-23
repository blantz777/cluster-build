#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Mutation-score gates: one for every CI check, one for every deploy.

    gate.py changed <repo> <repo-dir> <base> <commit>   CI: PIT on the classes the push changed
    gate.py deploy <repo>                                deploy: the repo's latest full score
    gate.py targets                                      the targets, as JSON for MUTATION_TARGETS

Both hold a repo to its target from the cluster-build issue that tracks the scores (progress.py:
its "**Target:**" and "**Higher targets:**" lines; MUTATION_TARGET and HIGHER when it can't be
read). MUTATION_TARGETS, the JSON `gate.py targets` prints, is used instead of the issue: a CI
check in a VM (ops/ci/ci-vm.sh) can't reach Forgejo, so the Mac reads the targets and hands them
in. Exit 0: pass; 1: below the target; 2: usage.

changed: the main Java classes added or changed between <base> and <commit> (src/main/java) are
mutated in <repo-dir> with gate.gradle (the whole test set still runs), and the score of their
mutants together must reach the target. A class already below the target on its own may stay
there as long as the change doesn't make it worse: when the score is under the target, it passes
if those classes scored no lower in the latest full run (the "baseline"). New classes have no
baseline and must reach the target. Survivors are listed by method, for the log git-agent reads to
repair a failed pull request check. PIT runs only in CI's own copy, never in ~/git/ai; the copy
can't push while it runs and is put back on <commit> afterwards.

deploy: the repo's score in its latest full run (weekly.sh, ~/ai-env/mutation/runs) must reach the
target. No full run yet: a warning, and the deploy goes on. SKIP_MUTATION=1 skips it.
"""

import json
import os
import shlex
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import progress  # noqa: E402
import report  # noqa: E402

RUNS = Path(os.environ.get("MUTATION_RUNS", "~/ai-env/mutation/runs")).expanduser()
LIMIT = int(os.environ.get("MUTATION_GATE_LIMIT", "4500"))  # seconds for the CI gate's PIT run
STALE_DAYS = 21
SHOWN = 40  # survivors listed in a failure


def targets(opener=None):
    """The tracking issue's targets, or the defaults when it can't be read."""
    given = os.environ.get("MUTATION_TARGETS")
    if given:
        try:
            data = json.loads(given)
            return progress.Targets(float(data["default"]),
                                    {str(r): float(t) for r, t in data["higher"].items()})
        except (ValueError, KeyError, TypeError, AttributeError):
            print("mutation gate: MUTATION_TARGETS isn't the JSON `gate.py targets` prints; "
                  "using the defaults")
            return progress.target_of(None)
    try:
        # The issues token, as progress.py (the read-only token can't read issues); GETs only.
        token = Path(os.path.expanduser(progress.depscan.TOKEN_FILE)).read_text().strip()
        forgejo = progress.depscan.Forgejo(
            token, False, opener or (lambda req: urllib.request.urlopen(req, timeout=10)))
        issue = forgejo.open_issue(progress.REPO, progress.TITLE)
        if issue:
            return progress.target_of(issue.get("body"))
        print("mutation gate: no open tracking issue; using the default targets")
    except Exception as e:  # noqa: BLE001 - any failure falls back to the defaults
        print(f"mutation gate: can't read the targets ({type(e).__name__}); using the defaults")
    return progress.target_of(None)


def latest(repo, runs=None):
    """(run name, mutations.xml) of the newest full run where repo finished, or (None, None)."""
    runs = runs or RUNS
    if not runs.is_dir():
        return None, None
    for run in sorted((d for d in runs.iterdir() if d.is_dir()), reverse=True):
        summary = run / "summary.tsv"
        xml_path = run / repo / "mutations.xml"
        if not summary.is_file() or not xml_path.is_file():
            continue
        for line in summary.read_text().splitlines():
            parts = line.split("\t")
            if len(parts) >= 2 and parts[0] == repo and parts[1] == "ok":
                return run.name, xml_path
    return None, None


def classes_of(files):
    """Fully qualified class names of src/main/java/**/*.java paths."""
    out = []
    for f in files:
        _, sep, rest = f.partition("src/main/java/")
        if sep and rest.endswith(".java") and not rest.endswith("package-info.java"):
            out.append(rest[:-len(".java")].replace("/", "."))
    return sorted(set(out))


def of_classes(mutants, classes):
    """The mutants in these classes or their nested classes."""
    wanted = set(classes)
    return [m for m in mutants if m["class"].split("$")[0] in wanted]


def pct(share):
    return f"{share * 100:.1f}%"


def survivor_lines(survivors):
    rows = sorted(survivors, key=lambda s: (s["class"], s["method"], s["line"]))
    lines = [f"  {report.short(s['class'])}.{s['method']} L{s['line']}: {s['description']}"
             + (" (no test runs it)" if s["status"] == "NO_COVERAGE" else "")
             for s in rows[:SHOWN]]
    if len(rows) > SHOWN:
        lines.append(f"  ... and {len(rows) - SHOWN} more")
    return lines


def verdict(repo, classes, mutants, target, baseline):
    """(passed, lines) for the changed classes' mutants; baseline is (run, mutants) or None."""
    if not mutants:
        return True, [f"mutation gate {repo}: pass, no mutants in the changed classes"]
    survivors = [m for m in mutants if m["status"] in report.SURVIVED]
    score = report.score(mutants, survivors)
    head = (f"mutation gate {repo}: {pct(score)} of {len(mutants)} mutants detected in "
            f"{len(classes)} changed class(es), target {pct(target)}")
    if score >= target:
        return True, [head + ": pass"]
    if baseline and baseline[1]:
        run, old = baseline
        old_score = report.score(old, [m for m in old if m["status"] in report.SURVIVED])
        if score >= old_score:
            return True, [head + f": pass, no lower than in full run {run} ({pct(old_score)})"]
        head += f", and lower than in full run {run} ({pct(old_score)})"
    return False, [head + ": FAIL. Kill these survivors (or show them equivalent):",
                   *survivor_lines(survivors)]


def git(repo_dir, *args):
    return subprocess.run(["git", "-C", str(repo_dir), *args], capture_output=True, text=True,
                          check=True).stdout


def nothing_to_mutate(returncode, has_report, output):
    """PIT ended well without a report because the classes hold no code to mutate (a constants
    holder such as rag-common's RagContract): that is a pass, not a run that didn't finish."""
    return returncode == 0 and not has_report and "No mutations found" in output


def gradle_args():
    """More arguments for the PIT build, from MUTATION_GRADLE_ARGS: a CI check in a VM has no
    registry credential, so ci-vm-guest.sh names the libraries' folders with --include-build."""
    return shlex.split(os.environ.get("MUTATION_GRADLE_ARGS", ""))


def pairs(name_status):
    """(old path, new path) per line of git diff --name-status -M; old is None for an added file
    and the same path for a modified one."""
    out = []
    for line in name_status.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            out.append((None if parts[0] == "A" else parts[1], parts[-1]))
    return out


def code(text):
    """A Java file's lines without its package line, imports, blank lines and whole-line comments
    (a comment is no code to mutate; a line inside a text block is always kept)."""
    out, in_comment, in_text = [], False, False
    for line in (raw.strip() for raw in text.splitlines()):
        if in_comment:
            in_comment = "*/" not in line
        elif in_text:
            out.append(line)
            in_text = '"""' not in line
        elif line.startswith("/*"):
            in_comment = "*/" not in line
        elif line and not line.startswith(("package ", "import ", "//")):
            out.append(line)
            in_text = line.count('"""') % 2 == 1
    return out


def same_code(old, new):
    """True when two versions of a file differ only in where the file is and what is said about
    it: its package, its imports (a class it uses moved), comments and blank lines. Such a file
    has no new behaviour to mutate, so a rename of every package (cluster-build#87) doesn't send
    every class through PIT."""
    return code(old) == code(new)


def changed(repo, repo_dir, base, commit):
    repo_dir = Path(repo_dir)
    base = git(repo_dir, "rev-parse", "--verify", "--end-of-options", base).strip()
    listed = pairs(git(repo_dir, "diff", "--name-status", "-M", "--diff-filter=AMR", base, commit,
                       "--", "*src/main/java/*.java"))
    files = [new for old, new in listed
             if old is None or not same_code(git(repo_dir, "show", f"{base}:{old}"),
                                             git(repo_dir, "show", f"{commit}:{new}"))]
    if len(files) < len(listed):
        print(f"mutation gate {repo}: {len(listed) - len(files)} file(s) left out, only moved or "
              "with other imports")
    classes = classes_of(files)
    if not classes:
        print(f"mutation gate {repo}: pass, no main Java classes changed")
        return 0
    print(f"mutation gate {repo}: PIT on {len(classes)} changed class(es) since {base[:7]}: "
          + ", ".join(report.short(c) for c in classes))
    globs = ",".join(g for c in classes for g in (c, c + "$*"))
    reports = repo_dir / "build" / "reports" / "pitest"
    subprocess.run(["rm", "-rf", str(reports)], check=False)
    # A mutant can send a test's git commands to the copy itself (weekly.sh's first pass did):
    # it can't push, and it's put back on the commit afterwards.
    git(repo_dir, "remote", "set-url", "--push", "origin", "no-push")
    started = time.time()
    try:
        run = subprocess.run(
            ["gtimeout", "-k", "60", str(LIMIT), "./gradlew", "--no-daemon", "-q",
             "-I", str(HERE / "gate.gradle"), "pitest", f"-PgateClasses={globs}",
             *gradle_args()],
            cwd=repo_dir, capture_output=True, text=True, check=False)
    finally:
        git(repo_dir, "checkout", "-q", "--force", "--detach", commit)
        git(repo_dir, "clean", "-q", "-fd")
    xml_path = reports / "mutations.xml"
    if nothing_to_mutate(run.returncode, xml_path.is_file(), run.stdout + run.stderr):
        print(f"mutation gate {repo}: pass, the changed class(es) have nothing to mutate "
              "(constants only)")
        return 0
    if run.returncode != 0 or not xml_path.is_file():
        print((run.stdout + run.stderr)[-4000:])
        why = "timed out" if run.returncode in (124, 137) else f"rc={run.returncode}"
        print(f"mutation gate {repo}: FAIL, PIT didn't finish ({why}, {time.time() - started:.0f}s)")
        return 1
    mutants = of_classes(report.read(xml_path, repo)[0], classes)
    run_name, old_xml = latest(repo)
    baseline = (run_name, of_classes(report.read(old_xml, repo)[0], classes)) if old_xml else None
    passed, lines = verdict(repo, classes, mutants, targets().of(repo), baseline)
    print("\n".join(lines))
    print(f"mutation gate {repo}: took {time.time() - started:.0f}s")
    return 0 if passed else 1


def deploy(repo, now=None):
    if os.environ.get("SKIP_MUTATION") == "1":
        print(f"mutation gate {repo}: skipped (SKIP_MUTATION=1)")
        return 0
    run_name, xml_path = latest(repo)
    if not xml_path:
        print(f"mutation gate {repo}: WARNING, no full mutation run yet; deploying anyway")
        return 0
    mutants, survivors = report.read(xml_path, repo)
    score = report.score(mutants, survivors)
    target = targets().of(repo)
    age = ((now or time.time()) - xml_path.stat().st_mtime) / 86400
    stale = f" (WARNING: {age:.0f} days old)" if age > STALE_DAYS else ""
    head = (f"mutation gate {repo}: {pct(score)} in full run {run_name}{stale}, "
            f"target {pct(target)}")
    if score >= target:
        print(head + ": pass")
        return 0
    print(head + ": FAIL. Raise the score (its mutation-testing issue lists the survivors), "
          "or deploy with SKIP_MUTATION=1.")
    return 1


def main(argv):
    if len(argv) == 6 and argv[1] == "changed":
        return changed(*argv[2:])
    if len(argv) == 3 and argv[1] == "deploy":
        return deploy(argv[2])
    if len(argv) == 2 and argv[1] == "targets":
        t = targets()
        print(json.dumps({"default": t.default, "higher": t.higher}, sort_keys=True))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
