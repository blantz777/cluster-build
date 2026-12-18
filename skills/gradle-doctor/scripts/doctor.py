#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Measures a repo's Gradle build and lists what makes it slow or never up to date.

    doctor.py <repo> [--task check] [--only rerun,config,cc,daemons] [--force]

Through the composite build (cluster-build), for the project named:

    rerun    builds <task> once to settle, then again with nothing changed. The second build
             should run no task: every task that ran again is listed with Gradle's own reason
             (--info) and its time. This is the main check.
    config   times configuration alone (`help`), and counts the tasks each project created when
             none was asked for: eager task creation.
    cc       stores the configuration cache for <task> without running it (--dry-run) and lists
             the problems Gradle reports. Nothing in the build is switched over.
    daemons  the Gradle daemons alive on this machine, idle or busy, and the memory they hold.

It changes no build file. It writes into the repo's build folders like any local build, so it
refuses to start while CI is running (the frontend apps share one Node install) unless --force.
Exit 0: ran; 1: a build failed; 2: usage or CI busy.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = Path(os.environ.get("AI_WORKSPACE", HERE.parents[3]))
STEPS = ["rerun", "config", "cc", "daemons"]

TASK_LINE = re.compile(r"^> Task (:\S+)(?: (UP-TO-DATE|FROM-CACHE|NO-SOURCE|SKIPPED|FAILED))?$")
NOT_UP_TO_DATE = re.compile(r"^Task '(:\S+)' is not up-to-date because:$")
CACHING_OFF = re.compile(r"^Caching disabled for task '(:\S+)' because:$")

# Gradle's reason → what it usually means and the fix.
ADVICE = [
    (r"has not declared any outputs", "no outputs declared: declare `outputs.file/dir`, or "
     "`outputs.upToDateWhen { true }` for a check that writes nothing"),
    (r"Task\.upToDateWhen is false|upToDateWhen", "an `outputs.upToDateWhen { false }`: remove "
     "it, or declare the real inputs"),
    (r"Input property '.*' has changed|Value of input property", "an input changes every "
     "build: a timestamp, a random value, an absolute path or an environment read; make it "
     "stable or leave it out of the inputs"),
    (r"Output property .* file .* has (changed|been removed)|has been removed", "another task "
     "or the task itself rewrites or deletes its outputs (overlapping output folders, a "
     "`clean` in the chain, a timestamp written into a file)"),
    (r"Input property .* file .* has (changed|been added|been removed)", "an input file "
     "changes between builds: an earlier task regenerates it with new content (timestamp, "
     "ordering), or the input folder holds outputs"),
    (r"No history is available", "first run, or its outputs were cleaned: not a fault if the "
     "settle build was the first after a clean"),
    (r"Class path of task .* has changed", "the build script classpath changed: build-logic "
     "was rebuilt with different bytes (timestamps in its jar, non-reproducible archive)"),
    (r"Task is untracked because", "untracked on purpose by its plugin (`doNotTrackState`, "
     "`@UntrackedTask`): it runs every build; accept it if it is cheap, else leave it out of "
     "`check` and run it in CI only"),
]


def parse_build(text):
    """--info console output → (tasks: {path: outcome}, reasons: {path: [lines]})."""
    tasks, reasons = OrderedDict(), {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = TASK_LINE.match(line)
        if m:
            tasks[m.group(1)] = (m.group(2) or "executed").lower()
        m = NOT_UP_TO_DATE.match(line)
        if m:
            why = []
            i += 1
            while i < len(lines) and lines[i].startswith("  "):
                why.append(lines[i].strip())
                i += 1
            reasons[m.group(1)] = why
            continue
        i += 1
    return tasks, reasons


def advice(reason_lines):
    text = " ".join(reason_lines)
    for rx, tip in ADVICE:
        if re.search(rx, text):
            return tip
    return "read the reason; `./gradlew <task> --info` twice shows it again"


def read_times(text):
    """doctor.gradle's file → (task ms {path: ms}, outcomes {path: outcome}, realized [(project,
    count, names)])."""
    ms, outcomes, realized = {}, {}, []
    for line in text.splitlines():
        parts = line.split("\t")
        if parts[0] == "task" and len(parts) >= 4:
            ms[parts[1]] = int(parts[2])
            outcomes[parts[1]] = parts[3]
        elif parts[0] == "realized" and len(parts) >= 3:
            realized.append((parts[1], int(parts[2]), parts[3] if len(parts) > 3 else ""))
    return ms, outcomes, realized


def rerun_report(tasks, reasons, ms, seconds):
    """Lines for the second build: what ran again and why."""
    # A task with no reason and no time is a lifecycle task (check, build): nothing ran in it.
    again = [t for t, o in tasks.items()
             if o == "executed" and (t in reasons or ms.get(t, 0) > 0)]
    total = len(tasks)
    lines = [f"second build, nothing changed: {seconds:.1f}s, {total} tasks, "
             f"{len(again)} ran again"]
    if not again:
        return lines + ["  every task was up to date"]
    for t in sorted(again, key=lambda t: -ms.get(t, 0)):
        why = reasons.get(t, [])
        lines.append(f"  {t}  {ms.get(t, 0)} ms")
        lines += [f"      {w[:200]}" for w in why[:3]]
        lines.append(f"      → {advice(why)}")
    cost = sum(ms.get(t, 0) for t in again)
    lines.append(f"  time in tasks that should not have run: {cost / 1000:.1f}s")
    return lines


def config_report(seconds, realized, project):
    lines = [f"configuration alone (`help`, daemon warm): {seconds:.1f}s"]
    mine = sorted(realized, key=lambda r: -r[1])
    busy = [r for r in mine if r[1] >= 3]
    if not busy:
        return lines + ["  no project created 3 or more tasks unasked: tasks are lazy"]
    lines.append("  tasks created though only `help` was asked for (eager creation costs "
                 "configuration time on every build):")
    for name, count, names in busy[:10]:
        mark = "  ←" if name.split(":")[0] == project else ""
        lines.append(f"    {name}: {count} ({names} ...){mark}")
    lines.append("  → look for tasks.create, tasks.all, tasks.withType(X) { } without "
                 "configureEach, tasks.getByName, and plugins that do the same")
    return lines


def cc_report(text):
    """Configuration cache lines from a --dry-run with problems as warnings."""
    lines = []
    m = re.search(r"(\d+) problems? (?:was|were) found (?:storing|reusing) the configuration "
                  r"cache(?:, (\d+) of which seem unique)?", text)
    if "Configuration cache entry stored" in text and not m:
        return ["configuration cache: stored with no problems; "
                "`org.gradle.configuration-cache=true` in gradle.properties would turn it on"]
    if not m:
        tail = [ln for ln in text.splitlines() if ln.strip()][-3:]
        return ["configuration cache: no verdict in the output:"] + [f"  {t[:200]}" for t in tail]
    lines.append(f"configuration cache: {m.group(1)} problem(s)"
                 + (f", {m.group(2)} unique" if m.group(2) else ""))
    seen = []
    for ln in text.splitlines():
        if ln.startswith("- ") and ln not in seen:
            seen.append(ln)
    lines += [f"  {s[:220]}" for s in seen[:15]]
    report = re.search(r"See the complete report at (\S+)", text)
    if report:
        lines.append(f"  report: {report.group(1)}")
    lines.append("  → usual causes: `project` or `rootProject` read inside a task action; "
                 "System.getenv/getProperty at execution time outside providers; a task that "
                 "holds a Configuration or another Task; `afterEvaluate` wiring")
    return lines


def daemons_report(ps_text):
    """`ps -axo pid,rss,etime,command` text → lines for the Gradle daemons."""
    found = []
    for line in ps_text.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or "GradleDaemon" not in parts[3] or not parts[0].isdigit():
            continue
        version = re.search(r"GradleDaemon (\S+)", parts[3])
        found.append((int(parts[0]), int(parts[1]) / 1048576.0, parts[2],
                      version.group(1) if version else "?"))
    if not found:
        return ["daemons: none running"]
    total = sum(f[1] for f in found)
    lines = [f"daemons: {len(found)} alive holding {total:.1f} GB"]
    lines += [f"  pid {pid}  {gb:.1f} GB  up {up}  Gradle {v}" for pid, gb, up, v in found]
    if len(found) > 1:
        lines.append("  → more than one daemon means builds started with different JVM "
                     "settings or Java homes (each combination gets its own). Align "
                     "org.gradle.jvmargs across the repos; `./gradlew --stop` frees the idle "
                     "ones; org.gradle.daemon.idletimeout (ms) shortens how long they wait")
    return lines


def gradle(args, out_file=None, cwd=None):
    """Runs gradlew in cluster-build; returns (exit code, output, seconds)."""
    cmd = ["./gradlew", "--console=plain", "-I", str(HERE / "doctor.gradle")]
    if out_file:
        cmd.append(f"-Ddoctor.out={out_file}")
    start = time.time()
    done = subprocess.run(cmd + args, cwd=cwd or WORKSPACE / "cluster-build", text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    return done.returncode, done.stdout, time.time() - start


def ci_busy():
    return subprocess.run(["pgrep", "-f", "ci-check.sh"], capture_output=True,
                          check=False).returncode == 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("repo")
    ap.add_argument("--task", default="check")
    ap.add_argument("--only", default=",".join(STEPS))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    steps = [s for s in args.only.split(",") if s]
    if any(s not in STEPS for s in steps) or not (WORKSPACE / "cluster-build" / "gradlew").exists():
        print(f"doctor: steps are {', '.join(STEPS)}; workspace {WORKSPACE}", file=sys.stderr)
        return 2
    target = f":{args.repo}:{args.task}"
    builds = [s for s in steps if s != "daemons"]
    if builds and ci_busy() and not args.force:
        print("doctor: CI is running; try again when it is idle (or --force)", file=sys.stderr)
        return 2
    rc = 0
    with tempfile.TemporaryDirectory() as tmp:
        if "rerun" in steps:
            code, out, first = gradle([target])
            if code != 0:
                print(out[-3000:])
                print(f"doctor: {target} fails; fix the build first", file=sys.stderr)
                return 1
            times = Path(tmp) / "rerun.tsv"
            code, out, secs = gradle([target, "--info"], times)
            if code != 0:
                print(out[-2000:])
            tasks, reasons = parse_build(out)
            ms, _, _ = read_times(times.read_text() if times.exists() else "")
            print(f"{target}: settle build {first:.1f}s")
            print("\n".join(rerun_report(tasks, reasons, ms, secs)))
            rc = rc or (1 if code else 0)
        if "config" in steps:
            gradle(["help", "-q"])  # warm the daemon so only configuration is timed
            times = Path(tmp) / "config.tsv"
            code, out, secs = gradle(["help", "-q"], times)
            _, _, realized = read_times(times.read_text() if times.exists() else "")
            print("\n".join(config_report(secs, realized, args.repo)))
            rc = rc or (1 if code else 0)
        if "cc" in steps:
            code, out, _ = gradle([target, "--dry-run", "--configuration-cache",
                                   "--configuration-cache-problems=warn"])
            print("\n".join(cc_report(out)))
    if "daemons" in steps:
        ps = subprocess.run(["ps", "-axo", "pid=,rss=,etime=,command="], capture_output=True,
                            text=True, check=False).stdout
        # ps gives rss in KiB; daemons_report divides by 1048576 to get GiB.
        print("\n".join(daemons_report(ps)))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
