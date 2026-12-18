#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for apicheck.py: python3 test_apicheck.py (run by ops/lint/lint.sh)."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import apicheck

OLD = {
    "a/Lib.java": """package a;
public class Lib implements Runnable {
  public static final String NAME = "one";
  public int count;
  public Lib(int n) {}
  public void run() {}
  public String greet(String who) { return "hi " + who; }
  public static int twice(int n) { return n + n; }
  public void gone() {}
  public void loud() {}
  protected void hook() {}
  void hidden() {}
}
""",
    "a/Shape.java": "package a;\npublic interface Shape { int sides(); }\n",
    "a/Old.java": "package a;\npublic class Old {}\n",
    "a/Inner.java": "package a;\nclass Inner { public void x() {} }\n",
}
NEW = {
    "a/Lib.java": """package a;
public final class Lib {
  public static final String NAME = "two";
  public long count;
  public Lib(int n, int m) {}
  public void run() {}
  public String greet(CharSequence who) { return "hi " + who; }
  public int twice(int n) { return 2 * n; }
  public void loud() throws java.io.IOException {}
  void hook() {}
  void hidden() {}
  public void fresh() {}
}
""",
    "a/Shape.java": "package a;\npublic interface Shape { int sides(); double area(); "
                    "default String name() { return null; } }\n",
    "a/New.java": "package a;\npublic class New {}\n",
    "a/Inner.java": "package a;\nclass Inner { public void y() {} }\n",
}


def compile_tree(tmp, name, sources):
    src, out = Path(tmp) / name / "src", Path(tmp) / name / "classes"
    for rel, text in sources.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text)
    out.mkdir(parents=True)
    subprocess.run(["javac", "-d", str(out), *map(str, src.rglob("*.java"))], check=True)
    return out


def findings():
    with tempfile.TemporaryDirectory() as tmp:
        old = apicheck.parse(apicheck.javap(compile_tree(tmp, "old", OLD)))
        new = apicheck.parse(apicheck.javap(compile_tree(tmp, "new", NEW)))
    return old, new, apicheck.diff(old, new)


def has(found, level, where, part):
    return any(f["level"] == level and part in f["text"]
               and (f["type"].split(".")[-1], f["member"]) == where for f in found)


def test_real_classes_are_read_and_compared():
    if not shutil.which("javac"):
        return
    old, new, found = findings()
    assert set(old) == {"a.Lib", "a.Shape", "a.Old"}  # package-private Inner is not API
    assert "hidden ()V" not in old["a.Lib"]["members"]
    assert old["a.Lib"]["members"]["NAME Ljava/lang/String;"]["value"] == '"one"'
    assert "<init> (I)V" in old["a.Lib"]["members"]
    assert old["a.Lib"]["implements"] == ["java.lang.Runnable"]
    b, s, r = "binary break", "source break", "behaviour risk"
    assert has(found, b, ("Old", None), "type removed")
    assert has(found, b, ("Lib", None), "now final")
    assert has(found, b, ("Lib", None), "no longer extends or implements java.lang.Runnable")
    assert has(found, b, ("Lib", "count"), "signature changed")
    assert has(found, b, ("Lib", "<init>"), "signature changed")
    assert has(found, b, ("Lib", "greet"), "signature changed")
    assert has(found, b, ("Lib", "twice"), "static changed")
    assert has(found, b, ("Lib", "gone"), "removed")
    assert has(found, b, ("Lib", "hook"), "removed")
    assert has(found, s, ("Lib", "loud"), "now throws java.io.IOException")
    assert has(found, s, ("Shape", "area"), "new abstract method")
    assert has(found, r, ("Lib", "NAME"), 'from "one" to "two"')
    assert has(found, r, ("Lib", "twice"), "code changed")
    assert has(found, "safe", ("Lib", "fresh"), "added")
    assert has(found, "safe", ("Shape", "name"), "added")
    assert has(found, "safe", ("New", None), "type added")
    assert not has(found, r, ("Lib", "run"), "code changed")
    assert apicheck.diff(old, old) == []


def test_small_readers():
    assert apicheck.split_types("a.B<x.C, d.E>, f.G") == ["a.B", "f.G"]
    assert apicheck.member_name("public a.b.Lib(int);") == "<init>"
    assert apicheck.member_name("public static final java.lang.String NAME = \"x\";") == "NAME"
    assert apicheck.member_name("public java.util.List<java.lang.String> past(int);") == "past"
    assert apicheck.simple("a.b.Makers$Visitor") == "Makers.Visitor"
    assert apicheck.constant("public int x;") is None
    text = ("  mcpserver)   echo mcpserver ai-router git-agent ;;\n"
            "    app-commons) echo app-commons music-maker spock ;;\n")
    assert apicheck.dependents(text, "app-commons") == ["music-maker", "spock"]
    assert apicheck.dependents(text, "nothing") == []


def test_callers_and_report():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        src = ws / "App" / "src" / "main" / "java"
        src.mkdir(parents=True)
        (src / "Use.java").write_text(
            "import a.Lib;\nclass Use {\n  String greet;\n  void f(Lib l) {\n"
            "    l.greet(\"x\");\n    this.greet = Lib.NAME;\n    new Lib(1);\n"
            "    java.util.function.Function<String, String> g = l::greet;\n  }\n}\n")
        (src / "Other.java").write_text("class Other { void greet() { greet(); } }\n")
        assert apicheck.find_dir(ws, "app").name == "App"
        assert apicheck.find_dir(ws, "none") is None
        calls = apicheck.callers(ws, ["app", "missing"], "a.Lib", "greet")
        assert [c.split(": ")[0] for c in calls] == ["App/src/main/java/Use.java:5",
                                                    "App/src/main/java/Use.java:8"]
        assert len(apicheck.callers(ws, ["app"], "a.Lib", "<init>")) == 1
        assert len(apicheck.callers(ws, ["app"], "a.Lib", "NAME")) == 1
        assert len(apicheck.callers(ws, ["app"], "a.Lib", None)) == 4
        found = [
            {"level": "binary break", "type": "a.Lib", "member": "greet", "text": "removed"},
            {"level": "binary break", "type": "a.Lib", "member": "nobody", "text": "removed"},
            {"level": "behaviour risk", "type": "a.Lib", "member": "twice", "text": "code changed"},
            {"level": "safe", "type": "a.New", "member": None, "text": "type added"},
        ]
        lines, gate = apicheck.render(found, ws, ["app"])
        assert gate == 1 and lines[0] == "binary break (2)"
        assert any("no use found in app" in ln for ln in lines)
        assert lines[-2:] == ["safe (1)", "  New"]
        assert apicheck.render(found, ws, ["app"], all_callers=True)[1] == 2
        assert apicheck.render([], ws, [])[0] == []


def test_usage():
    assert apicheck.main(["no-such-library-anywhere"]) == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
