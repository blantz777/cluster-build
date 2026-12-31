#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Runs Renovate over the ai org (cluster-build#22) with config.js. launchd runs it hourly 10:05-13:05
# on Saturdays (net.blantz.renovate-weekly); by hand: run.sh [--dry-run] [ai/<repo> ...].
# Renovate 44.224.2 lives in ~/ai-env/renovate (install.sh), on the Node build-logic downloads.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ENV=$HOME/ai-env/renovate
NODE_DIR=$(ls -d "$HOME"/.gradle/nodejs/node-v26.* 2>/dev/null | sort -V | tail -1)
[ -n "$NODE_DIR" ] || { echo "no Node 26 in ~/.gradle/nodejs (build a frontend once)" >&2; exit 1; }
export PATH="$NODE_DIR/bin:$PATH"
TOKEN_FILE=$HOME/.config/renovate/token
[ -r "$TOKEN_FILE" ] || { echo "missing $TOKEN_FILE (the renovate account's token)" >&2; exit 1; }
RENOVATE_TOKEN=$(cat "$TOKEN_FILE")
export RENOVATE_TOKEN
export RENOVATE_CONFIG_FILE="$HERE/config.js"
export LOG_LEVEL=${LOG_LEVEL:-info}
args=()
if [ "${1:-}" = "--dry-run" ]; then
  args+=(--dry-run=full)
  shift
fi
mkdir -p "$ENV/logs"
log="$ENV/logs/$(date +%Y%m%d-%H%M).log"
status=0
"$ENV/node_modules/.bin/renovate" ${args[@]+"${args[@]}"} "$@" > "$log" 2>&1 || status=$?
ls -1t "$ENV"/logs/*.log | tail -n +50 | xargs rm -f
echo "$(date '+%F %H:%M') rc=$status ${args[*]-} $* log=$log" >> "$ENV/results.log"
exit $status
