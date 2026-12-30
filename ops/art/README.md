# art: the picture server for Music Maker and Poster Maker

Paints pictures on the 64 GB Studio (10.0.1.246): Music Maker's slides with Z-Image Turbo (8-bit,
about 55 s for 1280x720) and song covers with Qwen-Image 2512 (4-bit, five to six minutes for
1024x1024; it letters the song's title), and Poster Maker's posters with FLUX.2 klein 4B (8-bit,
kind `poster`: painted from a photo sent with the request, keeping the people in it recognisable;
36 s for 832x1216 and 50 s for 1024x1504 on defiant, about 10 GB, not yet measured on the
Studio). All run on MLX through
[mflux](https://github.com/filipstrand/mflux). The router's `POST /v1/images/art` (Ai-router,
`art/`) is its one caller; Music Maker and Poster Maker (:8087) call the router.

```
music-maker :8085 ── POST /v1/images/art ──► router :8080 ── POST /generate ──► art-server :8097
        (defiant)                              (defiant)                         (64 GB Studio)
```

`art-server.py` keeps one model in memory at a time, paints one picture at a time (others wait),
and ends itself after `ART_IDLE_SECONDS` (300) without work; launchd starts it again, empty, so the
memory is free between uses.

| | |
|---|---|
| `GET /health` | `{"status":"ok","loaded":"slide"\|"cover"\|"poster"\|null,"busy":bool}` |
| `POST /generate` | `{"kind":"slide"\|"cover"\|"poster","prompt","width","height","seed","image"}` → PNG; `image` is a poster's photo (base64 of a JPEG or PNG, at most 20 MB; turned as its camera held it and brought down to 1536 pixels, written only to a temporary folder for the model); sizes are multiples of 16 from 256 to 1536; 400 and 500 answer `{"error"}` |
| `POST /unload` | gives the memory back now, for the router when a chat waits for the Studio's models and no picture is wanted (Ai-router#41): `{"unloaded":true}` and the process ends, as after an idle spell; `{"unloaded":false}` with nothing loaded; 409 `{"error":"busy"}` while a picture is made or waits |

## On studio3 (36 GB, since cluster-build#93)

Measured 2026-12-30 on studio3 (10.0.1.245, M4 Max, 36 GB), requests sent straight to it, nothing
else working: a slide 44 to 48 s (58 s with the load), a poster 33 to 36 s, a cover 372 s. A
slide's model holds 21 GB with no swap; a cover's 27 to 28 GB, with about 5 GB of swap as it
finishes. The music server's models don't fit beside these, so the router has songs and pictures
take turns (`media.take-turns`) and unloads no chat model. There the server keeps its model for a
day (`ART_IDLE=86400`, the installer's default), not five minutes: the machine has no chat model
to give the memory to, and the router has it unloaded when a song begins. The sections below are
the 64 GB Studio's; `ART_HOST=10.0.1.246 ART_IDLE=300 ./install.sh` installs there.

## Why the Studio, and what it costs there

Until 2026-12-13 the server ran on defiant, where the router unloaded the strong chat model (and
Flux) for every painted slideshow and every song's cover, so chats stalled. On the Studio the
router unloads the planning and coding models instead (`art.swap-backends` in Ai-router's
`art.properties`), and background planning, coding and the second critic wait.

Measured on the Studio on 2026-12-13 (48-core GPU; defiant has 64), one run each:

| Ollama models loaded meanwhile | Slide | Cover | Memory |
|---|---|---|---|
| planning + coding (nothing unloaded) | 63, 96, 108 s | 401 s | swap up to 27 GB |
| planning only | 53 s | 466 s | slides: no swap; cover: swap up to 49 GB |
| coding only | 54 s | 333 s | cover: clean until a short 8 GB spike at its end |
| defiant, for comparison | 41 s | about 300 s | |

The server's memory: about 21 GB while slides are painted; 29 GB for a cover, rising to 44 to
49 GB as it finishes. So both Ollama models are unloaded for any picture. Not yet measured: a
cover painted right after its song, while the music server (about 23 GB, same machine) still
holds its models.

## Install

Run on defiant; it works over ssh, as `ops/music/install.sh` does.

```bash
cd ~/git/ai/cluster-build/ops/art
./install.sh                 # venv, the three models, login agent net.blantz.art, waits for /health
./install.sh --remove        # stop it on the Studio (venv and models stay)
./install.sh --remove-local  # stop the agent that ran on defiant until 2026-12-13
```

The saved, quantized models (10 GB, 26 GB and 8 GB) are copied from `~/ai-env/art/models` on defiant
when they are there. Otherwise they are made on the Studio from the Hugging Face weights (33 GB,
58 GB and 22 GB, downloaded once into `~/ai-env/art/hf` there, no account needed), and that download cache
can be deleted afterwards. The Studio needs `uv` in `~/.local/bin`. `install.sh` keeps defiant's
`~/ai-env/art/models` out of Time Machine: defiant backs up to the NAS, and the backup that followed
the first 33 GB of saved models (2026-12-11) stalled the NAS's disks for ten minutes, so Grafana
there failed its health check (cluster-build#41).

Moving the server is three steps, in this order: `./install.sh` (the Studio's server starts,
unused), deploy the router (`cluster.art.url` and `art.swap-backends` point it at the Studio),
then `./install.sh --remove-local`.

Settings (environment, in the plist): `ART_PORT` 8097, `ART_HOST` 0.0.0.0 (the router is on
another machine), `ART_MODELS`, `ART_IDLE_SECONDS`. Log: `~/ai-env/art/logs/server.log` on the
Studio. The address the router uses is `cluster.art.url` in `config/cluster.properties`.
