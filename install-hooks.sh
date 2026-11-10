#!/bin/bash
# Installs the hooks into every repo of the cluster: pre-push (hooks/pre-push, runs check-all.sh)
# and post-commit (hooks/post-commit, asks the router to re-index its code search).
set -euo pipefail
cd "$(dirname "$0")"
for r in mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat mcpsample Ai-router git-agent ingest-watcher reranker spock mealie-helper; do
  d=../$r/.git/hooks
  if [[ -d $d ]]; then
    install -m 755 hooks/pre-push "$d/pre-push"
    install -m 755 hooks/post-commit "$d/post-commit"
    echo "installed pre-push and post-commit in $r"
  else
    echo "skipped $r (not a git repo yet)"
  fi
done
