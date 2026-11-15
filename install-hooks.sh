#!/bin/bash
# Installs the post-commit hook into every repo of the cluster (hooks/post-commit: asks the router
# to re-index its code search). There is no pre-push hook any more (removed 2026-11-15): every push
# runs check-all.sh in CI (ops/ci/README.md); to check before pushing, run ./check-all.sh <repo>.
set -euo pipefail
cd "$(dirname "$0")"
for r in mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat mcpsample Ai-router git-agent ingest-watcher reranker spock mealie-helper; do
  d=../$r/.git/hooks
  if [[ -d $d ]]; then
    install -m 755 hooks/post-commit "$d/post-commit"
    rm -f "$d/pre-push"
    echo "installed post-commit in $r"
  else
    echo "skipped $r (not a git repo yet)"
  fi
done
