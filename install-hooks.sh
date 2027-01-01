#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs the hooks into every repo of the cluster: post-commit (asks the router to re-index its
# code search) and pre-push (since 2026-12-03: scans the pushed commits for secrets with gitleaks,
# ops/secrets/scan.sh). The build checks run in CI on every push (ops/ci/README.md), not in a hook;
# to check before pushing, run ./check-all.sh <repo>.
set -euo pipefail
cd "$(dirname "$0")"
for r in mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat app-commons mcpsample Ai-router git-agent ingest-watcher reranker spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz java-tips resume-tailor who-am-i job-finder java-runner code-quiz forgejo-mcp build-logic cluster-build evals; do
  d=../$r/.git/hooks
  if [[ -d $d ]]; then
    install -m 755 hooks/post-commit "$d/post-commit"
    install -m 755 hooks/pre-push "$d/pre-push"
    echo "installed post-commit and pre-push in $r"
  else
    echo "skipped $r (not a git repo yet)"
  fi
done
