#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz
"""Tests for canary.py: python3 ops/canary/test_canary.py"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import canary  # noqa: E402

FAST = {"pr": 3, "check": 3, "revision": 3}


class Clock:
    def __init__(self):
        self.t = 0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeForgejo:
    """A Forgejo with one repo: a pull request appears when `pr_after` polls have passed."""

    def __init__(self, pr_after=1, ci="success", revise=True, fails=False):
        self.fails = fails
        self.calls, self.polls, self.pr_after, self.ci, self.revise = [], 0, pr_after, ci, revise
        self.head = "aaa"

    def call(self, method, path, data=None):
        self.calls.append((method, path, data))
        if method == "POST" and path.endswith("/issues"):
            return {"number": 7}
        if path.startswith("/orgs/") and path.endswith("/labels?limit=50"):
            return [{"name": "git-agent", "id": 4}, {"name": "other", "id": 5}]
        if method == "GET" and path.endswith("/issues/7"):
            return {"labels": [{"name": "needs-you"}] if self.fails else []}
        if method == "GET" and "/pulls?state=open" in path:
            self.polls += 1
            if self.polls < self.pr_after:
                return []
            return [{"number": 9, "body": "Closes #7", "head": {"sha": self.head}}]
        if method == "GET" and path.endswith("/status"):
            return {"state": self.ci}
        if method == "POST" and "/issues/9/comments" in path and self.revise:
            self.head = "bbb"
        if method == "GET" and path.endswith("/pulls/9"):
            return {"head": {"sha": self.head}}
        return None


def go(api, **kw):
    c = Clock()
    return canary.run(api, "2026-12-18", sleep=c.sleep, now=c.now, wait=FAST, poll=1, **kw)


class Canary(unittest.TestCase):
    def test_a_whole_flow_passes_and_everything_is_closed_without_merging(self):
        api = FakeForgejo(pr_after=2)
        outcome, _ = go(api)
        self.assertEqual(outcome, "pass")
        self.assertIn(("POST", "/repos/ai/mcpsample/issues/7/labels", {"labels": [4]}), api.calls)
        self.assertIn(("PATCH", "/repos/ai/mcpsample/issues/9", {"state": "closed"}), api.calls)
        self.assertIn(("PATCH", "/repos/ai/mcpsample/issues/7", {"state": "closed"}), api.calls)
        self.assertFalse([c for c in api.calls if "merge" in c[1]])

    def test_no_pull_request_in_time_is_no_pr_and_the_issue_is_still_closed(self):
        api = FakeForgejo(pr_after=999)
        self.assertEqual(go(api)[0], "no-pr")
        self.assertIn(("PATCH", "/repos/ai/mcpsample/issues/7", {"state": "closed"}), api.calls)
        self.assertFalse([c for c in api.calls if c[1].endswith("/issues/9")])

    def test_a_job_git_agent_gave_up_on_is_job_failed_at_once(self):
        api = FakeForgejo(pr_after=999, fails=True)
        outcome, seconds = go(api)
        self.assertEqual(outcome, "job-failed")
        self.assertLess(seconds, 3)

    def test_a_red_check_fails_the_check_stage(self):
        api = FakeForgejo(ci="failure")
        self.assertEqual(go(api)[0], "check-failed")
        self.assertIn(("PATCH", "/repos/ai/mcpsample/issues/9", {"state": "closed"}), api.calls)

    def test_a_comment_that_gets_no_new_commit_is_no_revision(self):
        self.assertEqual(go(FakeForgejo(revise=False))[0], "no-revision")

    def test_the_issue_text_is_the_form_git_agent_reads(self):
        text = canary.body("2026-12-18")
        self.assertIn("### Tool\n\ndocument_file\n", text)
        self.assertIn("### Ref\n\nmcpsample:master:src/main/java/net/blantz/mcpsample/StdioConfig.java\n", text)
        self.assertIn("### Description\n\nCanary of 2026-12-18", text)
        self.assertIn("Checked by the weekly canary on 2026-12-18.", text)


if __name__ == "__main__":
    unittest.main()
