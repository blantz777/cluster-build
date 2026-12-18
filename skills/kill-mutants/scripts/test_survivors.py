#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for survivors.py and run_pit.py's pure parts. Run: python3 test_survivors.py"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_pit  # noqa: E402
import survivors  # noqa: E402

M = "org.pitest.mutationtest.engine.gregor.mutators."


def mutation(status, cls, method, line, mutator, description):
    return (f"<mutation detected='{str(status == 'KILLED').lower()}' status='{status}'>"
            f"<sourceFile>{cls.rsplit('.', 1)[-1].split('$')[0]}.java</sourceFile>"
            f"<mutatedClass>{cls}</mutatedClass><mutatedMethod>{method}</mutatedMethod>"
            f"<lineNumber>{line}</lineNumber><mutator>{M}{mutator}</mutator>"
            f"<description>{description}</description></mutation>")


def report(tmp):
    rows = [
        mutation("KILLED", "a.b.Limit", "over", 3, "NegateConditionalsMutator", "negated conditional"),
        mutation("SURVIVED", "a.b.Limit", "over", 3, "ConditionalsBoundaryMutator",
                 "changed conditional boundary"),
        mutation("SURVIVED", "a.b.Limit", "over", 3, "RemoveConditionalMutator_ORDER_IF",
                 "removed conditional - replaced comparison check with true"),
        mutation("SURVIVED", "a.b.Limit", "over", 3, "RemoveConditionalMutator_ORDER_IF",
                 "removed conditional - replaced comparison check with true"),
        mutation("NO_COVERAGE", "a.b.Limit$Inner", "name", 9, "EmptyObjectReturnValsMutator",
                 'replaced return value with ""'),
        mutation("TIMED_OUT", "a.b.Limit", "loop", 5, "IncrementsMutator", "changed increment"),
    ]
    path = Path(tmp) / "mutations.xml"
    path.write_text("<mutations>" + "".join(rows) + "</mutations>")
    return path


def test_read_and_survivors():
    with tempfile.TemporaryDirectory() as tmp:
        mutants = survivors.read(report(tmp))
    assert len(mutants) == 6
    left = survivors.survivors_of(mutants)
    assert [s["status"] for s in left] == ["SURVIVED", "SURVIVED", "SURVIVED", "NO_COVERAGE"]
    assert left[0]["line"] == 3 and left[-1]["class"] == "a.b.Limit$Inner"


def test_rules():
    assert survivors.mutator_name(M + "RemoveConditionalMutator_EQUAL_IF") == "RemoveConditionalMutator"
    assert survivors.rule_of(M + "ConditionalsBoundaryMutator") == "boundary"
    assert survivors.rule_of(M + "RemoveConditionalMutator_ORDER_ELSE") == "condition"
    assert survivors.rule_of(M + "VoidMethodCallMutator") == "void-call"
    assert survivors.rule_of(M + "NullReturnValsMutator") == "return"
    assert survivors.rule_of(M + "MathMutator") == "math"
    assert survivors.rule_of(M + "experimental.RemoveSwitchMutator_3") == "switch"
    assert survivors.rule_of(M + "SomethingNew") == "other"


def test_keys_are_unique():
    with tempfile.TemporaryDirectory() as tmp:
        left = survivors.survivors_of(survivors.read(report(tmp)))
    keys = survivors.keys(left)
    assert len(set(keys)) == len(keys) == 4
    assert keys[0] == "Limit.over L3 ConditionalsBoundaryMutator"
    assert keys[2] == "Limit.over L3 RemoveConditionalMutator_ORDER_IF #2"
    assert keys[3] == "Limit.Inner.name L9 EmptyObjectReturnValsMutator"


def test_listing_shows_source_and_rules():
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src" / "a" / "b"
        src.mkdir(parents=True)
        (src / "Limit.java").write_text("package a.b;\nclass Limit {\n  return n > max;\n}\n")
        lines = survivors.listing(survivors.read(report(tmp)), Path(tmp) / "src")
    assert lines[0] == ("score 33.3%: 6 mutants, 4 survive "
                        "(3 with tests running the line, 1 with none)")
    assert lines[1] == "by rule: condition 2, boundary 1, return 1"
    text = "\n".join(lines)
    assert "a.b.Limit (3)" in text and "a.b.Limit$Inner (1)" in text
    assert "  L3 over():  return n > max;" in text
    assert "    [boundary] changed conditional boundary" in text
    assert "  L9 name()" in text and "L9 name():" not in text  # past the file's end: no text
    assert "[no test runs this line]" in text
    assert "        key: Limit.over L3 ConditionalsBoundaryMutator" in text


def test_listing_without_survivors_or_mutants():
    assert survivors.listing([]) == ["score 100.0%: 0 mutants, 0 survive "
                                     "(0 with tests running the line, 0 with none)"]
    killed = [{"status": "KILLED", "class": "a.B", "file": "B.java", "method": "m", "line": 1,
               "mutator": M + "MathMutator", "description": "x"}]
    assert survivors.listing(killed)[0].startswith("score 100.0%: 1 mutants, 0 survive")
    assert survivors.source_line(None, killed[0], {}) == ""
    assert survivors.source_line("/no/such/dir", killed[0], {}) == ""


def test_ledger_keeps_reasons_and_drops_the_killed():
    with tempfile.TemporaryDirectory() as tmp:
        left = survivors.survivors_of(survivors.read(report(tmp)))
        ledger = Path(tmp) / "ledger.tsv"
        assert survivors.read_ledger(ledger) == {}
        assert len(survivors.update_ledger(ledger, left)) == 4
        text = ledger.read_text().replace(
            "Limit.over L3 ConditionalsBoundaryMutator\t",
            "Limit.over L3 ConditionalsBoundaryMutator\tequivalent: max is never reached")
        ledger.write_text(text + "Gone.method L1 MathMutator\tkilled since\n")
        missing = survivors.update_ledger(ledger, left)
        assert len(missing) == 3 and "Limit.over L3 ConditionalsBoundaryMutator" not in missing
        kept = survivors.read_ledger(ledger)
        assert kept["Limit.over L3 ConditionalsBoundaryMutator"] == "equivalent: max is never reached"
        assert "Gone.method L1 MathMutator" not in kept and len(kept) == 4
        assert survivors.update_ledger(ledger, []) == []


def test_main_checks_the_ledger():
    with tempfile.TemporaryDirectory() as tmp:
        xml = report(tmp)
        ledger = Path(tmp) / "ledger.tsv"
        assert survivors.main([str(xml)]) == 0
        assert survivors.main([str(xml), "--ledger", str(ledger)]) == 0
        assert survivors.main([str(xml), "--ledger", str(ledger), "--check"]) == 1
        ledger.write_text("\n".join(
            f"{key}\tequivalent: test" for key in survivors.keys(
                survivors.survivors_of(survivors.read(xml)))) + "\n")
        assert survivors.main([str(xml), "--ledger", str(ledger), "--check"]) == 0


def test_run_pit_classes_and_globs():
    files = ["src/main/java/a/b/Limit.java", "src/main/java/a/b/package-info.java",
             "src/test/java/a/b/LimitTest.java", "README.md", "sub/src/main/java/c/D.java"]
    assert run_pit.classes_of(files) == ["a.b.Limit", "c.D"]
    assert run_pit.globs(["a.b.Limit", "c.D"]) == "a.b.Limit,a.b.Limit$*,c.D,c.D$*"
    assert run_pit.near_tests(["a.b.Limit", "c.D"]) == "a.b.Limit*,c.D*"


def test_run_pit_command():
    scratch = Path("/scratch")
    cmd = run_pit.command("ai-router", ["a.B"], False, scratch)
    assert cmd[-2:] == [":ai-router:pitest", "-PmutClasses=a.B,a.B$*"]
    assert "-I" in cmd and cmd[cmd.index("-I") + 1].endswith("pit.gradle")
    assert run_pit.command("x", ["a.B"], True, scratch)[-1] == "-PmutTests=a.B*"
    assert run_pit.command("x", [], True, scratch)[-1] == ":x:pitest"  # --all: nothing narrowed


def test_run_pit_workspace_layout():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        for name in ("cluster-build", "build-logic", "mcp-api", "spock"):
            (ws / name / ".git").mkdir(parents=True)
        (ws / "cluster-build" / "settings.gradle").write_text(
            "rootProject.name = 'cluster-build'\n['mcp-api', 'gone',\n 'spock'].each { dir -> }\n")
        assert run_pit.included(ws) == ["cluster-build", "build-logic", "mcp-api", "spock"]
        (ws / "spock" / "settings.gradle").write_text('rootProject.name = "spock-app"\n')
        assert run_pit.project_of(ws / "spock") == "spock-app"
        (ws / "mcp-api" / "settings.gradle").write_text("// nothing\n")
        assert run_pit.project_of(ws / "mcp-api") == "mcp-api"


def test_run_pit_usage():
    assert run_pit.main(["no-such-repo-anywhere"]) == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
