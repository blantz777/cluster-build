# art: the picture server for Music Maker

Paints Music Maker's pictures on defiant: slides with Z-Image Turbo (8-bit, about 40 s for
1280x720, 8 GB of memory) and song covers with Qwen-Image 2512 (4-bit, about 5 minutes for
1024x1024, 29 GB; it letters the song's title). Both run on MLX through
[mflux](https://github.com/filipstrand/mflux). The router's `POST /v1/images/art` (Ai-router,
`art/`) is its one caller; Music Maker calls the router.

```
music-maker :8085 ── POST /v1/images/art ──► router :8080 ── POST /generate ──► art-server :8097
```

`art-server.py` keeps one model in memory at a time, paints one picture at a time (others wait),
and ends itself after `ART_IDLE_SECONDS` (300) without work; launchd starts it again, empty, so the
memory is free between uses.

| | |
|---|---|
| `GET /health` | `{"status":"ok","loaded":"slide"\|"cover"\|null,"busy":bool}` |
| `POST /generate` | `{"kind":"slide"\|"cover","prompt","width","height","seed"}` → PNG; sizes are multiples of 16 from 256 to 1536; 400 and 500 answer `{"error"}` |

## Install

```bash
cd ~/git/ai/cluster-build/ops/art
./install.sh            # venv, both models, login agent com.lantz.art, waits for /health
./install.sh --remove
```

The models are downloaded once from Hugging Face (33 GB and 58 GB, no account needed) and saved
quantized into `~/ai-env/art/models` (10 GB and 26 GB). To reuse a download that is already on the
machine, point `ART_HF_HOME` at that cache. Afterwards the download cache can be deleted.

Settings (environment, in the plist): `ART_PORT` 8097, `ART_HOST` 127.0.0.1, `ART_MODELS`,
`ART_IDLE_SECONDS`. Log: `~/ai-env/art/logs/server.log`. The address the router uses is
`cluster.art.url` in `config/cluster.properties`.
