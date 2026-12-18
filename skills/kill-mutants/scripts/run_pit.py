#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Runs PIT on the classes a change touched, in a scratch copy of the workspace (cluster-build#58).

    run_pit.py <repo> [--base <ref>]        the main classes changed since <ref> (default
                                            origin/master), uncommitted and untracked ones too
    run_pit.py <repo> --classes a.B,a.C     these classes (nested ones included)
    run_pit.py <repo> --all                 the whole repo
        [--near]        run only the tests named after the classes (a.B*): a quick loop while
                        writing tests; finish without it, as CI's gate runs every test
        [--with <repo>] also carry that repo's uncommitted files into the copy (repeatable)
        [--limit <s>]   stop PIT after this many seconds (default 2700)

PIT never runs in the live checkouts: a mutant once sent a test's git commands to the real repo.
The copy is $MUTATION_SCRATCH (default ~/ai-env/mutation/skill): a clone of every repo of the
composite build at the live checkout's HEAD, unable to push, with <repo>'s uncommitted files laid
over it. So write tests in the live checkout and run this again. Its build directories are kept
between runs, which makes the next run quicker.

The report is copied to <scratch>/reports/<repo>/ (mutations.xml, index.html) and the survivors
are printed (survivors.py). Exit 0: PIT finished; 1: it didn't; 2: usage or nothing to mutate.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import survivors as report  # noqa: E402

WORKSPACE = Path(os.environ.get("AI_WORKSPACE", HERE.parents[3]))
SCRATCH = Path(os.environ.get("MUTATION_SCRATCH", "~/ai-env/mutation/skill")).expanduser()
MAIN = "src/main/java/"


def git(repo_dir, *args, check=True):
    return subprocess.run(["git", "-C", str(repo_dir), *args], check=check,
                          capture_output=True, text=True).stdout


def included(workspace):
    """The repos of the composite build, from cluster-build's settings.gradle, plus what it needs."""
    text = (workspace / "cluster-build" / "settings.gradle").read_text()
    block = re.search(r"\[(.*?)\]\.each", text, re.S)
    names = re.findall(r"'([^']+)'", block.group(1)) if block else []
    return [n for n in ["cluster-build", "build-logic", *names] if (workspace / n / ".git").exists()]


def project_of(repo_dir):
    """The repo's Gradle name (rootProject.name), which is its name in the composite build."""
    settings = repo_dir / "settings.gradle"
    found = re.search(r"rootProject\.name\s*=\s*['\"]([^'\"]+)", settings.read_text())
    return found.group(1) if found else repo_dir.name


def classes_of(files):
    """Fully qualified class names of src/main/java/**/*.java paths."""
    out = set()
    for f in files:
        _, sep, rest = f.partition(MAIN)
        if sep and rest.endswith(".java") and not rest.endswith("package-info.java"):
            out.add(rest[:-len(".java")].replace("/", "."))
    return sorted(out)


def changed_files(repo_dir, base):
    """Files that differ from base in the working tree, and untracked ones; deleted ones left out."""
    names = git(repo_dir, "diff", "--name-only", "--diff-filter=AMR", base).split("\n")
    names += git(repo_dir, "ls-files", "--others", "--exclude-standard").split("\n")
    return sorted({n for n in names if n})


def globs(classes):
    return ",".join(g for c in classes for g in (c, c + "$*"))


def near_tests(classes):
    return ",".join(c + "*" for c in classes)


def sync(name, workspace, scratch):
    """Puts the scratch clone of a repo on the live checkout's HEAD; it can't push."""
    live, copy = workspace / name, scratch / name
    if not (copy / ".git").exists():
        subprocess.run(["git", "clone", "-q", "--no-checkout", str(live), str(copy)], check=True)
    git(copy, "remote", "set-url", "--push", "origin", "no-push")
    git(copy, "fetch", "-q", str(live), "HEAD")
    git(copy, "checkout", "-q", "--force", "--detach", "FETCH_HEAD")
    git(copy, "clean", "-q", "-fd")  # ignored build output stays: the next build is incremental


def overlay(name, workspace, scratch):
    """Lays the live checkout's uncommitted and untracked files over the scratch clone."""
    live, copy = workspace / name, scratch / name
    count = 0
    for line in git(live, "status", "--porcelain", "-uall", "--no-renames").split("\n"):
        if not line:
            continue
        path = line[3:].strip('"')
        if (live / path).is_file():
            (copy / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(live / path, copy / path)
        else:
            (copy / path).unlink(missing_ok=True)
        count += 1
    return count


def command(project, classes, near, scratch):
    cmd = ["./gradlew", "--console=plain", "-q", "-I", str(HERE / "pit.gradle"),
           f":{project}:pitest"]
    if classes:
        cmd.append(f"-PmutClasses={globs(classes)}")
        if near:
            cmd.append(f"-PmutTests={near_tests(classes)}")
    return cmd


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("repo")
    parser.add_argument("--base", default="origin/master")
    parser.add_argument("--classes")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--near", action="store_true")
    parser.add_argument("--with", dest="also", action="append", default=[])
    parser.add_argument("--limit", type=int, default=2700)
    args = parser.parse_args(argv)

    live = WORKSPACE / args.repo
    if not (live / ".git").exists():
        print(f"run_pit: no repo {live}", file=sys.stderr)
        return 2
    if args.all:
        classes = []
    elif args.classes:
        classes = sorted(set(args.classes.split(",")))
    else:
        classes = classes_of(changed_files(live, args.base))
        if not classes:
            print(f"run_pit: no main Java class in {args.repo} differs from {args.base}; "
                  "name some with --classes, or use --all")
            return 2
    print(f"run_pit: {args.repo}: "
          + (f"{len(classes)} class(es): " + ", ".join(c.rsplit('.', 1)[-1] for c in classes)
             if classes else "every class")
          + (" (only their own tests)" if args.near and classes else ""))

    SCRATCH.mkdir(parents=True, exist_ok=True)
    for name in included(WORKSPACE):
        sync(name, WORKSPACE, SCRATCH)
    for name in [args.repo, *args.also]:
        print(f"run_pit: {overlay(name, WORKSPACE, SCRATCH)} uncommitted file(s) of {name} "
              "carried into the copy")

    copy = SCRATCH / args.repo
    out = copy / "build" / "reports" / "pitest"
    shutil.rmtree(out, ignore_errors=True)
    started = time.time()
    log = SCRATCH / "reports" / f"{args.repo}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        with log.open("w") as sink:
            run = subprocess.run(command(project_of(copy), classes, args.near, SCRATCH),
                                 cwd=SCRATCH / "cluster-build", stdout=sink,
                                 stderr=subprocess.STDOUT, timeout=args.limit, check=False)
        rc = run.returncode
    except subprocess.TimeoutExpired:
        rc = 124
    took = time.time() - started
    xml_path = out / "mutations.xml"
    if rc != 0 or not xml_path.is_file():
        tail = log.read_text(errors="replace")
        if rc == 0 and "No mutations found" in tail:
            print(f"run_pit: nothing to mutate in those classes ({took:.0f}s)")
            return 2
        print(tail[-3000:])
        print(f"run_pit: PIT didn't finish (rc={rc}, {took:.0f}s); the whole log: {log}")
        return 1
    kept = SCRATCH / "reports" / args.repo
    shutil.rmtree(kept, ignore_errors=True)
    shutil.copytree(out, kept)
    print(f"run_pit: PIT finished in {took:.0f}s; report: {kept}/mutations.xml (index.html "
          "beside it)\n")
    print("\n".join(report.listing(report.read(kept / "mutations.xml"), live / MAIN)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
