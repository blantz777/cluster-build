#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""The Whisper server: speech to text on the GPU (mlx-whisper), for Recipe Helper.

launchd runs it (net.blantz.whisper) with its venv's Python. It answers the one call Recipe Helper
makes of the Whisper ASR webservice container it replaces (cluster-build#93), so only the address
changes:

  GET  /health   {"status": "ok", "loaded": true | false, "busy": true | false}
  POST /asr      multipart/form-data with the recording as `audio_file` (any format ffmpeg reads)
                 ->  the transcript as plain text, or {"text": ..., "language": ...} with
                 ?output=json. Read from the query: output (txt, json), task (transcribe,
                 translate), language (a code such as en; found from the recording when absent),
                 vad_filter (true unless "false"). Others (encode, ...) are accepted and ignored.

The speech filter (Silero VAD, the one faster-whisper ships) runs first and only the spoken parts
reach the model: without it a recording of music alone comes back as invented words, as the
container's does with vad_filter=false. A recording with no speech answers with empty text.

Nothing is loaded until the first recording (about 20 s); a 3.5 minute recording then takes about
8 s. One recording at a time, in the order asked. After WHISPER_IDLE_SECONDS (900) without a
request the process ends and launchd starts a fresh, empty one: the sure way to give the memory
(about 3 GB) back on a machine that needs it for songs and pictures.
"""

import json
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

PORT = int(os.environ.get("WHISPER_PORT", "9000"))
IDLE_SECONDS = float(os.environ.get("WHISPER_IDLE_SECONDS", "900"))
MODEL = os.environ.get("WHISPER_MODEL", os.path.expanduser("~/ai-env/whisper/models/whisper-medium-mlx"))
# The largest upload taken: Recipe Helper sends a video's sound or the video itself.
MAX_BYTES = int(os.environ.get("WHISPER_MAX_BYTES", str(1024 * 1024 * 1024)))
RATE = 16000
OUTPUTS = ("txt", "json")
TASKS = ("transcribe", "translate")


def log(message):
    print(f"[whisper-server] {time.strftime('%H:%M:%S')} {message}", flush=True)


def options(query):
    """The call's settings from its query string: (settings, None) or (None, why not)."""
    asked = {key: values[-1] for key, values in parse_qs(query).items()}
    output = asked.get("output", "txt")
    if output not in OUTPUTS:
        return None, "output is txt or json"
    task = asked.get("task", "transcribe")
    if task not in TASKS:
        return None, "task is transcribe or translate"
    language = asked.get("language") or None
    if language is not None and not (language.isalpha() and len(language) <= 3):
        return None, "language is a code such as en"
    return {"output": output, "task": task, "language": language,
            "vad": asked.get("vad_filter", "true").lower() != "false"}, None


def upload(content_type, body):
    """The bytes of the form's audio_file, or None when the body isn't such a form."""
    if not content_type.lower().startswith("multipart/form-data"):
        return None
    message = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + content_type.encode() + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
    if not message.is_multipart():
        return None
    for part in message.iter_parts():
        if part.get_param("name", header="content-disposition") == "audio_file":
            return part.get_payload(decode=True)
    return None


def length_problem(header, limit):
    """Why a body of this Content-Length can't be read: (status, why), or None."""
    try:
        length = int(header or "")
    except ValueError:
        return 411, "Content-Length is required"
    if length <= 0:
        return 400, "the body is empty"
    if length > limit:
        return 413, f"the recording is larger than {limit // (1024 * 1024)} MB"
    return None


def spoken(audio, spans):
    """The samples inside the speech spans, joined; None when there are none."""
    parts = [audio[span["start"]:span["end"]] for span in spans]
    if not parts:
        return None
    import numpy as np

    return np.concatenate(parts)


def idle_too_long(loaded, busy, last_used, now, limit):
    """True once a loaded, resting server has gone `limit` seconds without a request."""
    return loaded and not busy and now - last_used >= limit


class Desk:
    """Every recording is heard on one worker thread: MLX ties a model to the thread that loaded
    it, and one at a time keeps the memory in bounds."""

    def __init__(self):
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desk")
        self.count = threading.Lock()
        self.waiting = 0
        self.loaded = False
        self.last_used = time.monotonic()

    @property
    def busy(self):
        return self.waiting > 0

    def hear(self, path, settings):
        import mlx_whisper
        import numpy as np
        from mlx_whisper.audio import load_audio

        began = time.monotonic()
        audio = np.array(load_audio(path))
        seconds = len(audio) / RATE
        if settings["vad"]:
            from faster_whisper.vad import VadOptions, get_speech_timestamps

            audio = spoken(audio, get_speech_timestamps(audio, VadOptions()))
        if audio is None or len(audio) == 0:
            log(f"{seconds:.0f} s of sound, no speech, {time.monotonic() - began:.1f} s")
            return {"text": "", "language": settings["language"]}
        extra = {"language": settings["language"]} if settings["language"] else {}
        result = mlx_whisper.transcribe(
            audio, path_or_hf_repo=MODEL, task=settings["task"], verbose=None, **extra)
        self.loaded = True
        text = result["text"].strip()
        log(f"{seconds:.0f} s of sound, {len(audio) / RATE:.0f} s of speech, "
            f"{len(text.split())} words in {time.monotonic() - began:.1f} s")
        return {"text": text, "language": result.get("language")}

    def transcript(self, path, settings):
        """The transcript, once the recordings sent earlier are done."""
        with self.count:
            self.waiting += 1
        try:
            return self.worker.submit(self.hear, path, settings).result()
        finally:
            with self.count:
                self.waiting -= 1
            self.last_used = time.monotonic()


DESK = Desk()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, status, body, kind="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        if status >= 400:
            # The body may not have been read: the connection can't be used again.
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802 (http.server's name)
        if urlsplit(self.path).path != "/health":
            return self.answer(404, {"error": "not found"})
        return self.answer(200, {"status": "ok", "loaded": DESK.loaded, "busy": DESK.busy})

    def do_POST(self):  # noqa: N802
        url = urlsplit(self.path)
        if url.path != "/asr":
            return self.answer(404, {"error": "not found"})
        settings, why = options(url.query)
        if why:
            return self.answer(400, {"error": why})
        bad = length_problem(self.headers.get("Content-Length"), MAX_BYTES)
        if bad:
            return self.answer(bad[0], {"error": bad[1]})
        body = self.rfile.read(int(self.headers["Content-Length"]))
        recording = upload(self.headers.get("Content-Type", ""), body)
        del body
        if not recording:
            return self.answer(400, {"error": "send the recording as the form field audio_file"})
        try:
            with tempfile.NamedTemporaryFile(prefix="whisper-", suffix=".upload") as file:
                file.write(recording)
                file.flush()
                del recording
                result = DESK.transcript(file.name, settings)
        except Exception as e:  # noqa: BLE001 (any decoding or model failure is the caller's 500)
            # ffmpeg's complaint about a file it can't read is long; its end says why.
            log(f"failed: {type(e).__name__}: {str(e).strip()[-200:]!r}")
            return self.answer(500, {"error": "the recording couldn't be transcribed"})
        if settings["output"] == "json":
            return self.answer(200, result)
        return self.answer(200, result["text"] + "\n", "text/plain; charset=utf-8")


def watch():
    """Ends the process once the loaded model has rested long enough; launchd starts a new one."""
    while True:
        time.sleep(5)
        if idle_too_long(DESK.loaded, DESK.busy, DESK.last_used, time.monotonic(), IDLE_SECONDS):
            log(f"idle for {IDLE_SECONDS:.0f} s with the model loaded: ending to free memory")
            os._exit(0)


def main():
    threading.Thread(target=watch, daemon=True).start()
    host = os.environ.get("WHISPER_HOST", "127.0.0.1")
    log(f"listening on {host}:{PORT}, model {MODEL}")
    ThreadingHTTPServer((host, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
