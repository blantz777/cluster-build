#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Decides what a CI check of one push needs to build, from the files the push changed since the last
# commit CI passed for that repo. Used by ci-check.sh.
#   ci-scope.sh <repo> <repo-dir> <commit>
# Prints one line: "all" (the whole cluster), "none" (nothing that can affect a build changed), or
# the builds to give check-all.sh (each checks itself and what depends on it). With no earlier pass
# to compare with, or one the commit doesn't descend from (a rewritten branch, a pull request off an
# older master), the answer is the repo's usual check: "all" for build-logic and cluster-build, the
# repo itself for the others.
#   ci-scope.sh <repo> <repo-dir> <commit> --base
# prints that earlier passed commit instead (nothing when there's none to compare with); the
# mutation gate (ci-check.sh) mutates the classes changed since then.
set -euo pipefail

repo=${1:?usage: ci-scope.sh <repo> <repo-dir> <commit>}
dir=${2:?usage: ci-scope.sh <repo> <repo-dir> <commit>}
commit=${3:?usage: ci-scope.sh <repo> <repo-dir> <commit>}
mode=${4:-}
RESULTS=${CI_RESULTS:-$(dirname "$(cd "$dir/.." && pwd)")/results.log}

# The apps built with build-logic's conventions; the libraries and reranker don't use it.
APPS="mcpsample ai-router git-agent ingest-watcher spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz java-tips resume-tailor who-am-i job-finder java-runner code-quiz"
FRONTENDS="spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz who-am-i code-quiz"

usual() {
  case $repo in
    build-logic | cluster-build) echo all ;;
    *) echo "$repo" ;;
  esac
}

# The newest commit CI passed for this repo ("pass" or "pass (…)" in results.log).
last=$(awk -F'\t' -v r="$repo" '$2 == r && $4 ~ /^pass/ {c = $3} END {print c}' "$RESULTS" 2>/dev/null || true)
if [[ -z $last ]] || ! base=$(git -C "$dir" rev-parse -q --verify "$last^{commit}" 2>/dev/null) ||
  ! git -C "$dir" merge-base --is-ancestor "$base" "$commit" 2>/dev/null; then
  [[ $mode == --base ]] || usual
  exit 0
fi
if [[ $mode == --base ]]; then
  echo "$base"
  exit 0
fi
changed=$(git -C "$dir" diff --name-only "$base" "$commit")
if [[ -z $changed ]]; then
  echo none
  exit 0
fi

# Files no build reads: docs and notes in any repo, plus what cluster-build keeps beside the build.
DOCS='(^|/)[^/]*\.md$|^docs/|^documentation/|^\.forgejo/|^\.gitignore$|^\.ua/|^LICENSE|(^|/)\.DS_Store$'
# A service's deploy, restart and launch scripts and its launchd plists: used when deploying or
# running it, never by its build or tests.
SERVICE='^(deploy|restart|run)\.sh$|^deploy/|^scripts/'
CB_NOBUILD='^ops/|^hooks/|^config/|^install-hooks\.sh$|^deploy-all\.sh$|^changes\.sh$'
code=$(grep -Ev "$DOCS" <<<"$changed" | grep -Ev "$SERVICE" || true)
if [[ $repo == cluster-build ]]; then
  code=$(grep -Ev "$CB_NOBUILD" <<<"$code" || true)
fi
if [[ -z $code ]]; then
  echo none
  exit 0
fi

case $repo in
  cluster-build) echo all ;;
  build-logic)
    if ! grep -qv '^src/main/groovy/net\.blantz\.frontend-conventions\.gradle$' <<<"$code"; then
      echo "$FRONTENDS"
    else
      echo "$APPS"
    fi
    ;;
  *) echo "$repo" ;;
esac
