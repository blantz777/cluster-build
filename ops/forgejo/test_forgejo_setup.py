# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests forgejo-setup.py's protect decision without Forgejo: python3 ops/forgejo/test_forgejo_setup.py"""

import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("forgejo_setup", HERE / "forgejo-setup.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)

NEW = "check / check (pull_request_target)"
OLD = "check / check (pull_request)"
RULE = {"rule_name": "master"}


def test_no_rule_creates():
    assert setup.protect_step([], "master", NEW, RULE) == ("create", RULE)
    assert setup.protect_step(None, "master", NEW, RULE) == ("create", RULE)
    assert setup.protect_step([{"rule_name": "release"}], "master", NEW, RULE) == ("create", RULE)


def test_same_check_skips():
    existing = [{"rule_name": "master", "enable_status_check": True,
                 "status_check_contexts": [NEW]}]
    assert setup.protect_step(existing, "master", NEW, RULE) == ("skip", None)


def test_other_check_updates():
    existing = [{"rule_name": "master", "enable_status_check": True,
                 "status_check_contexts": [OLD]}]
    assert setup.protect_step(existing, "master", NEW, RULE) == ("update", {"was": OLD})


def test_check_off_or_missing_updates():
    off = [{"rule_name": "master", "enable_status_check": False, "status_check_contexts": [NEW]}]
    assert setup.protect_step(off, "master", NEW, RULE) == ("update", {"was": NEW})
    none = [{"rule_name": "master", "enable_status_check": True}]
    assert setup.protect_step(none, "master", NEW, RULE) == ("update", {"was": "no check"})


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
