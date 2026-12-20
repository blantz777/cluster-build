# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests the ledger of accepted equivalent mutants: python3 ops/mutation/test_equivalent.py"""

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import equivalent  # noqa: E402
import report  # noqa: E402
from test_report import FakeForgejo, mutation, xml  # noqa: E402


def ledger(text, repo="r"):
    d = Path(tempfile.mkdtemp())
    (d / f"{repo}.tsv").write_text(text)
    return d


RUN = xml(
    mutation("KILLED", "com.x.A", "a", 1, "negated conditional"),
    mutation("SURVIVED", "com.x.A", "a", 20, "changed conditional boundary"),
    mutation("SURVIVED", "com.x.A", "a", 10, "changed conditional boundary"),
    mutation("SURVIVED", "com.x.A", "a", 30, "changed conditional boundary"),
    mutation("NO_COVERAGE", "com.x.A", "b", 40, "removed call"),
    mutation("SURVIVED", "com.x.B$Inner", "c", 7, "negated conditional"),
)


def read(text, repo="r"):
    rows = equivalent.load(repo, ledger(text, repo))
    return equivalent.apply(rows, report.read(RUN / "mutations.xml")[0], report.short)


def test_no_ledger_changes_nothing():
    assert equivalent.load("none", ledger("")) == []
    assert report.read(RUN / "mutations.xml", "no-such-repo-ledger")[0] == \
        report.read(RUN / "mutations.xml")[0]


def test_a_row_accepts_that_many_survivors_from_the_top_of_the_file():
    mutants, accepted, stale = read("# why\nA.a\tchanged conditional boundary\t2\tfloat edge\n\n")
    assert [m["line"] for m in accepted] == [10, 20] and stale == []
    assert {m["reason"] for m in accepted} == {"float edge"}
    assert len(mutants) == 4  # two accepted survivors are gone from the count
    left = [m["line"] for m in mutants if m["status"] == "SURVIVED"]
    assert left == [30, 7]  # the third boundary survivor still shows


def test_nested_classes_and_no_coverage_match_and_killed_mutants_do_not():
    _, accepted, stale = read("A.b\tremoved call\t1\tdiagnostics only\n"
                              "B.Inner.c\tnegated conditional\t1\tdefensive\n"
                              "A.a\tnegated conditional\t1\tthis one was killed\n")
    assert sorted(m["method"] for m in accepted) == ["b", "c"]
    assert stale == [("A.a", "negated conditional", 1, 0, "this one was killed")]


def test_a_row_that_matches_less_than_it_says_is_stale():
    _, accepted, stale = read("A.a\tchanged conditional boundary\t5\tfloat edge\n")
    assert len(accepted) == 3
    assert stale == [("A.a", "changed conditional boundary", 5, 3, "float edge")]


def test_two_rows_never_take_the_same_survivor():
    _, accepted, stale = read("A.a\tchanged conditional boundary\t3\tone\n"
                              "A.a\tchanged conditional boundary\t1\ttwo\n")
    assert len(accepted) == 3 and len(stale) == 1 and stale[0][3] == 0


def test_a_bad_row_is_named():
    for text, word in [("A.a\tx\t1\n", "want 4"), ("A.a\tx\tmany\tr\n", "not a number"),
                       ("A.a\tx\t0\tr\n", "at least 1"), ("A.a\t\t1\tr\n", "want 4")]:
        try:
            equivalent.load("r", ledger(text))
        except ValueError as e:
            assert word in str(e) and "r.tsv:1" in str(e)
        else:
            raise AssertionError(text)


def test_report_reads_the_ledger_and_the_issue_says_what_was_accepted():
    # Point the report at a scratch ledger directory instead of the real one.
    equivalent.LEDGERS = ledger("A.a\tchanged conditional boundary\t3\tfloat edge\n"
                                "A.z\tgone\t1\tremoved long ago\n")
    mutants, survivors, accepted, stale = report.read_ledger(RUN / "mutations.xml", "r")
    assert len(mutants) == 3 and len(survivors) == 2 and len(accepted) == 3 and len(stale) == 1
    assert report.read(RUN / "mutations.xml", "r") == (mutants, survivors)
    f = FakeForgejo()
    report.file_issue(f, "r", "run1", mutants, survivors, "/d", 0, accepted, stale)
    text = [c for c in f.calls if c[1] == "/repos/ai/r/issues"][0][2]["body"]
    assert "**Accepted as equivalent:** 3" in text and "equivalent/r.tsv" in text
    assert "- `A.a` ×3: changed conditional boundary. float edge" in text
    assert "**stale:** `A.z`" in text and "matched 0" in text
    assert report.accepted_lines("r", [], []) == []
    assert report.previous(text) == {"A.b", "B.Inner.c"}
    # All accepted: nothing survives, so an existing issue closes.
    only = xml(mutation("SURVIVED", "com.x.A", "a", 20, "changed conditional boundary"))
    m, s, a, st = report.read_ledger(only / "mutations.xml", "r")
    assert s == [] and len(a) == 1
    f = FakeForgejo(issue={"number": 3, "body": text})
    assert report.file_issue(f, "r", "run2", m, s, "/d", 0, a, st) == "closed #3"


def test_main_prints_the_accepted_and_stale_and_a_wrong_ledger_stops_the_report():
    equivalent.LEDGERS = ledger("A.a\tchanged conditional boundary\t1\tfloat edge\n"
                                "A.z\tgone\t1\tlong ago\n")
    report.record_event = lambda *a: None
    report.write_metrics = lambda *a: None
    assert report.main(["report.py", "r", str(RUN), "run", "1", "ok", "--no-issues"]) == 0
    assert equivalent.main(["equivalent.py", "r", str(RUN / "mutations.xml")]) == 1  # stale
    equivalent.LEDGERS = ledger("A.a\tchanged conditional boundary\t1\tfloat edge\n")
    assert equivalent.main(["equivalent.py", "r", str(RUN / "mutations.xml")]) == 0
    assert equivalent.main(["equivalent.py"]) == 2
    equivalent.LEDGERS = ledger("broken\n")
    assert report.main(["report.py", "r", str(RUN), "run", "1", "ok", "--no-issues"]) == 1


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
