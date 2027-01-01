#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for issue.py: python3 test_issue.py (run by ops/lint/lint.sh)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import issue


class Fake:
    """A Forgejo with two repos, four labels and one open issue; records what is sent."""

    def __init__(self):
        self.sent = []

    def repos(self):
        return ["Ai-router", "cluster-build"]

    def labels(self):
        return [{"name": n, "id": i, "description": n + "!"}
                for i, n in enumerate(["auto", "bug", "git-agent", "pr-open"], 1)]

    def open_titles(self, repo):
        return {"already here": {"number": 7, "html_url": "http://x/7"}}

    def find(self, words, state="all"):
        self.sent.append(("find", words, state))
        return [{"number": 7, "state": "open", "title": "Already here", "html_url": "http://x/7",
                 "repository": {"name": "cluster-build"}, "labels": [{"name": "bug"}]}]

    def call(self, method, path, body=None):
        self.sent.append((method, path, body))
        if method == "GET":
            return {"title": "Already here"}
        return {"number": 8, "html_url": "http://x/8"}


def refused(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except issue.Refused as e:
        return str(e)
    raise AssertionError("not refused")


def test_new_sends_label_ids_and_names_the_board():
    f, said = Fake(), []
    issue.new_issue(f, "ai-router", " A title ", ["bug"], "text", out=said.append)
    assert f.sent == [("POST", "/repos/ai/Ai-router/issues",
                       {"title": "A title", "body": "text", "labels": [2]})]
    assert said[0] == "filed ai/Ai-router#8: A title"
    assert said[1] == "http://x/8"
    assert "add ai/Ai-router#8 to the board" in said[2]


def test_dry_run_sends_nothing():
    f, said = Fake(), []
    assert issue.new_issue(f, "cluster-build", "T", ["bug"], "text\n", dry_run=True,
                           out=said.append) is None
    assert f.sent == []
    assert said == ["would file in ai/cluster-build: T", "labels: bug", "text"]


def test_new_refuses_what_is_wrong():
    f = Fake()
    assert "no repo ai/nope" in refused(issue.new_issue, f, "nope", "T", ["bug"], "b")
    assert "no label 'wish'" in refused(issue.new_issue, f, "cluster-build", "T", ["wish"], "b")
    assert "at least one label" in refused(issue.new_issue, f, "cluster-build", "T", [], "b")
    assert "set by a program" in refused(issue.new_issue, f, "cluster-build", "T", ["pr-open"], "b")
    assert "title is empty" in refused(issue.new_issue, f, "cluster-build", "  ", ["bug"], "b")
    assert "body is empty" in refused(issue.new_issue, f, "cluster-build", "T", ["bug"], " \n")
    assert "cluster-build#7 is open" in refused(
        issue.new_issue, f, "cluster-build", "ALREADY here ", ["bug"], "b")
    assert f.sent == []


def test_queue_labels_need_the_flag():
    for label in ("git-agent", "auto"):
        f = Fake()
        assert "--queue" in refused(issue.new_issue, f, "cluster-build", "T", [label], "b")
        assert f.sent == []
        issue.new_issue(f, "cluster-build", "T", [label], "b", queue=True, out=lambda s: None)
        assert f.sent[0][0] == "POST"


def test_comment():
    f, said = Fake(), []
    issue.comment(f, "cluster-build", 7, "note", out=said.append)
    assert f.sent[-1] == ("POST", "/repos/ai/cluster-build/issues/7/comments", {"body": "note"})
    assert said[0] == "commented on ai/cluster-build#7 (Already here)"
    f = Fake()
    issue.comment(f, "cluster-build", 7, "note", dry_run=True, out=said.append)
    assert [s[0] for s in f.sent] == ["GET"]
    assert "comment is empty" in refused(issue.comment, f, "cluster-build", 7, "")


def test_run_lists_and_finds():
    f, said = Fake(), []
    issue.run(issue.parser().parse_args(["labels"]), f, said.append)
    assert said == ["auto (--queue): auto!", "bug: bug!", "git-agent (--queue): git-agent!",
                    "pr-open (set by a program): pr-open!"]
    said.clear()
    issue.run(issue.parser().parse_args(["find", "two", "words", "--open"]), f, said.append)
    assert f.sent == [("find", "two words", "open")]
    assert said == ["ai/cluster-build#7 [open] Already here (bug)\n    http://x/7"]
    said.clear()
    issue.run(issue.parser().parse_args(["repos"]), f, said.append)
    assert said == ["Ai-router cluster-build"]


def test_pages_reads_until_a_short_page():
    asked = []

    class Paged(issue.Forgejo):
        def call(self, method, path, body=None):
            asked.append(path)
            return [0] * 50 if path.endswith("page=1") else [0] * 3

    assert len(Paged("t").pages("/x?a=1")) == 53
    assert asked == ["/x?a=1&limit=50&page=1", "/x?a=1&limit=50&page=2"]


def test_read_body_from_stdin():
    class In:
        def read(self):
            return "typed"

    assert issue.read_body("-", In()) == "typed"


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except Exception as e:  # noqa: BLE001
                failed += 1
                print(f"FAIL {name}: {e!r}")
    sys.exit(1 if failed else 0)
