#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for hunt.py: python3 test_hunt.py (run by ops/lint/lint.sh)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import hunt


def test_plan_interleaves_and_rotates():
    entries = hunt.plan(["plain", "zone", "locale"], 3, 7)
    conds = [e.split(":")[0] for e in entries]
    assert conds == ["plain", "zone-Pacific_Kiritimati", "locale-tr_TR",
                     "plain", "zone-Pacific_Pago_Pago", "locale-de_DE",
                     "plain", "zone-Pacific_Kiritimati", "locale-ar_SA"]
    assert entries == hunt.plan(["plain", "zone", "locale"], 3, 7)  # same seed, same plan
    assert entries != hunt.plan(["plain", "zone", "locale"], 3, 8)
    assert hunt.family("zone-Pacific_Kiritimati") == "zone" and hunt.family("plain") == "plain"


TSV = "\n".join([
    "0\tplain\t1\t3\t1\ta.T.b() :: AssertionFailedError: expected: 0 but was: 5",
    "1\torder\t11\t3\t0\t",
    "2\tzone-Pacific_Kiritimati\t2\t3\t2\ta.T.b() :: x || a.T.day() :: expected: 2026-12-17",
    "3\tplain\t3\t3\t1\ta.T.b() :: AssertionFailedError: expected: 0 but was: 5",
    "4\torder\t12\t3\t1\ta.T.b() :: AssertionFailedError: expected: 0 but was: 5",
    "5\tzone-Pacific_Pago_Pago\t4\t0\t0",
    "short line",
]) + "\n"


def test_runs_are_read_and_tallied_per_test():
    runs = hunt.read_runs(TSV)
    assert len(runs) == 6 and runs[2]["failures"] == ["a.T.b() :: x", "a.T.day() :: expected: 2026-12-17"]
    assert runs[1]["failures"] == [] and runs[5]["tests"] == 0
    assert hunt.failing_tests(runs) == ["a.T.b()", "a.T.day()"]
    everything = hunt.tally(runs)
    assert everything["plain"]["rate"] == 100.0 and everything["order"]["rate"] == 50.0
    assert everything["order"]["where"] == ["order seed 12"]
    assert everything["zone"]["empty"] == 1
    day = hunt.tally(runs, "a.T.day()")
    assert day["plain"]["bad"] == 0 and day["zone"]["bad"] == 1
    assert day["zone"]["where"] == ["zone-Pacific_Kiritimati"]


def rates(**kw):
    return {k: {"runs": 10, "bad": int(v / 10), "rate": float(v), "where": [], "empty": 0}
            for k, v in kw.items()}


def test_each_pattern_has_its_reading():
    read = hunt.classify
    assert "no failure in any run" in read(rates(plain=0, order=0), "")[0]
    assert "not flaky" in read(rates(plain=100, order=100), "")[0]
    assert read(rates(plain=100, order=50, zone=100), "")[0].startswith("order dependence: it fails in the usual")
    assert read(rates(plain=0, order=30), "")[0].startswith("order dependence or shared static")
    assert read(rates(plain=0, zone=50), "")[0].startswith("time zone")
    assert read(rates(plain=0, locale=30), "")[0].startswith("locale")
    assert read(rates(plain=0, parallel=40), "")[0].startswith("shared state under concurrency")
    assert read(rates(plain=0, starved=20), "")[0].startswith("timing")
    assert read(rates(plain=10, order=10, starved=20), "")[0].startswith("it fails as it is")
    # A condition counts only when it fails clearly more often than plain does.
    assert not any(n.startswith("timing") for n in read(rates(plain=10, starved=20), ""))
    both = read(rates(plain=0, order=30, parallel=30), "")
    assert len(both) == 2
    port = read(rates(plain=10), "java.net.BindException: Address already in use")
    assert any("port clash" in n for n in port)
    assert any("too short" in n for n in read(rates(plain=10), "ConditionTimeoutException"))
    assert "no one condition" in read(rates(plain=100, order=100, zone=0), "")[0]


def test_report_and_comparison():
    runs = hunt.read_runs(TSV)
    text = "\n".join(hunt.render(runs))
    assert text.startswith("any test:")
    assert "a.T.b():" in text and "a.T.day():" in text
    assert "warning: 1 run(s) ran no test at all" in text
    assert "order seed 12" in text
    assert "3x AssertionFailedError: expected: 0 but was: 5" in text
    quiet = "\n".join(hunt.render(hunt.read_runs("0\tplain\t1\t3\t0\t\n")))
    assert "no failure in any run" in quiet
    lines = hunt.compare(rates(plain=30, order=50), rates(plain=0, order=0, zone=0))
    assert lines == ["before → after:", "  plain       30.0% of 10 → 0.0% of 10",
                     "  order       50.0% of 10 → 0.0% of 10"]
    assert hunt.slug("a.b.FooTest.m*") == "a.b.FooTest.m"


def test_usage():
    assert hunt.main(["no-such-repo-anywhere", "X"]) == 2
    assert hunt.main(["cluster-build", "X", "--conditions", "moon"]) == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))

def test_zone_conditions_name_real_zones():
    """flaky.gradle turns the first '_' of a zone condition into '/': each must be a zone the JVM
    knows, or the run silently uses the machine's own zone (Pacific/Pago/Pago did)."""
    from zoneinfo import ZoneInfo
    for cond in hunt.ZONES:
        ZoneInfo(cond[len("zone-"):].replace("_", "/", 1))
    gradle = (Path(__file__).parent / "flaky.gradle").read_text(encoding="utf-8")
    assert "replaceFirst('_', '/')" in gradle and ".replace('_', '/')" not in gradle
