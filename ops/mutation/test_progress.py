# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests the progress tracker against a fake Forgejo: python3 ops/mutation/test_progress.py"""

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import progress  # noqa: E402
from test_report import mutation  # noqa: E402


def run_dir(name, repos):
    """A run dir: repos maps a repo to (outcome, killed, survived)."""
    d = Path(tempfile.mkdtemp()) / name
    d.mkdir()
    lines = []
    for repo, (outcome, killed, survived) in repos.items():
        lines.append(f"{repo}\t{outcome}\t12")
        if outcome == "ok":
            (d / repo).mkdir()
            ms = [mutation("KILLED", "A", "a", 1, "x")] * killed
            ms += [mutation("SURVIVED", "A", "a", 2, "y")] * survived
            (d / repo / "mutations.xml").write_text("<mutations>" + "".join(ms) + "</mutations>")
    (d / "summary.tsv").write_text("\n".join(lines) + "\n")
    return d


class FakeForgejo:
    def __init__(self, issue=None):
        self.issue = issue
        self.calls = []

    def open_issue(self, repo, title):
        assert (repo, title) == (progress.REPO, progress.TITLE)
        return self.issue

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path.endswith("/labels?limit=50"):
            return [{"name": "auto", "id": 4}]
        if method == "POST" and path.endswith("/issues"):
            return {"number": 40}
        return {}


def test_results():
    d = run_dir("r1", {"a": ("ok", 9, 1), "b": ("timed", 0, 0)})
    now = progress.results(d)
    assert now["a"] == {"outcome": "ok", "score": 0.9, "mutants": 10, "survivors": 1}
    assert now["b"] == {"outcome": "timed"}
    assert progress.results(Path(tempfile.mkdtemp())) == {}


def test_open_then_update_then_stay_open():
    first = progress.results(run_dir("r1", {"a": ("ok", 8, 2), "b": ("ok", 80, 20)}))
    f = FakeForgejo()
    assert progress.track(f, "r1", first) == "opened cluster-build#40"
    made = f.calls[-1][2]
    assert made["labels"] == [4] and "**Target:** 95%" in made["body"]
    assert "0 of 2 repos at their targets" in made["body"]
    assert "**Below target:** a 80% (target 95%), b 80% (target 95%)" in made["body"]
    assert "| a | 80% | — | — | 10 | 2 | 95% |" in made["body"]
    assert progress.history_of(made["body"])["b"] == [["r1", 0.8, 100, 20]]

    # Next run: a improves, b times out and keeps its score; a target edited to 85% applies.
    edited = made["body"].replace("**Target:** 95%", "**Target:** 85%")
    second = progress.results(run_dir("r2", {"a": ("ok", 17, 3), "b": ("timed", 0, 0)}))
    f = FakeForgejo({"number": 40, "body": edited})
    assert progress.track(f, "r2", second) == "updated cluster-build#40"
    patch, note = f.calls
    assert "| a | 85% | 80% | +5 pts | 20 | 3 | 85% ✅ |" in patch[2]["body"]
    assert "b (timed this run; score from `r1`)" in patch[2]["body"]
    assert "**Target:** 85%" in patch[2]["body"]
    assert "- a: 80% → 85%" in note[2]["body"] and "- b: timed, kept 80%" in note[2]["body"]

    # Every repo at the target: the issue stays open and says none are below.
    f = FakeForgejo({"number": 40, "body": patch[2]["body"]})
    third = progress.results(run_dir("r3", {"a": ("ok", 18, 2), "b": ("ok", 96, 4)}))
    assert progress.track(f, "r3", third) == "updated cluster-build#40"
    assert "**Below target:** none" in f.calls[0][2]["body"]
    assert all(c[2] != {"state": "closed"} for c in f.calls)

    # a slips under its 85% target: the body lists it and the comment flags the drop.
    f = FakeForgejo({"number": 40, "body": f.calls[0][2]["body"]})
    fourth = progress.results(run_dir("r4", {"a": ("ok", 16, 4), "b": ("ok", 96, 4)}))
    assert progress.track(f, "r4", fourth) == "updated cluster-build#40"
    patch, note = f.calls
    assert "**Below target:** a 80% (target 85%)" in patch[2]["body"]
    assert "- ⚠️ a fell below its target: 80% (target 85%)" in note[2]["body"]
    assert "⚠️ b" not in note[2]["body"]


def test_seed_history_and_quiet_runs():
    seed = {"a": [["pass1", 0.5, 10, 5]]}
    f = FakeForgejo()
    progress.track(f, "pass1", {"a": {"outcome": "ok"}}, seed)
    text = f.calls[-1][2]["body"]
    assert "| a | 50% | — | — | 10 | 5 | 95% |" in text
    # A repo left out of a run says so; an unchanged run says nothing moved.
    f = FakeForgejo({"number": 40, "body": text})
    progress.track(f, "r2", {"z": {"outcome": "FAILED"}})
    assert "a (not in this run; score from `pass1`)" in f.calls[0][2]["body"]
    assert "No score changed." in f.calls[1][2]["body"]
    assert progress.history_of("no marker") == {}
    assert progress.history_of(progress.MARKER + "bad -->") == {}
    assert progress.change([["r", 0.5, 1, 1], ["s", 0.5, 1, 1]]) == "±0"


def test_higher_targets():
    # A new issue holds the core libraries to 100%; the issue's line is what counts after that.
    f = FakeForgejo()
    progress.track(f, "r1", progress.results(run_dir("r1", {"mcpclient": ("ok", 95, 5)})))
    text = f.calls[-1][2]["body"]
    assert "**Higher targets:** mcp-api 100%, mcpclient 100%, mcpserver 100%" in text
    assert "| mcpclient | 95% | — | — | 100 | 5 | 100% |" in text
    edited = text.replace("mcpclient 100%", "mcpclient 95%")
    targets = progress.target_of(edited)
    assert targets.of("mcpclient") == 0.95 and targets.of("mcpserver") == 1.0
    assert targets.of("other") == 0.95
    assert progress.target_of("**Target:** 80%").higher == {}
    assert progress.Targets(0.9, {}).lines() == [
        "**Target:** 90% for every repo (edit this line to change it)"]


def test_main():
    d = run_dir("r1", {"a": ("ok", 1, 0)})
    assert progress.main(["progress.py", str(d), "--no-issues"]) == 0
    assert progress.main(["progress.py", str(Path(tempfile.mkdtemp()))]) == 1
    assert progress.main(["progress.py"]) == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
