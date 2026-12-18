#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for doctor.py: python3 test_doctor.py (run by ops/lint/lint.sh)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import doctor

INFO = """> Task :build-logic:jar UP-TO-DATE
> Task :app:compileJava UP-TO-DATE
Task ':app:npmTest' is not up-to-date because:
  Task has not declared any outputs despite executing actions.
some other line
> Task :app:npmTest
Task ':app:gen' is not up-to-date because:
  Output property '$1' file /x/Gen.java has changed.
  Input property 'stamp' has changed for task ':app:gen'
> Task :app:gen
> Task :app:test FROM-CACHE
> Task :app:resources NO-SOURCE
> Task :app:check
"""


def test_build_output_is_read():
    tasks, reasons = doctor.parse_build(INFO)
    assert list(tasks.items()) == [
        (":build-logic:jar", "up-to-date"), (":app:compileJava", "up-to-date"),
        (":app:npmTest", "executed"), (":app:gen", "executed"), (":app:test", "from-cache"),
        (":app:resources", "no-source"), (":app:check", "executed")]
    assert reasons[":app:npmTest"] == ["Task has not declared any outputs despite executing actions."]
    assert len(reasons[":app:gen"]) == 2


def test_each_reason_has_advice():
    tip = doctor.advice
    assert "no outputs declared" in tip(["Task has not declared any outputs despite executing actions."])
    assert "upToDateWhen" in tip(["Task.upToDateWhen is false."])
    assert "changes every build" in tip(["Input property 'stamp' has changed for task ':a'"])
    assert "rewrites or deletes its outputs" in tip(["Output property 'x' file /a has changed."])
    assert "input file changes" in tip(["Input property 'src' file /a/B.java has changed."])
    assert "first run" in tip(["No history is available."])
    assert "build script classpath" in tip(["Class path of task ':a' has changed from x to y."])
    assert "untracked on purpose" in tip(["Task is untracked because: Always prints output"])
    assert tip(["something new"]).startswith("read the reason")


def test_rerun_report_lists_real_work_only():
    tasks, reasons = doctor.parse_build(INFO)
    ms = {":app:npmTest": 999, ":app:gen": 12, ":app:check": 0}
    lines = doctor.rerun_report(tasks, reasons, ms, 2.14)
    assert lines[0] == "second build, nothing changed: 2.1s, 7 tasks, 2 ran again"
    assert lines[1] == "  :app:npmTest  999 ms"  # slowest first
    assert not any(":app:check" in ln for ln in lines)  # a lifecycle task did nothing
    assert lines[-1] == "  time in tasks that should not have run: 1.0s"
    clean = doctor.rerun_report({":a:b": "up-to-date"}, {}, {}, 1.0)
    assert clean[1] == "  every task was up to date"


def test_times_file_and_configuration():
    text = ("task\t:app:test\t1500\texecuted\ntask\t:app:jar\t3\tup-to-date\n"
            "realized\tlib\t5\ttest check clean\nrealized\tapp\t2\tjar\nrealized\tother\t0\t\n"
            "junk\n")
    ms, outcomes, realized = doctor.read_times(text)
    assert ms == {":app:test": 1500, ":app:jar": 3} and outcomes[":app:jar"] == "up-to-date"
    assert realized == [("lib", 5, "test check clean"), ("app", 2, "jar"), ("other", 0, "")]
    lines = doctor.config_report(0.84, realized, "lib")
    assert lines[0] == "configuration alone (`help`, daemon warm): 0.8s"
    assert any(ln.startswith("    lib: 5 (test check clean ...)") and ln.endswith("←") for ln in lines)
    assert not any("app: 2" in ln for ln in lines)
    assert "tasks are lazy" in doctor.config_report(0.5, [("app", 2, "jar")], "app")[1]


def test_configuration_cache_verdicts():
    ok = doctor.cc_report("Configuration cache entry stored.\nBUILD SUCCESSFUL\n")
    assert ok[0].startswith("configuration cache: stored with no problems")
    bad = doctor.cc_report(
        "2 problems were found storing the configuration cache, 1 of which seem unique.\n"
        "- Task `:a:b` of type `X`: invocation of 'Task.project' at execution time is unsupported.\n"
        "- Task `:a:b` of type `X`: invocation of 'Task.project' at execution time is unsupported.\n"
        "See the complete report at file:///x/report.html\nConfiguration cache entry stored.\n")
    assert bad[0] == "configuration cache: 2 problem(s), 1 unique"
    assert sum("Task.project" in ln for ln in bad) == 1
    assert "  report: file:///x/report.html" in bad
    assert doctor.cc_report("BUILD FAILED\nwhy\n")[0] == "configuration cache: no verdict in the output:"


def test_daemons():
    ps = ("  337 2726297 04:43:37 /x/java -Xmx2g org.gradle.launcher.daemon.bootstrap.GradleDaemon 9.9.1\n"
          "58534 1153433 05:06:51 /x/java org.gradle.launcher.daemon.bootstrap.GradleDaemon 9.9.1\n"
          "  999 5000 00:01 /bin/zsh\nheader line\n")
    lines = doctor.daemons_report(ps)
    assert lines[0] == "daemons: 2 alive holding 3.7 GB"
    assert lines[1] == "  pid 337  2.6 GB  up 04:43:37  Gradle 9.9.1"
    assert "more than one daemon" in lines[3]
    assert doctor.daemons_report("1 2 3 /bin/zsh\n") == ["daemons: none running"]
    one = doctor.daemons_report("5 1048576 01:00 java GradleDaemon 9.9.1\n")
    assert len(one) == 2


def test_usage():
    assert doctor.main(["x", "--only", "moon"]) == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
