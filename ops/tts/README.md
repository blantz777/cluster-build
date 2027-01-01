# tts: text to speech for the router

[mlx-audio](https://github.com/Blaizzy/mlx-audio)'s OpenAI-style server on defiant, loopback only,
with Qwen3-TTS 1.7B Base (MLX, bf16). The router's `POST /v1/audio/speech`
(`speech/SpeechController`, `tts.properties`) is its one caller; Spock's 🔊 button on an answer
calls the router (cluster-build#19).

```
Spock (browser) ── POST <router>/v1/audio/speech {"input", "voice": "spock"}
   → router: adds the model and the voice's reference clip + transcript
   → mlx-audio 127.0.0.1:8095 /v1/audio/speech → WAV
```

Each voice is a reference clip and its transcript (`voices/`), so every answer sounds the same. The
model speaks about twice as fast as real time once loaded: a sentence in about 1.3 s, 15 s of
speech in about 7 s. Spock sends an answer a few sentences at a time (at most 400 characters; the
router accepts 1500) and plays each while the next is made. Answers are WAV: MP3 would need ffmpeg.

## Install (on defiant, in a login session)

```bash
cd ~/git/ai/cluster-build/ops/tts
./install.sh            # venv (~/ai-env/tts/.venv, uv), model, voices, agent, one warm-up request
./install.sh --remove   # stop it and remove the agent
```

It's a login agent (`~/Library/LaunchAgents/net.blantz.tts.plist`) running
`mlx_audio.server --host 127.0.0.1 --port 8095` with `HF_HUB_OFFLINE=1` (install.sh downloads the
model). Logs: `~/ai-env/tts/logs/server.log`. About 4.5 GB of unified memory once loaded.

```bash
launchctl kickstart -k gui/$(id -u)/net.blantz.tts      # restart (the first request then loads the model, ~10 s)
/usr/bin/curl -s http://127.0.0.1:8095/v1/models       # the dashboard's probe
```

## Notes

- Loopback only: mlx-audio's server has no auth, loads any model it's asked for, and reads a
  reference clip from any local path a request names. The router sends only configured voices.
- To change Spock's voice or add one, see `voices/README.md`, then add `tts.voices.<name>.*` to
  Ai-router's `tts.properties` (or the external `cluster.properties`).
- Tried and not chosen (2026-11-23): Kokoro-82M (`am_onyx`, `bm_george`, `am_adam`) and macOS
  `say` voices (the samples were deleted 2027-01-01).
