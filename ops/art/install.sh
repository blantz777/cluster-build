#!/bin/bash
# Installs the art server (mflux on MLX: Z-Image Turbo for slides, Qwen-Image 2512 for covers) as
# the login agent com.lantz.art on defiant. Run it on defiant. The router's /v1/images/art is the
# server's one caller. See README.md.
#
#   ./install.sh            # venv, saved models, agent
#   ./install.sh --remove   # stop it and remove the agent (the venv and models stay)
#
# ART_PORT (8097) matches cluster.art.url. The saved models are made from the Hugging Face weights
# (33 GB and 58 GB, downloaded once into ART_HF_HOME, ~/ai-env/art/hf); point ART_HF_HOME at a
# cache that already holds them to skip the download.
set -euo pipefail

LABEL=com.lantz.art
PORT=${ART_PORT:-8097}
# The mflux release this was set up and tested with (2026-12-11).
MFLUX=0.24.0
ROOT="$HOME/ai-env/art"
HERE="$(cd "$(dirname "$0")" && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

if [ "${1:-}" = "--remove" ]; then
  launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi

command -v uv >/dev/null || { echo "needs uv on the PATH" >&2; exit 1; }
mkdir -p "$ROOT/logs" "$ROOT/models" "$HOME/Library/LaunchAgents"
[ -x "$ROOT/venv/bin/python" ] || uv venv -q --python 3.12 "$ROOT/venv"
uv pip install -q --python "$ROOT/venv/bin/python" "mflux==$MFLUX"

# save <mflux model> <bits> <folder>: a quantized copy the server loads in seconds.
save() {
  [ -d "$ROOT/models/$3" ] && return 0
  echo "saving $1 at $2 bits (downloads it first unless ART_HF_HOME holds it)"
  HF_HOME="${ART_HF_HOME:-$ROOT/hf}" "$ROOT/venv/bin/mflux-save" --model "$1" -q "$2" \
    --path "$ROOT/models/$3.partial" >/dev/null
  mv "$ROOT/models/$3.partial" "$ROOT/models/$3"
}
save z-image-turbo 8 z-image-turbo-q8
save qwen-image 4 qwen-image-2512-q4

cp "$HERE/art-server.py" "$ROOT/art-server.py"
sed -e "s|{{PORT}}|$PORT|g" -e "s|{{HOME}}|$HOME|g" "$HERE/$LABEL.plist.template" > "$PLIST"
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
sleep 1
launchctl bootstrap "$DOMAIN" "$PLIST"

for _ in $(seq 1 30); do
  if /usr/bin/curl -s -m 2 "http://127.0.0.1:$PORT/health" >/dev/null; then
    echo "$LABEL: art server on 127.0.0.1:$PORT (a model is loaded by the first picture)"
    exit 0
  fi
  sleep 1
done
echo "$LABEL started but http://127.0.0.1:$PORT/health doesn't answer; see $ROOT/logs/server.log" >&2
exit 1
