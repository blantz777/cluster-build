#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""The art server: pictures for Music Maker's covers and slideshows, made by mflux (MLX).

launchd runs it (net.blantz.art) with the mflux venv's Python. It holds one model at a time:

  slide  Z-Image Turbo, 8-bit   about 21 GB while painting, 9 steps, under a minute for 1280x720
  cover  Qwen-Image 2512, 4-bit about 29 GB and up to 49 GB at its end, 20 steps, five to six
         minutes; letters a title
  poster FLUX.2 klein 4B, 8-bit about 10 GB, 4 steps, about half a minute for 832x1216; paints
         from a photo ("image", base64), keeping the people in it recognisable

  GET  /health    {"status": "ok", "loaded": "slide" | "cover" | null, "busy": true | false}
  POST /generate  {"kind": "slide" | "cover" | "poster", "prompt": "...", "width": 1280,
                   "height": 720, "seed": 7, "image": "<base64, poster only>"}  ->  the PNG
  POST /unload    gives the memory back now: {"unloaded": true} and the process ends as when idle;
                  {"unloaded": false} with nothing loaded; 409 while a picture is made or waits

Nothing is loaded until the first picture. One picture is made at a time, in the order asked; a
request for the other kind drops the loaded model first. After ART_IDLE_SECONDS (300) without a request the process ends
and launchd starts a fresh, empty one: the sure way to give the memory back. The router's
/v1/images/art is the one caller.
"""

import argparse
import base64
import binascii
import gc
import io
import json
import os
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("ART_PORT", "8097"))
IDLE_SECONDS = float(os.environ.get("ART_IDLE_SECONDS", "300"))
MODELS = os.environ.get("ART_MODELS", os.path.expanduser("~/ai-env/art/models"))
MAX_PROMPT = 2000
MIN_SIDE, MAX_SIDE, STEP = 256, 1536, 16
# A poster's photo: at most this many bytes once decoded; its longer side is brought down to
# PHOTO_SIDE before the model sees it.
MAX_PHOTO_BYTES = 20 * 1024 * 1024
PHOTO_SIDE = 1536
# The photo kind: its saved model folder, the model it is, steps. It has no mflux command class,
# so Studio loads and calls it itself.
POSTER = ("flux2-klein-4b-q8", "flux2-klein-4b", 4)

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
    kind = body.get("kind")
    if kind not in KINDS and kind != "poster":
        return "kind is slide, cover or poster"
    if kind == "poster":
        why = photo_problem(body.get("image"))
        if why:
            return why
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


def photo_problem(image):
    """Why a poster's photo can't be used, or None. It is base64 of an image file."""
    if not isinstance(image, str) or not image:
        return "image is required for a poster"
    if len(image) > MAX_PHOTO_BYTES * 4 // 3 + 4:
        return f"image is larger than {MAX_PHOTO_BYTES // (1024 * 1024)} MB"
    try:
        base64.b64decode(image, validate=True)
    except (binascii.Error, ValueError):
        return "image is base64"
    return None


def unload_answer(loaded, busy):
    """What POST /unload answers: (status, body, whether the process ends to free the memory)."""
    if busy:
        return 409, {"error": "busy"}, False
    return 200, {"unloaded": loaded is not None}, loaded is not None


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
        began = time.monotonic()
        if kind == "poster":
            self.model = load_poster()
            self.kind = kind
            log(f"loaded the {kind} model in {time.monotonic() - began:.0f} s")
            return
        module, name, folder, base, steps = KINDS[kind]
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

    def paint(self, kind, prompt, width, height, seed, photo=None):
        if self.kind != kind:
            self.load(kind)
        began = time.monotonic()
        if kind == "poster":
            image = paint_poster(self.model, prompt, width, height, seed, photo)
        else:
            args = argparse.Namespace(**vars(self.args))
            args.width, args.height = width, height
            image = self.command.generate(self.model, args, seed, prompt)
        out = io.BytesIO()
        image.image.save(out, format="PNG")
        log(f"{kind} {width}x{height} in {time.monotonic() - began:.0f} s, {out.tell()} bytes")
        return out.getvalue()

    def picture(self, kind, prompt, width, height, seed, photo=None):
        """The PNG's bytes, once the pictures asked for earlier are made."""
        with self.count:
            self.waiting += 1
        try:
            return self.worker.submit(
                self.paint, kind, prompt, width, height, seed, photo).result()
        finally:
            with self.count:
                self.waiting -= 1
            self.last_used = time.monotonic()


def load_poster():
    """FLUX.2 klein from its saved folder, the way mflux's own edit command builds it."""
    from mflux.models.common.config.model_config import AVAILABLE_MODELS
    from mflux.models.common.resolution.config_resolution import ConfigResolution
    from mflux.models.flux2.variants import Flux2KleinEdit

    folder, base, _ = POSTER
    path = os.path.join(MODELS, folder)
    family = tuple(k for k in AVAILABLE_MODELS if k.startswith("flux2-") and k != base)
    config = ConfigResolution.resolve_restricted(
        path, base, model_path=path, extra_keys=family, base_model=base)
    return Flux2KleinEdit(model_config=config, quantize=None, model_path=path)


def paint_poster(model, prompt, width, height, seed, photo):
    """A picture of the people in `photo` (an image file's bytes), as the prompt says."""
    from pathlib import Path

    from PIL import Image, ImageOps

    with tempfile.TemporaryDirectory() as folder:
        # Turned the way the camera held it, without its metadata, and no larger than needed.
        picture = ImageOps.exif_transpose(Image.open(io.BytesIO(photo))).convert("RGB")
        picture.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
        path = Path(folder) / "photo.png"
        picture.save(path)
        return model.generate_image(
            seed=seed, prompt=prompt, width=width, height=height, guidance=1.0,
            image_paths=[path], num_inference_steps=POSTER[2],
            scheduler="flow_match_euler_discrete")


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
        if self.path == "/unload":
            # The router asks when a chat waits for the memory and no picture is wanted
            # (Ai-router#41). Ending the process is the sure way, as after an idle spell.
            status, body, end = unload_answer(STUDIO.kind, STUDIO.busy)
            self.answer(status, body)
            if end:
                log(f"asked to unload the {STUDIO.kind} model: ending to free memory")
                self.wfile.flush()
                os._exit(0)
            return None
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
            photo = base64.b64decode(body["image"]) if body["kind"] == "poster" else None
            png = STUDIO.picture(body["kind"], body["prompt"].strip(), body["width"],
                                 body["height"], body.get("seed", 0), photo)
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
