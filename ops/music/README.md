# music: the music server for Music Maker

[ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5)'s REST API server on the 64 GB Studio
(10.0.1.246), on MLX. It turns style tags and lyrics into a sung song (MP3). The router's
`POST /v1/audio/music` (Ai-router, `music/`) is its one caller; Music Maker calls the router.

```
music-maker :8085 ── POST /v1/audio/music ──► router :8080
   router: unload the Studio's coder model (Ollama, keep_alive 0, ~3 s)
   router ── POST /release_task {prompt (style tags), lyrics, audio_duration, bpm?} ──► Studio :8096
          → poll POST /query_result {task_id_list} until status 1
          → GET /v1/audio?path=…  → MP3 → back to music-maker
   Studio: eight idle minutes later, or when the router asks (POST :8196/unload, a chat waits for
           the coder model), music-server.py restarts ACE-Step, which frees its memory
   router: /health reports no models → load the coder model again (~3 s)
```

A song is made in two phases: a small language model (the "5Hz LM") plans it (tempo, key, a
sketch of the audio), then a diffusion transformer (the "DiT") renders the audio.

ACE-Step is its own server with its own loader: Ollama can't load or unload its models, and its
API has no unload. Ending the process is the only way to free the memory, which is what
`music-server.py` (the program the agent runs) does: it starts `acestep-api`, watches `/health`
and `/v1/stats`, and restarts it once the models are loaded and no job has been queued or running
for `MUSIC_IDLE_SECONDS` (480), or at once when asked on its own port (`MUSIC_CONTROL_PORT`, 8196:
`POST /unload` answers `{"unloaded": true}` once the server is stopped, `{"unloaded": false}` with
nothing loaded, 409 while a song is made or waits).

Why the models are kept for eight minutes (cluster-build#92, from `server.log`, 2026-12-04 to
12-25): a fresh server answers `/health` 4 to 8 s after it starts (28 starts; 15 s once), so a
restart costs a song little. Loading the models for the first song costs 23 to 43 s (27 loads, 65
and 74 s twice): the DiT about 7 s, the planner's tokenizer about 13 s. With a two-minute idle time
every song after a short pause paid that. The router asks for the memory when a chat waits for the
coder model, so keeping the models costs the chats a few seconds, not the idle time. Keep
`MUSIC_IDLE_SECONDS` under the router's `music.release-after` (10 min), after which the router
loads the coder model again whatever the music server holds.

## Install (from defiant; it works over ssh)

```bash
cd ~/git/ai/cluster-build/ops/music
./install.sh            # checkout at a pinned commit, venv (uv), models, ffmpeg, agent
./install.sh --remove   # stop it and remove the agent
```

It's a login agent on the Studio (`~/Library/LaunchAgents/net.blantz.music.plist`) running
`music-server.py --host 0.0.0.0 --port 8096` with the checkout's Python, from
`~/ai-env/music/ACE-Step-1.5`, with `HF_HUB_OFFLINE=1`. Needs `uv` in the Studio's `~/.local/bin`
(it has no Homebrew). Models are in the checkout's `checkpoints/` (about 10 GB for the set in use;
the XL model and 4B planner are there too, 36 GB in all, unused). MP3 export needs ffmpeg, which
comes from the `imageio-ffmpeg` package (`~/ai-env/music/bin/ffmpeg`). Logs:
`~/ai-env/music/logs/server.log`; finished audio: `~/ai-env/music/tmp/api_audio`.

```bash
/usr/bin/curl -s http://10.0.1.246:8096/health     # models_initialized says whether they are loaded
/usr/bin/curl -s -X POST http://10.0.1.246:8196/unload   # give the memory back now (409 while busy)
ssh 10.0.1.246 'launchctl kickstart -k gui/$(id -u)/net.blantz.music'    # restart now
```

## On studio3 (36 GB, since cluster-build#93)

Measured 2026-12-30 on studio3 (10.0.1.245, M4 Max, 36 GB), requests sent straight to it, nothing
else working: a 60 s song with the sft model takes 52 to 58 s (58 to 71 s with the model load).
The server holds 23 to 25 GB and **38 GB for a few seconds near the end of every song**, which
pushes 7 to 12 GB into swap each time. So nothing fits beside a song there: the router has songs
and pictures take turns (`media.take-turns`, Ai-router `documentation/reference/media.md`) and
unloads no chat model. The tables below are the 64 GB Studio's.

## Memory and speed (measured 2026-12-04 on the Studio, a 60 s song)

The Studio's Ollama keeps two models loaded: the planner's (26 GB) and the coder's (17.8 GB).

| Music set | Ollama models loaded | First song (with model load) | Next song | Notes |
|---|---|---|---|---|
| 2B turbo + 1.7B planner | both | 114 s | 74 s | swap went from 0.5 to 23.5 GB |
| 2B turbo + 1.7B planner | planner's only | 63.5 s | 60 s | free memory stayed above half; the set-up in use until 2026-12-28 |
| XL turbo (4B) + 4B planner | planner's only | 176 s | 99 s | the music server peaked near 71 GB; 34 GB of swap |

The music server holds about 23 GB while a song is made with the 2B set, far more than the
weights' size on disk. Unloading or loading the coder model takes 3 to 4 s. The XL set doesn't fit
on this machine even with one chat model out.

## The model in use: 2B sft (since 2026-12-28)

ACE-Step's renderer comes as turbo (8 steps) and sft (50 steps, more detail). The Studio runs the
2B sft model with the 1.7B planner; the router asks for the 50 steps (`music.inference-steps`; the
server's own default is 8, too few for sft). Measured on defiant on 2026-12-28, three 75 s songs,
same seed: rendering took about 27 s with sft against 4 s with turbo, so a song took 54 to 55 s
against 36 to 46 s. XL sft took about 95 s to render and 129 to 137 s a song. To go back to turbo,
set `DIT=acestep-v15-turbo` here and `music.inference-steps=0` in the router.

## Notes

- No auth: like Ollama, the server trusts the LAN. `/v1/audio` only serves files under its own
  audio directory.
- `install.sh` pins the ACE-Step commit it was tested with; to update, change `COMMIT` and rerun.
- The API has more than the router uses: reference audio (style transfer), repainting part of a
  song, covers. See `docs/en/API.md` in the checkout.
