#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Brings the understand-anything Claude Code plugin on this host to the version pinned in
# understand-anything.version, builds it, and checks one of its scripts runs (cluster-build#25).
#   ops/ci/install-ua-plugin.sh          (ua-update.sh runs it when the pinned version isn't ready)
#
# `claude plugin update` installs a new version's source only, without its node_modules or the
# core's packages/core/dist, and the plugin's scripts can't run until both are there (found
# 2026-11-25, updating 2.9.4 to 2.9.8). The build uses the newest Node 22 from nvm: corepack's
# pnpm fails under Node 26. Renovate proposes bumps of the pin (ops/renovate/config.js); merging
# one is the update.
# Exit 0: the pinned version is installed, built and runs; 1: it isn't (the reason on stderr).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
want=$(tr -d '[:space:]' <"$HERE/understand-anything.version")
CACHE=$HOME/.claude/plugins/cache/understand-anything/understand-anything
CLAUDE=${CLAUDE_BIN:-/opt/homebrew/bin/claude}
dir=$CACHE/$want
say() { echo "install-ua-plugin: $*"; }

if [[ ! -d $dir ]]; then
  say "$want isn't installed; updating the plugin"
  "$CLAUDE" plugin marketplace update understand-anything
  "$CLAUDE" plugin update understand-anything@understand-anything
  if [[ ! -d $dir ]]; then
    have=$(ls "$CACHE" 2>/dev/null | sort -V | tail -1)
    echo "install-ua-plugin: the marketplace gave ${have:-nothing}, not the pinned $want" >&2
    exit 1
  fi
fi

if [[ ! -f $dir/packages/core/dist/index.js || ! -d $dir/node_modules ]]; then
  node22=$(ls -d "$HOME"/.nvm/versions/node/v22.*/bin 2>/dev/null | sort -V | tail -1)
  [[ -n $node22 ]] || { echo "install-ua-plugin: no Node 22 under ~/.nvm" >&2; exit 1; }
  say "building $want with $("$node22/node" --version)"
  (cd "$dir" && PATH="$node22:$PATH" pnpm install --frozen-lockfile >/dev/null &&
    PATH="$node22:$PATH" pnpm --filter @understand-anything/core build >/dev/null)
fi

# The scripts run on the Node ua-update.sh uses (Gradle's newest): check one does.
node_bin=$(ls -d "$HOME"/.gradle/nodejs/node-v*/bin 2>/dev/null | sort -V | tail -1)
[[ -n $node_bin ]] || { echo "install-ua-plugin: no Node under ~/.gradle/nodejs" >&2; exit 1; }
tmp=$(mktemp -d)
trap 'rm -rf "${tmp:?}"' EXIT
printf 'export function add(a: number, b: number): number {\n  return a + b;\n}\n' >"$tmp/check.ts"
printf '{"projectRoot":"%s","batchFiles":[{"path":"check.ts","language":"typescript","sizeLines":3,"fileCategory":"code"}],"batchImportData":{}}' \
  "$tmp" >"$tmp/in.json"
"$node_bin/node" "$dir/skills/understand/extract-structure.mjs" "$tmp/in.json" "$tmp/out.json" >/dev/null
if ! grep -q '"add"' "$tmp/out.json"; then
  echo "install-ua-plugin: $want is built but its structure extraction found nothing" >&2
  exit 1
fi
say "understand-anything $want ready ($dir)"
