# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests the mutation gates without PIT or Forgejo: python3 ops/mutation/test_gate.py"""

import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gate  # noqa: E402
import progress  # noqa: E402
from test_report import mutation  # noqa: E402


def m(status, cls="com.x.A", method="a", line=1):
    return {"status": status, "class": cls, "method": method, "line": line, "description": "d"}


def runs_dir(runs):
    """runs maps a run name to {repo: (outcome, killed, survived)}."""
    root = Path(tempfile.mkdtemp())
    for name, repos in runs.items():
        d = root / name
        d.mkdir()
        lines = []
        for repo, (outcome, killed, survived) in repos.items():
            lines.append(f"{repo}\t{outcome}\t1")
            (d / repo).mkdir()
            ms = [mutation("KILLED", "A", "a", 1, "x")] * killed
            ms += [mutation("SURVIVED", "A", "a", 2, "y")] * survived
            (d / repo / "mutations.xml").write_text("<mutations>" + "".join(ms) + "</mutations>")
        (d / "summary.tsv").write_text("\n".join(lines) + "\n")
    return root


def test_classes_of():
    files = ["src/main/java/com/x/A.java", "sub/src/main/java/com/x/y/B.java",
             "src/main/java/com/x/package-info.java", "src/test/java/com/x/ATest.java",
             "src/main/resources/a.properties", "src/main/java/com/x/A.java"]
    assert gate.classes_of(files) == ["com.x.A", "com.x.y.B"]


def test_pairs():
    out = "A\tsrc/main/java/a/New.java\nM\tsrc/main/java/a/Same.java\n" \
          "R087\tsrc/main/java/a/Old.java\tsrc/main/java/b/Old.java\n\n"
    assert gate.pairs(out) == [(None, "src/main/java/a/New.java"),
                               ("src/main/java/a/Same.java", "src/main/java/a/Same.java"),
                               ("src/main/java/a/Old.java", "src/main/java/b/Old.java")]


def test_same_code():
    old = "package com.x;\n\nimport com.x.y.B;\nimport java.util.List;\n\nclass A {\n  B b;\n}\n"
    moved = "package net.x;\n\nimport java.util.List;\nimport net.x.y.B;\n\n\nclass A {\n  B b;\n}\n"
    assert gate.same_code(old, moved)
    assert not gate.same_code(old, moved.replace("B b;", "B c;"))
    assert not gate.same_code(old, moved.replace("class A {", 'class A {\n  String p = "net.x";'))
    # a line that only mentions a package or an import is still code
    assert not gate.same_code(old, old.replace("B b;", "B b; // package"))
    assert not gate.same_code(old, old + "String importer;\n")


def test_same_code_ignores_comments_but_not_text_blocks():
    old = ("package a;\n/**\n * See {@link a.B}.\n */\nclass A {\n  // a.B\n  /* a */\n"
           '  String s = """\n    // a.B\n    * a\n    """;\n  int i; // a\n}\n')
    assert gate.same_code(old, old.replace(" * See {@link a.B}.", " * See {@link b.B}.\n * More."))
    assert gate.same_code(old, old.replace("  // a.B\n  /* a */", "  // b.B\n  /* b */"))
    assert not gate.same_code(old, old.replace("    // a.B", "    // b.B"))
    assert not gate.same_code(old, old.replace("    * a", "    * b"))
    assert not gate.same_code(old, old.replace("int i; // a", "int j; // a"))
    assert gate.code("/* x */\nint a;\n/* y\n z */ int lost;\nint b;") == ["int a;", "int b;"]


def test_of_classes():
    ms = [m("KILLED", "com.x.A"), m("KILLED", "com.x.A$Inner"), m("KILLED", "com.x.AB")]
    assert len(gate.of_classes(ms, ["com.x.A"])) == 2


def test_verdict():
    classes = ["com.x.A"]
    ok, lines = gate.verdict("r", classes, [], 0.95, None)
    assert ok and "no mutants" in lines[0]
    ms = [m("KILLED")] * 19 + [m("SURVIVED")]
    ok, lines = gate.verdict("r", classes, ms, 0.95, None)
    assert ok and lines[0].endswith("target 95.0%: pass")
    weak = [m("KILLED")] * 9 + [m("NO_COVERAGE", line=7)]
    ok, lines = gate.verdict("r", classes, weak, 0.95, None)
    assert not ok and "FAIL" in lines[0]
    assert lines[1] == "  A.a L7: d (no test runs it)"
    # Below the target but no worse than the baseline: passes.
    old = [m("KILLED")] * 8 + [m("SURVIVED")] * 2
    ok, lines = gate.verdict("r", classes, weak, 0.95, ("w1", old))
    assert ok and "no lower than in full run w1 (80.0%)" in lines[0]
    # Worse than the baseline: fails, and says so.
    ok, lines = gate.verdict("r", classes, old, 0.95, ("w1", weak))
    assert not ok and "lower than in full run w1 (90.0%)" in lines[0]
    # A baseline with none of these classes (all new) doesn't excuse anything.
    ok, _ = gate.verdict("r", classes, weak, 0.95, ("w1", []))
    assert not ok


def test_nothing_to_mutate():
    said = "PIT >> WARNING : No mutations found. This probably means there is an issue"
    assert gate.nothing_to_mutate(0, False, said)
    assert not gate.nothing_to_mutate(1, False, said)  # PIT itself failed
    assert not gate.nothing_to_mutate(0, True, said)  # there is a report to judge
    assert not gate.nothing_to_mutate(0, False, "BUILD SUCCESSFUL")  # no report, no reason


def test_survivor_list_is_capped():
    ms = [m("SURVIVED", line=i) for i in range(gate.SHOWN + 5)]
    lines = gate.survivor_lines(ms)
    assert len(lines) == gate.SHOWN + 1 and lines[-1] == "  ... and 5 more"


def test_latest():
    root = runs_dir({"20261201-a": {"r": ("ok", 9, 1)}, "20261208-b": {"r": ("FAILED", 0, 0)},
                     "20261202-c": {"s": ("ok", 1, 0)}})
    run, xml_path = gate.latest("r", root)
    assert run == "20261201-a" and xml_path.name == "mutations.xml"
    assert gate.latest("none", root) == (None, None)
    assert gate.latest("r", root / "missing") == (None, None)


def test_deploy():
    root = runs_dir({"20261201-a": {"good": ("ok", 96, 4), "bad": ("ok", 90, 10)}})
    gate.RUNS = root
    gate.targets = lambda: progress.Targets(0.95, {})
    out = io.StringIO()
    with redirect_stdout(out):
        assert gate.deploy("good") == 0
        assert gate.deploy("bad") == 1
        assert gate.deploy("new") == 0
        os.environ["SKIP_MUTATION"] = "1"
        try:
            assert gate.deploy("bad") == 0
        finally:
            del os.environ["SKIP_MUTATION"]
        assert gate.deploy("good", now=(root / "20261201-a/good/mutations.xml").stat().st_mtime
                           + 30 * 86400) == 0
    text = out.getvalue()
    assert "good: 96.0% in full run 20261201-a, target 95.0%: pass" in text
    assert "bad: 90.0% in full run 20261201-a, target 95.0%: FAIL" in text
    assert "new: WARNING, no full mutation run yet" in text
    assert "skipped (SKIP_MUTATION=1)" in text and "(WARNING: 30 days old)" in text


def test_targets_fallback():
    def broken(req):
        raise OSError("down")
    out = io.StringIO()
    with redirect_stdout(out):
        t = gate.__dict__["_targets"](broken)
    assert t.of("mcp-api") == 1.0 and t.of("x") == 0.95 and "using the defaults" in out.getvalue()


def test_targets_handed_in():
    saved = os.environ.get("MUTATION_TARGETS")
    try:
        os.environ["MUTATION_TARGETS"] = '{"default": 0.9, "higher": {"mcp-api": 0.99}}'
        t = gate.__dict__["_targets"](None)
        assert t.of("mcp-api") == 0.99 and t.of("x") == 0.9
        for bad in ("not json", '{"default": 0.9}', '{"default": "x", "higher": {}}', "[1]"):
            os.environ["MUTATION_TARGETS"] = bad
            out = io.StringIO()
            with redirect_stdout(out):
                t = gate.__dict__["_targets"](None)
            assert t.of("mcp-api") == 1.0 and t.of("x") == 0.95, bad
            assert "using the defaults" in out.getvalue(), bad
    finally:
        if saved is None:
            os.environ.pop("MUTATION_TARGETS", None)
        else:
            os.environ["MUTATION_TARGETS"] = saved


def test_targets_command():
    saved = gate.targets
    gate.targets = lambda: progress.Targets(0.9, {"mcp-api": 1.0})
    out = io.StringIO()
    try:
        with redirect_stdout(out):
            assert gate.main(["gate.py", "targets"]) == 0
    finally:
        gate.targets = saved
    assert json.loads(out.getvalue()) == {"default": 0.9, "higher": {"mcp-api": 1.0}}


def test_gradle_args():
    saved = os.environ.get("MUTATION_GRADLE_ARGS")
    try:
        os.environ.pop("MUTATION_GRADLE_ARGS", None)
        assert gate.gradle_args() == []
        os.environ["MUTATION_GRADLE_ARGS"] = "--include-build ../mcp-api --include-build '../a b'"
        assert gate.gradle_args() == ["--include-build", "../mcp-api", "--include-build", "../a b"]
    finally:
        if saved is None:
            os.environ.pop("MUTATION_GRADLE_ARGS", None)
        else:
            os.environ["MUTATION_GRADLE_ARGS"] = saved


def test_main_usage():
    with redirect_stdout(io.StringIO()):
        assert gate.main(["gate.py"]) == 2


gate._targets = gate.targets  # test_deploy replaces gate.targets

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
