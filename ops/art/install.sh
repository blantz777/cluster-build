#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs the art server (mflux on MLX: Z-Image Turbo for slides, Qwen-Image 2512 for covers,
# FLUX.2 klein 4B for posters painted from a photo) as
# the login agent net.blantz.art on the 36 GB Studio (studio3; the 64 GB Studio until
# cluster-build#93). Run it on defiant: it works over ssh. The
# router's /v1/images/art is the server's one caller. See README.md.
#
#   ./install.sh                 # venv, saved models, agent
#   ./install.sh --remove        # stop it and remove the agent (the venv and models stay)
#   ./install.sh --remove-local  # the same for the agent that ran on defiant until 2026-12-13
#
# ART_HOST (10.0.1.245) and ART_PORT (8097) say where; they match cluster.art.url. ART_IDLE (86400)
# is how many idle seconds the server keeps its model: a day on studio3, which has no chat model
# to give the memory to (the router has it unloaded when a song begins); 300 on a machine shared
# with chat models. The saved models
# (10 GB and 26 GB) are copied from ~/ai-env/art/models on this machine when they are here; else
# they are made on the host from the Hugging Face weights (33 GB and 58 GB, downloaded once).
set -euo pipefail

LABEL=net.blantz.art
HOST=${ART_HOST:-10.0.1.245}
PORT=${ART_PORT:-8097}
IDLE=${ART_IDLE:-86400}
# The mflux release this was set up and tested with (2026-12-11).
MFLUX=0.24.0
HERE="$(cd "$(dirname "$0")" && pwd)"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10 $HOST"
# Saved model folder, mflux model, bits.
MODELS="z-image-turbo-q8:z-image-turbo:8 qwen-image-2512-q4:qwen-image:4 flux2-klein-4b-q8:flux2-klein-4b:8"

if [ "${1:-}" = "--remove" ]; then
  $SSH "launchctl bootout gui/\$(id -u)/$LABEL 2>/dev/null || true; rm -f ~/Library/LaunchAgents/$LABEL.plist"
  echo "removed $LABEL on $HOST"
  exit 0
fi
if [ "${1:-}" = "--remove-local" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
  echo "removed $LABEL on this machine (~/ai-env/art stays: its models are what a later install copies)"
  exit 0
fi

$SSH "bash -s" <<REMOTE
set -euo pipefail
export PATH="\$HOME/.local/bin:\$PATH"
command -v uv >/dev/null || { echo "needs uv in ~/.local/bin on $HOST (copy it from defiant: rsync -aL \$(command -v uv) $HOST:.local/bin/uv)" >&2; exit 1; }
ROOT="\$HOME/ai-env/art"
mkdir -p "\$ROOT/logs" "\$ROOT/models" "\$HOME/Library/LaunchAgents"
[ -x "\$ROOT/venv/bin/python" ] || uv venv -q --python 3.12 "\$ROOT/venv"
uv pip install -q --python "\$ROOT/venv/bin/python" "mflux==$MFLUX"
REMOTE

# This machine's copy of the models stays out of Time Machine: defiant backs up to the NAS, and a
# backup of new model weights stalls its disks, so Grafana there fails its health check
# (cluster-build#41). The models can be made again from the Hugging Face weights.
if [ -d "$HOME/ai-env/art/models" ]; then
  case "$(tmutil isexcluded "$HOME/ai-env/art/models")" in
    "[Excluded]"*) ;;
    *) tmutil addexclusion "$HOME/ai-env/art/models" && echo "excluded ~/ai-env/art/models from Time Machine" ;;
  esac
fi

for entry in $MODELS; do
  folder=${entry%%:*}
  rest=${entry#*:}
  if $SSH "test -d ai-env/art/models/$folder"; then
    continue
  elif [ -d "$HOME/ai-env/art/models/$folder" ]; then
    echo "copying $folder to $HOST"
    rsync -a "$HOME/ai-env/art/models/$folder/" "$HOST:ai-env/art/models/$folder.partial/"
    $SSH "mv ai-env/art/models/$folder.partial ai-env/art/models/$folder"
  else
    echo "saving ${rest%%:*} at ${rest##*:} bits on $HOST (downloads it first)"
    $SSH "cd ai-env/art && HF_HOME=\$PWD/hf venv/bin/mflux-save --model ${rest%%:*} -q ${rest##*:} --path models/$folder.partial >/dev/null && mv models/$folder.partial models/$folder"
  fi
done

REMOTE_HOME=$($SSH 'echo $HOME')
rsync -a "$HERE/art-server.py" "$HOST:ai-env/art/art-server.py"
sed -e "s|{{PORT}}|$PORT|g" -e "s|{{IDLE}}|$IDLE|g" -e "s|{{HOME}}|$REMOTE_HOME|g" "$HERE/$LABEL.plist.template" \
  | $SSH "cat > ~/Library/LaunchAgents/$LABEL.plist"
$SSH "launchctl bootout gui/\$(id -u)/$LABEL 2>/dev/null || true; sleep 1; launchctl bootstrap gui/\$(id -u) ~/Library/LaunchAgents/$LABEL.plist"

for _ in $(seq 1 30); do
  if /usr/bin/curl -s -m 2 "http://$HOST:$PORT/health" >/dev/null; then
    echo "$LABEL: art server on $HOST:$PORT (a model is loaded by the first picture)"
    exit 0
  fi
  sleep 1
done
echo "$LABEL started but http://$HOST:$PORT/health doesn't answer; see ~/ai-env/art/logs/server.log on $HOST" >&2
exit 1
