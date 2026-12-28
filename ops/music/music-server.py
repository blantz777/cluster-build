#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Runs the ACE-Step API server and restarts it to give its models' memory back.

ACE-Step loads its models for the first song (23 to 43 s, measured from its log) and has no way to
unload them (about 23 GB while a song is made), so the only way to give the memory back is to end
the process. This wrapper is what launchd runs (net.blantz.music): it starts acestep-api, looks at
/health and /v1/stats every few seconds, and stops the server and starts a fresh one

  - when the models are loaded and no job has been queued or running for MUSIC_IDLE_SECONDS (480), or
  - when asked to, on its own control port (MUSIC_CONTROL_PORT, 8196):

      POST /unload   {"unloaded": true} once the server has been stopped; {"unloaded": false} with
                     nothing loaded; 409 while a song is made or waits

The fresh server answers /health about 5 s later, empty. The router asks for the memory when a
request waits for the chat model it moved out of the way, and waits for /health to report no models
(or not answer) before it loads that model again (Ai-router, music/MusicSwap). So the models stay
loaded between the songs of a sitting, and a chat request doesn't wait out the idle time
(cluster-build#92).

Standard library only; run by the ACE-Step venv's Python. Arguments are passed to acestep-api.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = os.environ.get("MUSIC_PORT", "8096")
CONTROL_PORT = int(os.environ.get("MUSIC_CONTROL_PORT", "8196"))
IDLE_SECONDS = float(os.environ.get("MUSIC_IDLE_SECONDS", "480"))
POLL_SECONDS = float(os.environ.get("MUSIC_POLL_SECONDS", "5"))
# How long POST /unload waits for the server to be stopped (stop() itself gives it 20 s).
UNLOAD_SECONDS = 30
BASE = f"http://127.0.0.1:{PORT}"


def log(message):
    print(f"[music-server] {time.strftime('%H:%M:%S')} {message}", flush=True)


def get(path):
    """The JSON answer's "data", or None when the server doesn't answer."""
    try:
        with urllib.request.urlopen(BASE + path, timeout=5) as res:
            return json.load(res).get("data") or {}
    except (OSError, ValueError):
        return None


def busy(stats):
    """True while a job is queued or running; an unreadable answer counts as busy."""
    if stats is None:
        return True
    jobs = stats.get("jobs") or {}
    return bool(stats.get("queue_size") or jobs.get("queued") or jobs.get("running"))


def idle_for(idle_since, loaded, is_busy, now):
    """When the loaded server went idle: None while it is empty or working."""
    if not loaded or is_busy:
        return None
    return idle_since if idle_since is not None else now


def state():
    """(models loaded, a job queued or running), as the server says now."""
    health = get("/health")
    loaded = bool(health and health.get("models_initialized"))
    return loaded, loaded and busy(get("/v1/stats"))


def unload_answer(loaded, is_busy):
    """What POST /unload answers: (status, body, whether the server is restarted to free memory)."""
    if loaded and is_busy:
        return 409, {"error": "busy"}, False
    return 200, {"unloaded": loaded}, loaded


class Unload:
    """One request at a time to restart the server, handed from the control port to the main loop,
    which is the only place the server is stopped."""

    def __init__(self):
        self.asked = threading.Event()
        self.answered = threading.Event()
        self.lock = threading.Lock()
        self.answer = None

    def ask(self, timeout):
        """Asks the main loop and waits for its answer: (status, body)."""
        with self.lock:
            self.answered.clear()
            self.asked.set()
            if not self.answered.wait(timeout):
                self.asked.clear()
                return 503, {"error": "no answer"}
            return self.answer

    def reply(self, status, body):
        self.answer = (status, body)
        self.asked.clear()
        self.answered.set()


UNLOAD = Unload()


class Control(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):  # noqa: N802
        if self.path != "/unload":
            return self.send_json(404, {"error": "not found"})
        return self.send_json(*UNLOAD.ask(UNLOAD_SECONDS))

    def send_json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def stop(child):
    child.terminate()
    try:
        child.wait(timeout=20)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def main(argv):
    command = [os.path.join(os.path.dirname(sys.executable), "acestep-api"), *argv]
    child = None

    def shutdown(*_):
        if child is not None and child.poll() is None:
            stop(child)
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    control = ThreadingHTTPServer(("0.0.0.0", CONTROL_PORT), Control)
    threading.Thread(target=control.serve_forever, daemon=True).start()
    while True:
        log("starting " + " ".join(command))
        child = subprocess.Popen(command)
        idle_since = None
        while child.poll() is None:
            asked = UNLOAD.asked.wait(POLL_SECONDS)
            loaded, is_busy = state()
            if asked:
                status, body, restart = unload_answer(loaded, is_busy)
                if restart:
                    log("asked to unload: restarting to free memory")
                    stop(child)
                UNLOAD.reply(status, body)
                continue
            now = time.monotonic()
            idle_since = idle_for(idle_since, loaded, is_busy, now)
            if idle_since is not None and now - idle_since >= IDLE_SECONDS:
                log(f"idle for {IDLE_SECONDS:.0f} s with models loaded: restarting to free memory")
                stop(child)
        if child.returncode not in (0, -signal.SIGTERM, -signal.SIGKILL):
            log(f"acestep-api exited with {child.returncode}")
            time.sleep(5)


if __name__ == "__main__":
    main(sys.argv[1:])
