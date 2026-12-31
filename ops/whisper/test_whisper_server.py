#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for whisper-server.py's pure parts: python3 test_whisper_server.py."""

import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "whisper_server", Path(__file__).with_name("whisper-server.py"))
whisper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(whisper)


def form(name, payload, boundary="B0undary"):
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="a.m4a"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n").encode() + payload
    return f"multipart/form-data; boundary={boundary}", body + f"\r\n--{boundary}--\r\n".encode()


def test_options_as_recipe_helper_asks():
    settings, why = whisper.options("task=transcribe&encode=true&output=txt&vad_filter=true")
    assert why is None
    assert settings == {"output": "txt", "task": "transcribe", "language": None, "vad": True}


def test_options_defaults_and_choices():
    assert whisper.options("")[0] == {
        "output": "txt", "task": "transcribe", "language": None, "vad": True}
    assert whisper.options("output=json&task=translate&language=de&vad_filter=False")[0] == {
        "output": "json", "task": "translate", "language": "de", "vad": False}
    assert whisper.options("language=")[0]["language"] is None


def test_options_refused():
    assert whisper.options("output=srt") == (None, "output is txt or json")
    assert whisper.options("task=sing") == (None, "task is transcribe or translate")
    assert whisper.options("language=en-US") == (None, "language is a code such as en")
    assert whisper.options("language=engl") == (None, "language is a code such as en")


def test_upload_finds_the_recording():
    payload = bytes(range(256)) + b"\r\n--not the boundary\r\n"
    assert whisper.upload(*form("audio_file", payload)) == payload


def test_upload_refuses_other_bodies():
    assert whisper.upload(*form("file", b"abc")) is None
    assert whisper.upload("application/json", b"{}") is None
    assert whisper.upload("multipart/form-data; boundary=x", b"no parts here") is None


def test_length_problem():
    assert whisper.length_problem("10", 10) is None
    assert whisper.length_problem("11", 10)[0] == 413
    assert whisper.length_problem("3000000", 2 * 1024 * 1024) == (
        413, "the recording is larger than 2 MB")
    assert whisper.length_problem(None, 10) == (411, "Content-Length is required")
    assert whisper.length_problem("ten", 10) == (411, "Content-Length is required")
    assert whisper.length_problem("0", 10) == (400, "the body is empty")


def test_spoken_keeps_only_the_spans():
    audio = list(range(10))
    try:
        import numpy as np
    except ImportError:  # the machine that lints may have no numpy: the empty case is all it can run
        assert whisper.spoken(audio, []) is None
        return
    kept = whisper.spoken(np.array(audio), [{"start": 1, "end": 3}, {"start": 7, "end": 9}])
    assert kept.tolist() == [1, 2, 7, 8]
    assert whisper.spoken(np.array(audio), []) is None


def test_idle_too_long():
    assert whisper.idle_too_long(True, False, 0, 900, 900)
    assert not whisper.idle_too_long(True, False, 0, 899, 900)
    assert not whisper.idle_too_long(False, False, 0, 9999, 900)
    assert not whisper.idle_too_long(True, True, 0, 9999, 900)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
