#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs the Whisper server (whisper-server.py: mlx-whisper on the GPU, with faster-whisper's
# speech filter in front) on studio3 as the login agent net.blantz.whisper (cluster-build#93).
# Run it from defiant; it works over ssh, like ops/art/install.sh.
#   ./install.sh            # venv, model, ffmpeg, the server and its agent; safe to run again
#   ./install.sh --remove   # stop it and remove the agent (the venv and the model stay)
#
# WHISPER_HOST (10.0.1.245) and WHISPER_PORT (9000) say where; they match cluster.whisper.url.
# WHISPER_IDLE (900) is how many idle seconds the server keeps its model (about 3 GB).
set -euo pipefail

LABEL=net.blantz.whisper
HOST=${WHISPER_HOST:-10.0.1.245}
PORT=${WHISPER_PORT:-9000}
IDLE=${WHISPER_IDLE:-900}
# The releases this was set up and tested with (2026-12-30).
MLX_WHISPER=0.4.3
FASTER_WHISPER=1.2.1
# The model: Whisper medium, as the container it replaces ran (ASR_MODEL=medium).
REPO=mlx-community/whisper-medium-mlx
FOLDER=whisper-medium-mlx
HERE="$(cd "$(dirname "$0")" && pwd)"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10 $HOST"

if [ "${1:-}" = "--remove" ]; then
  $SSH "launchctl bootout gui/\$(id -u)/$LABEL 2>/dev/null || true; rm -f ~/Library/LaunchAgents/$LABEL.plist"
  echo "removed $LABEL on $HOST"
  exit 0
fi

# The venv, the model (downloaded once; the agent runs with HF_HUB_OFFLINE=1) and an ffmpeg to
# decode recordings (the Studio has no ffmpeg of its own; imageio-ffmpeg ships a static binary).
$SSH "bash -s" <<REMOTE
set -euo pipefail
export PATH="\$HOME/.local/bin:\$PATH"
command -v uv >/dev/null || { echo "needs uv in ~/.local/bin on $HOST (copy it from defiant: rsync -aL \$(command -v uv) $HOST:.local/bin/uv)" >&2; exit 1; }
ROOT="\$HOME/ai-env/whisper"
mkdir -p "\$ROOT/logs" "\$ROOT/models" "\$ROOT/bin" "\$ROOT/tmp" "\$HOME/Library/LaunchAgents"
[ -x "\$ROOT/venv/bin/python" ] || uv venv -q --python 3.12 "\$ROOT/venv"
uv pip install -q --python "\$ROOT/venv/bin/python" "mlx-whisper==$MLX_WHISPER" "faster-whisper==$FASTER_WHISPER" imageio-ffmpeg
if [ ! -f "\$ROOT/models/$FOLDER/config.json" ]; then
  echo "downloading $REPO"
  "\$ROOT/venv/bin/python" -c 'import sys; from huggingface_hub import snapshot_download; snapshot_download(sys.argv[1], local_dir=sys.argv[2])' "$REPO" "\$ROOT/models/$FOLDER.partial" >/dev/null
  mv "\$ROOT/models/$FOLDER.partial" "\$ROOT/models/$FOLDER"
fi
ln -sf "\$("\$ROOT/venv/bin/python" -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')" "\$ROOT/bin/ffmpeg"
"\$ROOT/bin/ffmpeg" -version | head -1
REMOTE

REMOTE_HOME=$($SSH 'echo $HOME')
rsync -a "$HERE/whisper-server.py" "$HOST:ai-env/whisper/whisper-server.py"
sed -e "s|{{PORT}}|$PORT|g" -e "s|{{IDLE}}|$IDLE|g" -e "s|{{FOLDER}}|$FOLDER|g" -e "s|{{HOME}}|$REMOTE_HOME|g" "$HERE/$LABEL.plist.template" \
  | $SSH "cat > ~/Library/LaunchAgents/$LABEL.plist"
$SSH "launchctl bootout gui/\$(id -u)/$LABEL 2>/dev/null || true; sleep 1; launchctl bootstrap gui/\$(id -u) ~/Library/LaunchAgents/$LABEL.plist"

for _ in $(seq 1 30); do
  if /usr/bin/curl -s -m 2 "http://$HOST:$PORT/health" >/dev/null; then
    echo "$LABEL: Whisper server on $HOST:$PORT (the model is loaded by the first recording)"
    exit 0
  fi
  sleep 1
done
echo "$LABEL started but http://$HOST:$PORT/health doesn't answer; see ~/ai-env/whisper/logs/server.log on $HOST" >&2
exit 1
