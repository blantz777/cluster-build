#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Runs the ACE-Step API server and restarts it once it has been idle with its models loaded.

ACE-Step loads its models for the first song and has no way to unload them (about 23 GB while a
song is made), so the only way to give the memory back is to end the process. This wrapper is what
launchd runs (net.blantz.music): it starts acestep-api, looks at /health and /v1/stats every few
seconds, and when the models are loaded and no job has been queued or running for MUSIC_IDLE_SECONDS
(120) it stops the server and starts a fresh one, which comes up empty in about a minute. The
router waits for /health to report no models (or not answer) before it loads the chat model it
moved out of the way (Ai-router, music/MusicSwap).

Standard library only; run by the ACE-Step venv's Python. Arguments are passed to acestep-api.
"""

import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

PORT = os.environ.get("MUSIC_PORT", "8096")
IDLE_SECONDS = float(os.environ.get("MUSIC_IDLE_SECONDS", "120"))
POLL_SECONDS = float(os.environ.get("MUSIC_POLL_SECONDS", "5"))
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
    while True:
        log("starting " + " ".join(command))
        child = subprocess.Popen(command)
        idle_since = None
        while child.poll() is None:
            time.sleep(POLL_SECONDS)
            health = get("/health")
            loaded = bool(health and health.get("models_initialized"))
            now = time.monotonic()
            idle_since = idle_for(idle_since, loaded, loaded and busy(get("/v1/stats")), now)
            if idle_since is not None and now - idle_since >= IDLE_SECONDS:
                log(f"idle for {IDLE_SECONDS:.0f} s with models loaded: restarting to free memory")
                stop(child)
        if child.returncode not in (0, -signal.SIGTERM, -signal.SIGKILL):
            log(f"acestep-api exited with {child.returncode}")
            time.sleep(5)


if __name__ == "__main__":
    main(sys.argv[1:])
