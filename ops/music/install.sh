#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs the music server (ACE-Step 1.5's REST API, MLX) as the login agent net.blantz.music on
# the 36 GB Studio (studio3; the 64 GB Studio until cluster-build#93). Run it on defiant: it works
# over ssh. The router's /v1/audio/music is the server's one caller. See README.md.
#
#   ./install.sh            # checkout, venv, models, ffmpeg, agent
#   ./install.sh --remove   # stop it and remove the agent (the checkout, venv and models stay)
#
# MUSIC_HOST (10.0.1.245) and MUSIC_PORT (8096) say where; they match cluster.music.url.
# MUSIC_CONTROL_PORT (8196) is music-server.py's own port; it matches cluster.music.control-url.
set -euo pipefail

LABEL=net.blantz.music
HOST=${MUSIC_HOST:-10.0.1.245}
PORT=${MUSIC_PORT:-8096}
CONTROL_PORT=${MUSIC_CONTROL_PORT:-8196}
# The ACE-Step commit this was set up and tested with (2026-12-04).
REPO=https://github.com/ace-step/ACE-Step-1.5.git
COMMIT=ca1e85fe9430179831e6bc6be790c332190a3866
# The 2B sft model, rendered in 50 steps (the router's music.inference-steps), since 2026-12-28;
# the 8-step turbo model (acestep-v15-turbo) before.
DIT=acestep-v15-sft
LM=acestep-5Hz-lm-1.7B
HERE="$(cd "$(dirname "$0")" && pwd)"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10 $HOST"

if [ "${1:-}" = "--remove" ]; then
  $SSH "launchctl bootout gui/\$(id -u)/$LABEL 2>/dev/null || true; rm -f ~/Library/LaunchAgents/$LABEL.plist"
  echo "removed $LABEL on $HOST"
  exit 0
fi

# The checkout, the venv, the models (once; the agent runs with HF_HUB_OFFLINE=1: the main download
# holds the 2B turbo model, the 1.7B planner, the text encoder and the VAE; the sft model is asked
# for by name) and an ffmpeg for MP3
# (the Studio has no Homebrew; imageio-ffmpeg ships a static binary).
$SSH "bash -s" <<REMOTE
set -euo pipefail
export PATH="\$HOME/.local/bin:\$PATH"
command -v uv >/dev/null || { echo "needs uv in ~/.local/bin on $HOST (copy it from defiant: rsync -aL \$(command -v uv) $HOST:.local/bin/uv)" >&2; exit 1; }
ROOT="\$HOME/ai-env/music"
SRC="\$ROOT/ACE-Step-1.5"
mkdir -p "\$ROOT/logs" "\$ROOT/tmp" "\$ROOT/bin" "\$HOME/Library/LaunchAgents"
[ -d "\$SRC/.git" ] || git clone -q "$REPO" "\$SRC"
git -C "\$SRC" fetch -q origin "$COMMIT"
git -C "\$SRC" checkout -q "$COMMIT"
(cd "\$SRC" && uv sync -q)
[ -d "\$SRC/checkpoints/vae" ] && [ -d "\$SRC/checkpoints/$LM" ] || (cd "\$SRC" && uv run --no-sync acestep-download >/dev/null)
[ -d "\$SRC/checkpoints/$DIT" ] || (cd "\$SRC" && uv run --no-sync acestep-download --model "$DIT" >/dev/null)
if [ ! -x "\$ROOT/bin/ffmpeg" ]; then
  uv venv -q --python "\$SRC/.venv/bin/python" "\$ROOT/ffmpeg-venv"
  uv pip install -q --python "\$ROOT/ffmpeg-venv/bin/python" imageio-ffmpeg
  ln -sf "\$("\$ROOT/ffmpeg-venv/bin/python" -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')" "\$ROOT/bin/ffmpeg"
fi
"\$ROOT/bin/ffmpeg" -version | head -1
REMOTE

REMOTE_HOME=$($SSH 'echo $HOME')
rsync -a "$HERE/music-server.py" "$HOST:ai-env/music/music-server.py"
sed -e "s|{{PORT}}|$PORT|g" -e "s|{{CONTROL_PORT}}|$CONTROL_PORT|g" -e "s|{{HOME}}|$REMOTE_HOME|g" -e "s|{{DIT}}|$DIT|" -e "s|{{LM}}|$LM|" \
  "$HERE/$LABEL.plist.template" | $SSH "cat > ~/Library/LaunchAgents/$LABEL.plist"
$SSH "launchctl bootout gui/\$(id -u)/$LABEL 2>/dev/null || true; sleep 1; launchctl bootstrap gui/\$(id -u) ~/Library/LaunchAgents/$LABEL.plist"

for _ in $(seq 1 150); do
  if /usr/bin/curl -s -m 2 "http://$HOST:$PORT/health" >/dev/null; then
    echo "$LABEL: ACE-Step on $HOST:$PORT, $DIT + $LM (loaded by the first song)"
    exit 0
  fi
  sleep 1
done
echo "$LABEL started but http://$HOST:$PORT/health doesn't answer; see ~/ai-env/music/logs/server.log on $HOST" >&2
exit 1
