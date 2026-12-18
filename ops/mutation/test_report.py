# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests the mutation report: reading PIT's XML, grouping, metrics, and the issue filer against a
fake Forgejo: python3 ops/mutation/test_report.py"""

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report  # noqa: E402


def mutation(status, cls, method, line, desc):
    return (f"<mutation detected='{str(status not in report.SURVIVED).lower()}' status='{status}'>"
            f"<mutatedClass>{cls}</mutatedClass><mutatedMethod>{method}</mutatedMethod>"
            f"<lineNumber>{line}</lineNumber><description>{desc}</description></mutation>")


def xml(*mutations):
    d = Path(tempfile.mkdtemp())
    (d / "mutations.xml").write_text("<?xml version='1.0'?><mutations>" + "".join(mutations)
                                     + "</mutations>")
    return d


RUN1 = xml(
    mutation("KILLED", "com.x.A", "a", 1, "negated conditional"),
    mutation("SURVIVED", "com.x.A", "a", 2, "negated conditional"),
    mutation("SURVIVED", "com.x.A", "a", 3, "replaced return value with null"),
    mutation("NO_COVERAGE", "com.x.B$Inner", "b", 7, "removed call"),
    mutation("TIMED_OUT", "com.x.B", "c", 9, "changed conditional boundary"),
)


class FakeForgejo:
    def __init__(self, issue=None, labels=()):
        self.issue = issue
        self.labels = list(labels)
        self.calls = []

    def open_issue(self, repo, title):
        assert title == report.TITLE
        return self.issue

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path.endswith("/labels?limit=50"):
            return self.labels
        if method == "POST" and path.endswith("/labels"):
            return {"id": 99}
        if method == "POST" and path.endswith("/issues"):
            return {"number": 5}
        return {}


def test_read_and_group():
    mutants, survivors = report.read(RUN1 / "mutations.xml")
    assert len(mutants) == 5 and len(survivors) == 3
    assert report.score(mutants, survivors) == 0.4
    groups = report.by_method(survivors)
    assert [k for k, _ in groups] == ["A.a", "B.Inner.b"]
    line = report.method_line(*groups[0])
    assert line.startswith("- [ ] `A.a` — 2 (`com.x.A`, lines 2, 3): ")
    assert "negated conditional; replaced return value with null" in line
    assert "(no test runs it)" in report.method_line(*groups[1])
    assert "line 7" in report.method_line(*groups[1])
    assert report.score([], []) == 1.0


def test_new_issue_makes_the_label():
    mutants, survivors = report.read(RUN1 / "mutations.xml")
    f = FakeForgejo()
    assert report.file_issue(f, "r", "run1", mutants, survivors, "/d", 0) == "opened #5"
    made = [c for c in f.calls if c[1] == "/repos/ai/r/issues"][0][2]
    assert made["labels"] == [99] and "**3**" in made["body"]
    assert report.previous(made["body"]) == {"A.a", "B.Inner.b"}
    # An existing label is reused.
    f = FakeForgejo(labels=[{"name": report.LABEL, "id": 7}])
    report.file_issue(f, "r", "run1", mutants, survivors, "/d", 0)
    assert [c for c in f.calls if c[1] == "/repos/ai/r/issues"][0][2]["labels"] == [7]


def test_update_unchanged_and_close():
    mutants, survivors = report.read(RUN1 / "mutations.xml")
    groups = report.by_method(survivors)
    old = report.body("r", "run0", mutants, survivors, groups, [], "/d")
    f = FakeForgejo(issue={"number": 3, "body": old})
    assert report.file_issue(f, "r", "run1", mutants, survivors, "/d", 0) == "#3 unchanged"
    assert f.calls == []
    # B.Inner.b killed, C.c new: body replaced, comment names both.
    run2 = xml(mutation("SURVIVED", "com.x.A", "a", 2, "x"), mutation("SURVIVED", "C", "c", 1, "y"))
    m2, s2 = report.read(run2 / "mutations.xml")
    f = FakeForgejo(issue={"number": 3, "body": old})
    assert report.file_issue(f, "r", "run2", m2, s2, "/d", 0) == "updated #3 (+1 -1)"
    patch, comment = f.calls
    assert "- [x] `B.Inner.b`" in patch[2]["body"]
    assert "- new: `C.c`" in comment[2]["body"] and "- killed: `B.Inner.b`" in comment[2]["body"]
    # Nothing left: closed; nothing left and no issue: nothing to do.
    clean = xml(mutation("KILLED", "com.x.A", "a", 1, "x"))
    m3, s3 = report.read(clean / "mutations.xml")
    f = FakeForgejo(issue={"number": 3, "body": old})
    assert report.file_issue(f, "r", "run3", m3, s3, "/d", 0) == "closed #3"
    assert f.calls[-1] == ("PATCH", "/repos/ai/r/issues/3", {"state": "closed"})
    assert report.file_issue(FakeForgejo(), "r", "run3", m3, s3, "/d", 0) == "no issue"
    assert report.previous("no marker") is None
    assert report.previous(report.MARKER + "not json -->") is None


def test_top_methods_and_the_rest():
    many = xml(*[mutation("SURVIVED", f"K{i}", "m", 1, "x") for i in range(report.TOP + 2)])
    m, s = report.read(many / "mutations.xml")
    text = report.body("r", "run", m, s, report.by_method(s), [], "/d")
    assert text.count("- [ ]") == report.TOP
    assert "…and 2 more methods (2 survivors)." in text


def test_metrics_and_main():
    tf = Path(tempfile.mkdtemp())
    mutants, survivors = report.read(RUN1 / "mutations.xml")
    report.write_metrics("r", mutants, survivors, tf)
    prom = (tf / "mutation_score-r.prom").read_text()
    assert 'mutation_score{repo="r"} 0.4000' in prom and 'mutation_survivors{repo="r"} 3' in prom
    report.write_metrics("r", mutants, survivors, tf / "missing")  # no directory: nothing
    events = []
    report.record_event = lambda *a: events.append(a)
    report.write_metrics = lambda *a: events.append(("metrics",) + a[:1])  # not the live textfiles
    assert report.main(["report.py", "r", str(RUN1), "run", "12", "timed"]) == 1
    assert report.main(["report.py", "r", str(RUN1), "run", "12", "ok", "--no-issues"]) == 0
    assert report.main(["report.py", "r", "/nonexistent", "run", "12", "ok"]) == 1
    assert report.main(["report.py"]) == 2
    assert events[0] == ("r", "timed", "12")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
