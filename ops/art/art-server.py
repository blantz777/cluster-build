#!/usr/bin/env python3
"""The art server: pictures for Music Maker's covers and slideshows, made by mflux (MLX).

launchd runs it (com.lantz.art) with the mflux venv's Python. It holds one model at a time:

  slide  Z-Image Turbo, 8-bit   about 21 GB while painting, 9 steps, under a minute for 1280x720
  cover  Qwen-Image 2512, 4-bit about 29 GB and up to 49 GB at its end, 20 steps, five to six
         minutes; letters a title

  GET  /health    {"status": "ok", "loaded": "slide" | "cover" | null, "busy": true | false}
  POST /generate  {"kind": "slide" | "cover", "prompt": "...", "width": 1280, "height": 720,
                   "seed": 7}  ->  the PNG

Nothing is loaded until the first picture. One picture is made at a time, in the order asked; a
request for the other kind drops the loaded model first. After ART_IDLE_SECONDS (300) without a request the process ends
and launchd starts a fresh, empty one: the sure way to give the memory back. The router's
/v1/images/art is the one caller.
"""

import argparse
import gc
import io
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("ART_PORT", "8097"))
IDLE_SECONDS = float(os.environ.get("ART_IDLE_SECONDS", "300"))
MODELS = os.environ.get("ART_MODELS", os.path.expanduser("~/ai-env/art/models"))
MAX_PROMPT = 2000
MIN_SIDE, MAX_SIDE, STEP = 256, 1536, 16

# kind -> (mflux command module, command class, saved model folder, the model it is, steps)
KINDS = {
    "slide": ("mflux.models.z_image.cli.z_image_turbo_generate", "ZImageTurboCommand",
              "z-image-turbo-q8", "z-image-turbo", 9),
    "cover": ("mflux.models.qwen.cli.qwen_image_generate", "QwenImageCommand",
              "qwen-image-2512-q4", "qwen-image", 20),
}


def log(message):
    print(f"[art-server] {time.strftime('%H:%M:%S')} {message}", flush=True)


def problem(body):
    """Why a request can't be made, or None."""
    if body.get("kind") not in KINDS:
        return "kind is slide or cover"
    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return "prompt is required"
    if len(prompt) > MAX_PROMPT:
        return f"prompt is longer than {MAX_PROMPT} characters"
    for side in ("width", "height"):
        value = body.get(side)
        if not isinstance(value, int) or isinstance(value, bool):
            return f"{side} is required"
        if value < MIN_SIDE or value > MAX_SIDE or value % STEP:
            return f"{side} is a multiple of {STEP} from {MIN_SIDE} to {MAX_SIDE}"
    seed = body.get("seed", 0)
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        return "seed is a whole number"
    return None


def idle_too_long(loaded, busy, last_used, now, limit):
    """True once a loaded, resting server has gone `limit` seconds without a request."""
    return loaded is not None and not busy and now - last_used >= limit


class Studio:
    """The one loaded model. Every load and every picture runs on one worker thread: MLX ties a
    model to the thread that loaded it, and one picture at a time is all the memory allows."""

    def __init__(self):
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio")
        self.count = threading.Lock()
        self.waiting = 0
        self.kind = None
        self.command = None
        self.args = None
        self.model = None
        self.last_used = time.monotonic()

    @property
    def busy(self):
        return self.waiting > 0

    def load(self, kind):
        import importlib

        if self.model is not None:
            log(f"dropping the {self.kind} model")
            self.model = self.command = self.args = self.kind = None
            gc.collect()
            import mlx.core as mx

            mx.clear_cache()
        module, name, folder, base, steps = KINDS[kind]
        began = time.monotonic()
        cli = importlib.import_module(module)
        # The command's own parser gives every option its default; the size is set per picture.
        # It reads sys.argv and takes no list.
        saved, sys.argv = sys.argv, [
            "art-server", "--model", os.path.join(MODELS, folder), "--base-model", base,
            "--prompt", "-", "--steps", str(steps)]
        try:
            self.args = cli.build_parser().parse_args()
        finally:
            sys.argv = saved
        self.command = getattr(cli, name)
        self.model = self.command.load(self.args)
        self.kind = kind
        log(f"loaded the {kind} model in {time.monotonic() - began:.0f} s")

    def paint(self, kind, prompt, width, height, seed):
        if self.kind != kind:
            self.load(kind)
        began = time.monotonic()
        args = argparse.Namespace(**vars(self.args))
        args.width, args.height = width, height
        image = self.command.generate(self.model, args, seed, prompt)
        out = io.BytesIO()
        image.image.save(out, format="PNG")
        log(f"{kind} {width}x{height} in {time.monotonic() - began:.0f} s, {out.tell()} bytes")
        return out.getvalue()

    def picture(self, kind, prompt, width, height, seed):
        """The PNG's bytes, once the pictures asked for earlier are made."""
        with self.count:
            self.waiting += 1
        try:
            return self.worker.submit(self.paint, kind, prompt, width, height, seed).result()
        finally:
            with self.count:
                self.waiting -= 1
            self.last_used = time.monotonic()


STUDIO = Studio()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def answer(self, status, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802 (http.server's name)
        if self.path != "/health":
            return self.answer(404, {"error": "not found"})
        return self.answer(200, {"status": "ok", "loaded": STUDIO.kind, "busy": STUDIO.busy})

    def do_POST(self):  # noqa: N802
        if self.path != "/generate":
            return self.answer(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self.answer(400, {"error": "the body is JSON"})
        if not isinstance(body, dict):
            return self.answer(400, {"error": "the body is a JSON object"})
        why = problem(body)
        if why:
            return self.answer(400, {"error": why})
        try:
            png = STUDIO.picture(body["kind"], body["prompt"].strip(), body["width"],
                                 body["height"], body.get("seed", 0))
        except Exception as e:  # noqa: BLE001 (any model failure is the caller's 500)
            log(f"failed: {e!r}")
            return self.answer(500, {"error": "the picture couldn't be made"})
        return self.answer(200, png, "image/png")


def watch():
    """Ends the process once the loaded model has rested long enough; launchd starts a new one."""
    while True:
        time.sleep(5)
        if idle_too_long(STUDIO.kind, STUDIO.busy, STUDIO.last_used, time.monotonic(),
                         IDLE_SECONDS):
            log(f"idle for {IDLE_SECONDS:.0f} s with the {STUDIO.kind} model loaded: "
                "ending to free memory")
            os._exit(0)


def main():
    threading.Thread(target=watch, daemon=True).start()
    host = os.environ.get("ART_HOST", "127.0.0.1")
    log(f"listening on {host}:{PORT}, models in {MODELS}")
    ThreadingHTTPServer((host, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
