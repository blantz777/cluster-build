#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs the text-to-speech server (mlx-audio) as the login agent net.blantz.tts on defiant, on
# loopback: the router, on the same host, is its only caller (cluster-build#19). See README.md.
#
#   ./install.sh            # venv, model, voices, agent; then one warm-up request
#   ./install.sh --remove   # stop it and remove the agent (the venv and model stay)
set -euo pipefail

LABEL=net.blantz.tts
PORT=${TTS_PORT:-8095}
MODEL=mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$HOME/ai-env/tts"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

if [ "${1:-}" = "--remove" ]; then
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi

command -v uv >/dev/null || { echo "needs uv (brew install uv)" >&2; exit 1; }
mkdir -p "$ROOT/logs" "$ROOT/voices" "$HOME/Library/LaunchAgents"
[ -x "$ROOT/.venv/bin/python" ] || uv venv -q -p 3.12 "$ROOT/.venv"
uv pip install -q -p "$ROOT/.venv" -r "$HERE/requirements.txt"
# The model, once; the agent runs with HF_HUB_OFFLINE=1.
"$ROOT/.venv/bin/hf" download -q "$MODEL" >/dev/null 2>&1
cp "$HERE"/voices/*.wav "$HERE"/voices/*.txt "$ROOT/voices/"

sed -e "s|{{PORT}}|$PORT|" -e "s|{{HOME}}|$HOME|g" "$HERE/$LABEL.plist.template" > "$PLIST"
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"

for _ in $(seq 1 60); do
  /usr/bin/curl -s -m 2 "http://127.0.0.1:$PORT/v1/models" >/dev/null && break
  sleep 0.5
done
# A first request loads the model, so the first real answer doesn't wait for it.
BODY=$(printf '{"model":"%s","input":"Ready.","ref_audio":"%s","ref_text":"%s","lang_code":"en","response_format":"wav"}' \
  "$MODEL" "$ROOT/voices/spock.wav" "$(tr -d '\n' < "$ROOT/voices/spock.txt")")
if /usr/bin/curl -sf -m 180 -o /dev/null -H 'Content-Type: application/json' -d "$BODY" \
  "http://127.0.0.1:$PORT/v1/audio/speech"; then
  echo "$LABEL: mlx-audio on 127.0.0.1:$PORT, $MODEL loaded"
else
  echo "$LABEL started but the warm-up request failed; see $ROOT/logs/server.log" >&2
  exit 1
fi
