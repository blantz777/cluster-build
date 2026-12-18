#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for triage.py: python3 test_triage.py (run by ops/lint/lint.sh)."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import triage

GRADLE_OK = "> Task :app:compileJava\nBUILD SUCCESSFUL in 9s\n"


def cls(text):
    return triage.classify(text)[0]


def test_each_class_is_recognised():
    assert cls("9:05AM WRN leaks found: 2\n") == "secrets"
    assert cls("lint: FAILED ops/x/test_y.py\nlint cluster-build: FAILED (3 shell)\n") == "lint"
    assert cls("> Task :spock:compileJava FAILED\nFoo.java:3: error: cannot find symbol\n") == "code"
    assert cls("> Task :bible:spotlessJavaCheck FAILED\n") == "code"
    assert cls("> Task :a:pmdMain FAILED\n3 PMD rule violations were found.\n") == "code"
    assert cls("> Task :a:jacocoTestCoverageVerification FAILED\n") == "code"
    assert cls("VerseTest > picksOne() FAILED\n> Task :bible:test FAILED\n") == "test"
    assert cls("12 tests completed, 1 failed\n") == "test"
    assert cls("FAILED tests/test_run.py::test_x - AssertionError\n") == "test"
    assert cls(GRADLE_OK + "mutation gate a: 93.9% of 132 mutants detected in 5 changed "
               "class(es), target 95.0%: FAIL. Kill these survivors:\n") == "mutation"
    assert cls("> Task :a:weird FAILED\n") == "unknown"
    assert cls(GRADLE_OK) == "unknown"


def test_infrastructure_wins_over_what_it_causes():
    node = ("> Task :spock:npmInstall FAILED\n"
            "Error: Cannot find module '/Users/b/.gradle/nodejs/node-v26/bin/npm'\n"
            "> Task :spock:test FAILED\n")
    found = triage.classify(node)
    assert found[0] == "infrastructure" and "Node" in found[1] and found[2] == 2
    start = "> A problem occurred starting process 'command '/U/b/.gradle/nodejs/n/bin/node''\n"
    assert cls("> Task :a:npmInstall FAILED\n" + start) == "infrastructure"
    assert cls("No space left on device\n: error: x\n") == "infrastructure"
    assert cls("Could not GET 'http://synology.blantz.net:3000/api/packages/x'\n") == "infrastructure"
    assert cls("/x/ops/ci/ci-scope.sh: line 12: syntax error\n") == "infrastructure"
    assert cls("> Task :a:npmBuild FAILED\nnpm error code 1\n") == "code"


def test_lines_that_only_look_like_failures():
    assert cls("There were non-fatal dependency violations.\n9:05AM INF no leaks found\n"
               "mutation gate a: 96.2% of 235 mutants detected, target 95.0%: pass\n") == "unknown"
    assert cls("There were dependency violations.\n") == "code"


def test_details_and_base():
    text = ("mutation gate a: PIT on 2 changed class(es) since 3fd99a3: A, B\n"
            "mutation gate a: 90.0% of 10 mutants detected in 2 changed class(es), target 95.0%: FAIL."
            "\n  A.allow L57: changed conditional boundary\n  B.find L9: negated conditional\n")
    assert triage.since(text) == "3fd99a3"
    assert triage.details(text, "mutation") == ["A.allow L57: changed conditional boundary",
                                               "B.find L9: negated conditional"]
    assert triage.since("nothing") is None
    tests = "ATest > one() FAILED\nATest > one() FAILED\n> Task :a:test FAILED\n"
    assert triage.details(tests, "test") == ["ATest > one() FAILED", "> Task :a:test FAILED"]


RESULTS = "\n".join([
    "2026-12-01 10:00:00\tlib\taaaaaaa\tpass\t10s",
    "2026-12-01 10:00:01\tlib\taaaaaaa\tpublished",
    "2026-12-02 10:00:00\tlib\tbbbbbbb\tFAIL rc=1\t10s",
    "2026-12-02 11:00:00\tlib\tccccccc\tFAIL rc=1\t10s",
    "2026-12-02 12:00:00\tlib\tddddddd\tpass (no build change)\t1s",
    "2026-12-03 10:00:00\tlib\teeeeeee\tFAIL rc=1\t10s",
    "2026-12-03 10:05:00\tlib\teeeeeee\tpass\t10s",
    "2026-12-03 10:05:00\tother\tfffffff\tFAIL rc=1\t10s",
]) + "\n"


def test_history_tells_new_from_recurring_from_flake():
    runs = triage.history(RESULTS, "lib")
    assert [r[2] for r in runs] == ["pass", "fail", "fail", "pass", "fail", "pass"]
    word, text = triage.verdict(runs, "bbbbbbb1234")
    assert word == "new" and "last pass aaaaaaa" in text and "fixed by ddddddd" in text
    word, text = triage.verdict(runs, "ccccccc")
    assert word == "recurring" and "1 run(s) before it failed" in text
    assert triage.verdict(runs, "eeeeeee")[0] == "passed on a rerun"
    assert triage.verdict(runs, "0000000")[0] == "no history"
    assert triage.last_pass_before(runs, "ccccccc") == "aaaaaaa"
    assert triage.last_pass_before(runs, "0000000") is None


def test_suspects_are_the_commits_touching_what_failed():
    log = ["abc1234 Ann: change limiter", "src/main/java/a/AddressLimiter.java", "README.md",
           "def5678 Bob: docs", "README.md"]
    assert triage.suspects(["AddressLimiterTest > allows() FAILED"], log) == [
        "abc1234 Ann: change limiter"]
    assert triage.suspects(["nothing named"], log) == []
    assert triage.commits(Path("/no/such/repo"), None, "abc") == []


def test_report_and_recent_from_files():
    with tempfile.TemporaryDirectory() as tmp:
        ci = Path(tmp)
        (ci / "logs").mkdir()
        (ci / "results.log").write_text(RESULTS)
        (ci / "logs" / ("lib-" + "b" * 40 + ".log")).write_text(
            "ATest > one() FAILED\n> Task :lib:test FAILED\n")
        (ci / "logs" / ("lib-" + "e" * 40 + ".log")).write_text(GRADLE_OK)
        lines = triage.report("lib", "b" * 40, (ci / "logs" / ("lib-" + "b" * 40 + ".log"))
                              .read_text(), RESULTS, ci / "none")
        assert lines[0] == "lib bbbbbbb: test"
        assert "evidence, line 1: ATest > one() FAILED" in lines[2]
        assert any("history: new" in ln for ln in lines)
        gone = triage.report("lib", "e" * 40, GRADLE_OK, RESULTS, ci / "none")
        assert "passing rerun" in gone[0]
        recent = triage.recent(RESULTS, ci / "logs", 10)
        assert recent[0].endswith("lib bbbbbbb: test (new) - a test failed")
        assert "(log gone)" in recent[1]
        here = Path(__file__).parent / "triage.py"
        run = subprocess.run([sys.executable, str(here), "lib", "--ci", tmp],
                             capture_output=True, text=True, check=False)
        assert run.returncode == 0 and "lib eeeeeee: unknown" in run.stdout, run.stdout + run.stderr
        assert triage.main(["nope", "--ci", tmp]) == 2
        assert triage.main(["lib", "ccccccc", "--ci", tmp]) == 2
        assert triage.main(["--ci", tmp]) == 2
        assert triage.main(["--recent", "2", "--ci", tmp]) == 0
        assert triage.main(["--log", str(ci / "logs" / ("lib-" + "b" * 40 + ".log")),
                            "--ci", tmp]) == 0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
