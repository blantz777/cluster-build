#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for music-server.py's pure parts and its control port: python3 test_music_server.py
(run by ops/lint/lint.sh)."""

import importlib.util
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

spec = importlib.util.spec_from_file_location("music_server", Path(__file__).with_name("music-server.py"))
music = importlib.util.module_from_spec(spec)
spec.loader.exec_module(music)


def test_busy():
    assert music.busy(None)
    assert not music.busy({})
    assert not music.busy({"queue_size": 0, "jobs": {"queued": 0, "running": 0}})
    assert music.busy({"queue_size": 1})
    assert music.busy({"jobs": {"queued": 1}})
    assert music.busy({"jobs": {"running": 1}})


def test_idle_for():
    assert music.idle_for(None, True, False, 7) == 7
    assert music.idle_for(3, True, False, 7) == 3
    assert music.idle_for(3, False, False, 7) is None
    assert music.idle_for(3, True, True, 7) is None


def test_unload_answer():
    assert music.unload_answer(True, False) == (200, {"unloaded": True}, True)
    assert music.unload_answer(False, False) == (200, {"unloaded": False}, False)
    assert music.unload_answer(True, True) == (409, {"error": "busy"}, False)


def test_unload_handoff():
    unload = music.Unload()
    seen = []

    def loop():
        seen.append(unload.asked.wait(5))
        unload.reply(200, {"unloaded": True})

    worker = threading.Thread(target=loop)
    worker.start()
    assert unload.ask(5) == (200, {"unloaded": True})
    worker.join()
    assert seen == [True]
    assert not unload.asked.is_set()


def test_unload_unanswered():
    unload = music.Unload()
    assert unload.ask(0.05) == (503, {"error": "no answer"})
    assert not unload.asked.is_set()


def post(port, path):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b"", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            return res.status, json.load(res)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_control_port():
    server = ThreadingHTTPServer(("127.0.0.1", 0), music.Control)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def loop():
        music.UNLOAD.asked.wait(5)
        music.UNLOAD.reply(409, {"error": "busy"})

    worker = threading.Thread(target=loop)
    worker.start()
    try:
        assert post(port, "/unload") == (409, {"error": "busy"})
        assert post(port, "/other") == (404, {"error": "not found"})
    finally:
        worker.join()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
