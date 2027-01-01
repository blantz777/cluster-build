#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Runs `check` (Spotless, PMD, tests, coverage) for the named builds and every build that depends
# on them, through the composite build in this directory. With no arguments, checks everything.
#   ./check-all.sh                 # whole cluster
#   ./check-all.sh mcpserver       # mcpserver + frontend-protocols, mcpsample, git-agent, ai-router
set -euo pipefail
cd "$(dirname "$0")"

dependents() {
  case "$1" in
    mcp-api)            echo mcp-api mcpclient mcpserver mcpsample ai-router git-agent forgejo-mcp ;;
    mcpclient)          echo mcpclient ai-router git-agent ;;
    mcpserver)          echo mcpserver mcpsample ai-router git-agent forgejo-mcp ;;
    frontend-protocols) echo frontend-protocols ai-router ;;
    rag-common)         echo rag-common ingest-watcher ai-router ;;
    cloud-chat)         echo cloud-chat mealie-helper music-maker trivia-quiz java-tips resume-tailor who-am-i ai-router ;;
    app-commons)        echo app-commons ai-router music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz java-tips resume-tailor who-am-i job-finder java-runner code-quiz spock git-agent ;;
    Ai-router|ai-router) echo ai-router ;;
    mcpsample|git-agent|ingest-watcher|spock|mealie-helper|music-maker|poster-maker|word-search|maze-maker|bible|spot-the-difference|trivia-quiz|java-tips|resume-tailor|who-am-i|job-finder|java-runner|code-quiz|forgejo-mcp) echo "$1" ;;
    reranker)           echo reranker ;;
    evals)              echo evals ;;
    *) echo "check-all.sh: unknown build '$1'" >&2; return 1 ;;
  esac
}

# reranker and evals are Python: pytest with the same 95% line + branch gate (their pyproject.toml).
PYTHON_BUILDS="reranker evals"
check_python() { (cd "../$1" && .venv/bin/python -m pytest -q); }

if [[ $# -eq 0 ]]; then
  for p in $PYTHON_BUILDS; do check_python "$p"; done
  exec ./gradlew --parallel checkAll
fi
all=""
for b in "$@"; do all+=" $(dependents "$b")" || exit 1; done
builds=$(echo $all | tr ' ' '\n' | sort -u)
for p in $PYTHON_BUILDS; do
  if grep -qx "$p" <<<"$builds"; then
    check_python "$p"
    builds=$(grep -vx "$p" <<<"$builds" || true)
  fi
done
[[ -n "$builds" ]] || exit 0
tasks=$(for b in $builds; do printf ':%s:check ' "$b"; done)
echo "check-all.sh: $tasks"
exec ./gradlew --parallel $tasks
