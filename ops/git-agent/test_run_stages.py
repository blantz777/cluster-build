#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz
"""Tests for run_stages.py: python3 ops/git-agent/test_run_stages.py"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_stages  # noqa: E402


class Stages(unittest.TestCase):
    def test_runs_and_history_are_counted_together(self):
        root = Path(tempfile.mkdtemp())
        run = root / "20261218-000000-create_app-1"
        run.mkdir()
        (run / "run.json").write_text(json.dumps({
            "tool": "create_app", "outcome": "ok", "millis": 6000000,
            "build_outcome": "PASSED_WITH_TESTS_DROPPED",
            "totals": {"model_millis": 3000000, "builds": 4},
            "pull": {"outcome": "merged", "revisions": 2},
        }))
        (root / "history.jsonl").write_text(json.dumps({
            "tool": "create_app", "outcome": "ok", "millis": 3000000, "build_outcome": "PASSED",
            "pull": "closed", "revisions": 0}) + "\n")
        text = run_stages.report(run_stages.load(root))
        self.assertIn("create_app: 2 runs (2 ok); median 75.0 min, slowest 100.0 min", text)
        self.assertIn("model calls 50% of the run time, builds and the rest 50% (4 builds in 1 runs)", text)
        self.assertIn("builds: 1 PASSED_WITH_TESTS_DROPPED, 1 PASSED", text)
        self.assertIn("pull requests: 1 merged, 1 closed; 2 revisions in all", text)

    def test_no_runs(self):
        self.assertEqual(run_stages.report(run_stages.load(Path(tempfile.mkdtemp()))), "no runs recorded")


if __name__ == "__main__":
    unittest.main()
