# art: the picture server for Music Maker

Paints Music Maker's pictures on the 64 GB Studio (10.0.1.246): slides with Z-Image Turbo (8-bit,
about 55 s for 1280x720) and song covers with Qwen-Image 2512 (4-bit, five to six minutes for
1024x1024; it letters the song's title). Both run on MLX through
[mflux](https://github.com/filipstrand/mflux). The router's `POST /v1/images/art` (Ai-router,
`art/`) is its one caller; Music Maker calls the router.

```
music-maker :8085 ── POST /v1/images/art ──► router :8080 ── POST /generate ──► art-server :8097
        (defiant)                              (defiant)                         (64 GB Studio)
```

`art-server.py` keeps one model in memory at a time, paints one picture at a time (others wait),
and ends itself after `ART_IDLE_SECONDS` (300) without work; launchd starts it again, empty, so the
memory is free between uses.

| | |
|---|---|
| `GET /health` | `{"status":"ok","loaded":"slide"\|"cover"\|null,"busy":bool}` |
| `POST /generate` | `{"kind":"slide"\|"cover","prompt","width","height","seed"}` → PNG; sizes are multiples of 16 from 256 to 1536; 400 and 500 answer `{"error"}` |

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
./install.sh                 # venv, both models, login agent com.lantz.art, waits for /health
./install.sh --remove        # stop it on the Studio (venv and models stay)
./install.sh --remove-local  # stop the agent that ran on defiant until 2026-12-13
```

The saved, quantized models (10 GB and 26 GB) are copied from `~/ai-env/art/models` on defiant
when they are there. Otherwise they are made on the Studio from the Hugging Face weights (33 GB and
58 GB, downloaded once into `~/ai-env/art/hf` there, no account needed), and that download cache
can be deleted afterwards. The Studio needs `uv` in `~/.local/bin`.

Moving the server is three steps, in this order: `./install.sh` (the Studio's server starts,
unused), deploy the router (`cluster.art.url` and `art.swap-backends` point it at the Studio),
then `./install.sh --remove-local`.

Settings (environment, in the plist): `ART_PORT` 8097, `ART_HOST` 0.0.0.0 (the router is on
another machine), `ART_MODELS`, `ART_IDLE_SECONDS`. Log: `~/ai-env/art/logs/server.log` on the
Studio. The address the router uses is `cluster.art.url` in `config/cluster.properties`.
