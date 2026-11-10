#!/bin/bash
# Runs `check` (Spotless, PMD, tests, coverage) for the named builds and every build that depends
# on them, through the composite build in this directory. With no arguments, checks everything.
#   ./check-all.sh                 # whole cluster
#   ./check-all.sh mcpserver       # mcpserver + frontend-protocols, mcpsample, git-agent, ai-router
set -euo pipefail
cd "$(dirname "$0")"

dependents() {
  case "$1" in
    mcp-api)            echo mcp-api mcpclient mcpserver mcpsample ai-router git-agent ;;
    mcpclient)          echo mcpclient ai-router ;;
    mcpserver)          echo mcpserver mcpsample ai-router git-agent ;;
    frontend-protocols) echo frontend-protocols ai-router ;;
    rag-common)         echo rag-common ingest-watcher ai-router ;;
    cloud-chat)         echo cloud-chat mealie-helper ai-router ;;
    Ai-router|ai-router) echo ai-router ;;
    mcpsample|git-agent|ingest-watcher|spock|mealie-helper) echo "$1" ;;
    reranker)           echo reranker ;;
    *) echo "check-all.sh: unknown build '$1'" >&2; return 1 ;;
  esac
}

# reranker is Python: pytest with the same 95% line + branch gate (see reranker/pyproject.toml).
check_reranker() { (cd ../reranker && .venv/bin/python -m pytest -q); }

if [[ $# -eq 0 ]]; then
  check_reranker
  exec ./gradlew --parallel checkAll
fi
all=""
for b in "$@"; do all+=" $(dependents "$b")" || exit 1; done
builds=$(echo $all | tr ' ' '\n' | sort -u)
if grep -qx reranker <<<"$builds"; then
  check_reranker
  builds=$(grep -vx reranker <<<"$builds" || true)
  [[ -n "$builds" ]] || exit 0
fi
tasks=$(for b in $builds; do printf ':%s:check ' "$b"; done)
echo "check-all.sh: $tasks"
exec ./gradlew --parallel $tasks
