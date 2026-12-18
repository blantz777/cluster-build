#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for art-server.py's pure parts: python3 test_art_server.py (run by ops/lint/lint.sh)."""

import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("art_server", Path(__file__).with_name("art-server.py"))
art = importlib.util.module_from_spec(spec)
spec.loader.exec_module(art)


def test_unload_answer():
    assert art.unload_answer("slide", False) == (200, {"unloaded": True}, True)
    assert art.unload_answer(None, False) == (200, {"unloaded": False}, False)
    assert art.unload_answer("cover", True) == (409, {"error": "busy"}, False)
    assert art.unload_answer(None, True) == (409, {"error": "busy"}, False)


def test_idle_too_long():
    assert art.idle_too_long("slide", False, 0, 300, 300)
    assert not art.idle_too_long("slide", False, 0, 299, 300)
    assert not art.idle_too_long(None, False, 0, 999, 300)
    assert not art.idle_too_long("slide", True, 0, 999, 300)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
