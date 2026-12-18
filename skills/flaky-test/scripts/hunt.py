#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Reruns a suspect test many times under different conditions and says which one makes it fail.

    hunt.py <repo> <test filter>[,<filter>...] [--runs N] [--conditions a,b,...]
            [--with <filter>] [--label before|after|<word>] [--seed N]

<test filter> is Gradle's: a.b.FooTest, a.b.FooTest.method, *FooTest. --with adds neighbours to
every run (the rest of the class, or `*` for the whole suite): a test that fails only in company
depends on what ran before it.

Each run is its own test JVM (flaky.gradle, an init script; the repo's build is not changed), all
in one Gradle invocation through the composite build. Conditions (default: all of them):

    plain     nothing changed: how often it fails as it is
    order     random method and class order, a new seed each run (the seed is reported)
    zone      a far-east and a far-west timezone in turn (Pacific/Kiritimati, Pacific/Pago_Pago)
    locale    tr_TR (dotless i), de_DE (decimal comma), ar_SA (other digits) in turn
    parallel  JUnit runs classes and methods concurrently
    starved   a build of its own while three busy processes per core compete for the machine

The tally per condition comes with the failures seen and a reading of the pattern (classify).
The summary is kept in ~/ai-env/flaky/<repo>/<filter>.<label>.json, and a run labelled `after`
is compared with the one labelled `before`. Exit 0: ran; 1: Gradle failed; 2: usage.
"""

import argparse
import json
import os
import random
import re
import subprocess
import sys
from collections import Counter, OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = Path(os.environ.get("AI_WORKSPACE", HERE.parents[3]))
KEEP = Path(os.environ.get("FLAKY_HOME", "~/ai-env/flaky")).expanduser()
ALL = ["plain", "order", "zone", "locale", "parallel", "starved"]
ZONES = ["zone-Pacific_Kiritimati", "zone-Pacific_Pago_Pago"]
LOCALES = ["locale-tr_TR", "locale-de_DE", "locale-ar_SA"]

# Words in a failure that point at a cause, whatever the condition.
MESSAGE_SIGNS = [
    (r"Address already in use|BindException|port \d+ .*in use", "port clash: a fixed port; "
     "ask for port 0 and read back the one given"),
    (r"ConcurrentModificationException", "a collection shared between threads: use a "
     "concurrent one or confine it"),
    (r"FileAlreadyExists|NoSuchFile|AccessDenied|DirectoryNotEmpty|Stream closed", "file clash: "
     "tests share a path; give each a @TempDir"),
    (r"[Tt]imed? ?out|ConditionTimeout|within \d+ ?(ms|s|seconds)", "a wait that is too short "
     "or never signalled: wait on the event (latch, Awaitility), not on the clock"),
    (r"InterruptedException|RejectedExecution|executor.*(shut|terminated)", "work outliving its "
     "test: stop and await the executor in @AfterEach"),
    (r"DateTime|LocalDate|ZonedDateTime|Instant|\b20\d\d-\d\d-\d\d\b|Clock", "time: inject a "
     "fixed Clock and a fixed zone; never compare with now()"),
    (r"NumberFormat|DecimalFormat|[0-9],[0-9]+\b.*expected|toUpperCase|toLowerCase", "locale: "
     "pass Locale.ROOT to format, parse and case conversion"),
]


def plan(conditions, runs, seed):
    """The run list: `runs` of each condition, as cond:seed entries, conditions interleaved."""
    rng = random.Random(seed)
    per = OrderedDict()
    for cond in conditions:
        if cond == "zone":
            per[cond] = [ZONES[i % len(ZONES)] for i in range(runs)]
        elif cond == "locale":
            per[cond] = [LOCALES[i % len(LOCALES)] for i in range(runs)]
        else:
            per[cond] = [cond] * runs
    out = []
    for i in range(runs):
        for cond in conditions:
            out.append(f"{per[cond][i]}:{rng.randrange(1, 2**31)}")
    return out


def family(cond):
    return cond.split("-", 1)[0]


def read_runs(text):
    """runs.tsv → dicts (run, cond, seed, tests, failed, failures)."""
    out = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        failures = [f for f in (parts[5].split(" || ") if len(parts) > 5 else []) if f]
        out.append({"run": int(parts[0]), "cond": parts[1], "seed": parts[2],
                    "tests": int(parts[3]), "failed": int(parts[4]), "failures": failures})
    return out


def test_of(failure):
    """The test's name from a failure line (Class.method() :: why)."""
    return failure.split(" :: ")[0]


def failing_tests(runs):
    """Every test that failed in some run, most often first."""
    return [t for t, _ in Counter(test_of(f) for r in runs for f in r["failures"]).most_common()]


def tally(runs, test=None):
    """Per condition family: runs, runs with a failure (of `test`, when given), rate, and the
    conditions and seeds that failed."""
    out = OrderedDict()
    for r in runs:
        t = out.setdefault(family(r["cond"]), {"runs": 0, "bad": 0, "where": [], "empty": 0})
        t["runs"] += 1
        if r["tests"] == 0:
            t["empty"] += 1
        failed = r["failed"] if test is None else any(test_of(f) == test for f in r["failures"])
        if failed:
            t["bad"] += 1
            t["where"].append(f'{r["cond"]} seed {r["seed"]}' if family(r["cond"]) == "order"
                              else r["cond"])
    for t in out.values():
        t["rate"] = round(100.0 * t["bad"] / t["runs"], 1) if t["runs"] else 0.0
    return out


def classify(tallies, failures):
    """Sentences reading the pattern of which conditions fail, most telling first. `failures`
    is the text of the failures the tallies count."""
    rate = {k: v["rate"] for k, v in tallies.items()}
    plain = rate.get("plain", 0.0)
    out = []
    if not any(rate.values()):
        return ["no failure in any run: raise --runs, add --with <the class or *> so it runs in "
                "company, or it fails only on CI's machine (load, another build at the same time)"]
    if rate and all(v == 100.0 for v in rate.values()):
        return ["it fails every time under every condition: not flaky, simply failing"]

    def only(name):
        return rate.get(name, 0) > 0 and rate.get(name, 0) >= 3 * max(plain, 0.1)

    if "order" in rate and plain == 100.0 and rate["order"] < 100.0:
        out.append("order dependence: it fails in the usual order and passes when the order "
                   "changes, so a test that usually runs before it leaves state behind (a "
                   "static, a file, a system property). Reset that state in @BeforeEach or "
                   "stop sharing it")
    if only("order"):
        out.append("order dependence or shared static state: it fails when the order changes. "
                   "Rerun one failing seed (--conditions order --seed N --runs 1) and bisect "
                   "which test before it leaves state behind; reset that state in @BeforeEach "
                   "or stop sharing it")
    if only("zone"):
        out.append("time zone: the test or the code uses the default zone or today's date. "
                   "Inject a Clock and a ZoneId; build expected values from the same clock")
    if only("locale"):
        out.append("locale: formatting, parsing or case conversion uses the default locale. "
                   "Pass Locale.ROOT (or the locale meant) explicitly")
    if only("parallel"):
        out.append("shared state under concurrency: a static, a fixed port or a shared file or "
                   "folder. Give each test its own (@TempDir, port 0), or mark the class "
                   "@Execution(SAME_THREAD) if it must own something global")
    if only("starved"):
        out.append("timing: a sleep, a short timeout or an assumption that a thread has run by "
                   "now. Wait for the event itself (latch, future, Awaitility) with a generous "
                   "limit; never sleep-then-assert")
    if 0 < plain < 100.0 and not out:
        out.append("it fails as it is, whatever the condition: a race in the code under test "
                   "or in the test (async work asserted before it finished), or something "
                   "outside the JVM (network, a real clock edge, a service). Read the failures")
    for rx, text in MESSAGE_SIGNS:
        if re.search(rx, failures):
            out.append("in the failures: " + text)
    if not out:
        out.append("no one condition stands out: compare the rates above and read the failures")
    return out


def table(tallies):
    lines = [f"  {'condition':<10}{'runs':>6}{'failed':>8}{'rate':>8}"]
    for name, t in tallies.items():
        lines.append(f"  {name:<10}{t['runs']:>6}{t['bad']:>8}{t['rate']:>7}%")
        if t["empty"]:
            lines.append(f"    warning: {t['empty']} run(s) ran no test at all: check the filter")
        for where, n in Counter(t["where"]).most_common(4):
            lines.append(f"    {where}" + (f" x{n}" if n > 1 else ""))
    return lines


def render(runs):
    """The whole report: all runs together, then each failing test with its own reading."""
    lines = ["any test:"] + table(tally(runs))
    tests = failing_tests(runs)
    if not tests:
        return lines + ["reading:"] + [f"  - {n}" for n in classify(tally(runs), "")]
    for test in tests[:8]:
        mine = [f for r in runs for f in r["failures"] if test_of(f) == test]
        lines.append(f"{test}:")
        lines += table(tally(runs, test))
        for why, n in Counter(f.split(" :: ", 1)[-1][:200] for f in mine).most_common(3):
            lines.append(f"  {n}x {why}")
        lines.append("  reading:")
        lines += [f"    - {n}" for n in classify(tally(runs, test), " ".join(mine))]
    return lines


def compare(before, after):
    """Lines setting an earlier summary beside this one, condition by condition."""
    lines = ["before → after:"]
    for name in after:
        b = before.get(name)
        if b is None:
            continue
        lines.append(f"  {name:<10}{b['rate']:>6}% of {b['runs']} → "
                     f"{after[name]['rate']}% of {after[name]['runs']}")
    return lines


def gradle(repo, filters, entries):
    """One Gradle build running the entries in order; its exit code."""
    cmd = ["./gradlew", "--console=plain", "-q", "-I", str(HERE / "flaky.gradle"),
           f"-PflakyProject={repo}", f"-PflakyTests={filters}", f"-PflakyPlan={','.join(entries)}",
           f":{repo}:flakyHunt"]
    return subprocess.run(cmd, cwd=WORKSPACE / "cluster-build", stdout=subprocess.DEVNULL,
                          check=False).returncode


def slug(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")[:120]


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("repo")
    ap.add_argument("tests")
    ap.add_argument("--runs", type=int, default=20, help="runs per condition (default 20)")
    ap.add_argument("--conditions", default=",".join(ALL))
    ap.add_argument("--with", dest="company", action="append", default=[])
    ap.add_argument("--label", default="run")
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args(argv)
    conditions = [c for c in args.conditions.split(",") if c]
    bad = [c for c in conditions if c not in ALL]
    repo_dir = WORKSPACE / args.repo
    if bad or args.runs < 1 or not (repo_dir / "build.gradle").exists():
        print(f"hunt: {'unknown condition ' + ','.join(bad) if bad else 'no such Gradle repo'}"
              f" ({repo_dir}); conditions: {', '.join(ALL)}", file=sys.stderr)
        return 2
    seed = args.seed if args.seed is not None else random.randrange(1, 2**31)
    entries = plan(conditions, args.runs, seed)
    if args.seed is not None and conditions == ["order"]:
        entries = [f"order:{args.seed}"] * args.runs  # replay one order exactly
    filters = ",".join([args.tests] + args.company)
    out = repo_dir / "build" / "flaky" / "runs.tsv"
    out.unlink(missing_ok=True)
    calm = [e for e in entries if not e.startswith("starved")]
    starved = [e for e in entries if e.startswith("starved")]
    code = gradle(args.repo, filters, calm) if calm else 0
    if code == 0 and starved:
        # Three busy processes per core: the test JVM gets about a quarter of its usual time.
        # (Background priority, taskpolicy -b, starves the build itself for many minutes.)
        burners = [subprocess.Popen(["/usr/bin/yes"], stdout=subprocess.DEVNULL)
                   for _ in range(3 * (os.cpu_count() or 4))]
        try:
            code = gradle(args.repo, filters, starved)
        finally:
            for b in burners:
                b.terminate()
    if code != 0 or not out.exists():
        print("hunt: Gradle failed before the runs finished (does the code compile? is another "
              "build using the Node install?)", file=sys.stderr)
        return 1
    runs = read_runs(out.read_text())
    tallies = tally(runs)
    print(f"{args.repo} {filters}: {len(runs)} runs, plan seed {seed}")
    print("\n".join(render(runs)))
    keep = KEEP / args.repo
    keep.mkdir(parents=True, exist_ok=True)
    name = slug(args.tests)
    (keep / f"{name}.{slug(args.label)}.json").write_text(json.dumps(
        {"filters": filters, "seed": seed, "tallies": tallies, "runs": runs}, indent=1))
    before = keep / f"{name}.before.json"
    if args.label != "before" and before.exists():
        print("\n".join(compare(json.loads(before.read_text())["tallies"], tallies)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
