# Whisper server (speech to text on studio3)

`whisper-server.py` turns a recording into text on the GPU with
[mlx-whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) (Whisper medium), for
Recipe Helper's video and audio imports. It replaces the Whisper ASR webservice container that ran
in Docker Desktop on the M2 Max (cluster-build#93) and answers the same call, so only the address
changes: `POST /asr` with the recording as the form field `audio_file`, the transcript back as
plain text. `GET /health` says whether the model is loaded and whether a recording is being heard.

| File | What it is |
|---|---|
| `whisper-server.py` | The server (Python's own HTTP server, one recording at a time) |
| `test_whisper_server.py` | Tests of its pure parts; `ops/lint/lint.sh` runs them |
| `install.sh` | Installs or removes it on studio3, over ssh from defiant |
| `net.blantz.whisper.plist.template` | Its login agent |

```bash
ops/whisper/install.sh            # venv, model, ffmpeg, server, agent; safe to run again
ops/whisper/install.sh --remove   # stop it and remove the agent
ssh 10.0.1.245 'launchctl kickstart -k gui/$(id -u)/net.blantz.whisper'   # restart
ssh 10.0.1.245 'tail ~/ai-env/whisper/logs/server.log'
```

Everything is under `~/ai-env/whisper` on studio3: the venv, `models/whisper-medium-mlx` (1.5 GB),
`bin/ffmpeg`, `tmp` (an upload while it is heard) and `logs`.

## What it does with a recording

1. ffmpeg decodes it (any format, a video too) to 16 kHz sound.
2. The speech filter (Silero VAD, the one faster-whisper ships; the container's `vad_filter=true`)
   keeps only the spoken parts. A recording with no speech answers with empty text.
3. The model writes the transcript of what is left.

The filter is not optional in practice: given a minute of music alone, the model writes a page of
invented words (tried 2026-12-30; the container does the same with `vad_filter=false`). Singing
mostly doesn't count as speech either, here as in the container.

The model is loaded by the first recording and kept for 15 minutes (`WHISPER_IDLE`), then the
process ends and launchd starts an empty one, which gives its memory back: studio3 needs it for
songs and pictures.

## Measured (2026-12-30, a 3 min 36 s spoken recipe, model medium)

| Where and how | Time |
|---|---|
| This server on studio3 | 7.8 s (19 s the first time, loading) |
| The container on the M2 Max (Docker Desktop, CPU) | 54 to 56 s |
| The same container on defiant | 157 to 163 s |
| The same container on mini2 | 266 to 283 s |

The text is the same everywhere but for numbers written as digits. The server holds about 2 GB
with the model loaded (2.8 GB at its most). Asked without a pause while a song is made it takes 8
to 23 s and the song 81 s, not 59 s; beside a slide 8 to 35 s and the slide 63 s, not 45 s. The
router's turn-taking for songs and pictures (`MediaTurns`) doesn't know about transcripts, and at
this size it doesn't need to.

`whisper-large-v3-turbo` was tried and dropped: on the same recording it invented a sentence and
repeated it 15 times.
