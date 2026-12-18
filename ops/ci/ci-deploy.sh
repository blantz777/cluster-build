#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Forgejo Actions deploy of one service, started by hand from the repo's Actions tab ("Run workflow"
# on the deploy workflow), run by the runner on defiant (see README.md here).
#   ci-deploy.sh <repo> <commit> <deploy|rollback|list> <force: true|false>
# deploy: puts the CI copy of the cluster ($CI_ROOT) on <commit> for <repo> and origin/master for the
# rest, then runs that copy's <repo>/deploy.sh: check-all, build, and cluster-build/ops/activate.sh
# (release, restart, smoke test, rollback on failure). Never the live ~/git/ai checkouts.
# rollback / list: <repo>/deploy.sh --rollback / --list.
# Deploying or rolling back the router or git-agent is refused while git-agent has a tool run in
# flight (a restart would end it), unless force is true.
set -euo pipefail

repo=${1:?usage: ci-deploy.sh <repo> <commit> <deploy|rollback|list> <force>}
commit=${2:?usage: ci-deploy.sh <repo> <commit> <deploy|rollback|list> <force>}
action=${3:-deploy}
force=${4:-false}
CI_ROOT=${CI_ROOT:-$HOME/ai-env/ci/ai}
# shellcheck disable=SC2034 # used by ci-env.sh, which this script sources
SERVER=${CI_GIT_SERVER:-ssh://git@synology.blantz.net:2222/ai}
# shellcheck disable=SC2034 # used by ci-env.sh, which this script sources
REPOS="mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat app-commons mcpsample Ai-router
git-agent ingest-watcher reranker spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz build-logic cluster-build"

case $repo in
  Ai-router | git-agent | spock | mealie-helper | music-maker | poster-maker | word-search | maze-maker | bible | spot-the-difference | trivia-quiz | ingest-watcher) ;;
  *) echo "ci-deploy.sh: '$repo' has no deploy" >&2; exit 2 ;;
esac
case $action in
  deploy) flag="" ;;
  rollback) flag="--rollback" ;;
  list) flag="--list" ;;
  *) echo "ci-deploy.sh: action must be deploy, rollback or list, not '$action'" >&2; exit 2 ;;
esac

# A restart of the router or git-agent ends any git-agent tool run (create_app takes over an hour).
if [[ $action != list && $force != true && ($repo == Ai-router || $repo == git-agent) ]]; then
  running=$(/usr/bin/curl -s --max-time 10 http://localhost:8082/api/status |
    python3 -c 'import json,sys
try:
    runs = json.load(sys.stdin)["runs"]["inFlight"]
    print("; ".join("#%s %s (since %s)" % (r["id"], r["tool"], r["started"]) for r in runs))
except Exception:
    print("")') || running=""
  if [[ -n $running ]]; then
    echo "ci-deploy.sh: git-agent is running $running; not restarting $repo." >&2
    echo "Run the workflow again when it's done, or with force to restart anyway." >&2
    exit 1
  fi
fi

# shellcheck source=ci-env.sh
. "$(dirname "$0")/ci-env.sh"

# A deploy re-runs the repo's checks (deploy.sh), unless CI already passed this very commit.
if [[ $action == deploy ]] && awk -F'\t' -v r="$repo" -v c="${commit:0:7}" \
  '$2 == r && $3 == c && $4 ~ /^pass/ {f = 1} END {exit !f}' "$CI_ROOT/../results.log" 2>/dev/null; then
  echo "ci-deploy.sh: CI already passed $repo at ${commit:0:7}; deploying without re-running the checks"
  export SKIP_CHECKS=1
fi

start=$(date +%s)
set +e
# shellcheck disable=SC2086
"$CI_ROOT/$repo/deploy.sh" $flag
rc=$?
printf '%s\t%s\t%s\t%s\t%ss\n' "$(date '+%F %T')" "$repo" "${commit:0:7}" \
  "$([[ $rc -eq 0 ]] && echo "$action ok" || echo "$action FAILED rc=$rc")" "$(($(date +%s) - start))" \
  >> "$CI_ROOT/../results.log"
exit $rc
