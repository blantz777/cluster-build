#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Deploys several services in one go: one check-all for everything they're built from, then each
# deploy.sh with SKIP_CHECKS=1 in dependency order, each ending in its smoke test (and a rollback
# of that service if it fails). Stops at the first failure; services after it are not touched.
#
#   ./deploy-all.sh                         git-agent router spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz ingest-watcher
#   ./deploy-all.sh router spock            only these (still in that order)
#   SKIP_CHECKS=1 ./deploy-all.sh ...       no check-all
#
# Order: git-agent before the router (the router lists git-agent's tools only when it connects),
# the router before Spock (Spock reads repos through it). Redirect output to a file; never pipe it.
set -euo pipefail
cd "$(dirname "$0")"
GIT="$(cd .. && pwd)"
ORDER="git-agent router spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz ingest-watcher"

wanted=${*:-$ORDER}
for s in $wanted; do
  grep -qw -- "$s" <<<"$ORDER" || { echo "deploy-all.sh: unknown service '$s' (one of: $ORDER)" >&2; exit 2; }
done
services=""
for s in $ORDER; do grep -qw -- "$s" <<<"$wanted" && services+=" $s"; done

# check-all.sh names: the router's repo and the libraries each service is built from.
checks=""
for s in $services; do
  case $s in
    router) checks+=" mcp-api mcpclient frontend-protocols rag-common cloud-chat mcpsample ai-router" ;;
    *) checks+=" $s" ;;
  esac
done
start=$(date +%s)
if [[ "${SKIP_CHECKS:-0}" != 1 ]]; then
  echo "=== check-all:$checks"
  # shellcheck disable=SC2086
  ./check-all.sh $checks
fi

done_list=""
for s in $services; do
  dir=$s; [[ $s == router ]] && dir=Ai-router
  echo "=== deploy $s"
  if ! SKIP_CHECKS=1 "$GIT/$dir/deploy.sh"; then
    rest=${services#*" $s"}
    echo "=== deploy-all: $s FAILED (rolled back if it got as far as the smoke test)." >&2
    echo "    deployed before it:${done_list:- none}; not attempted:${rest:- none}" >&2
    exit 1
  fi
  done_list+=" $s"
done
echo "=== deploy-all: deployed$done_list in $(( $(date +%s) - start ))s"
