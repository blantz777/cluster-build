#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Sourced by ci-check.sh and ci-deploy.sh: the build environment the runner's launchd setup lacks,
# and the CI copy of the cluster in $CI_ROOT with every repo on origin/master except $repo, which
# goes to $commit. Never the live ~/git/ai checkouts. Expects $repo, $commit, $CI_ROOT, $SERVER, $REPOS.
# shellcheck disable=SC2154 # repo and commit come from the script that sources this one

# The runner's launchd environment has no SDKMAN JDK; set it here. Node needs no setup: Spock's,
# mealie-helper's and music-maker's builds download a pinned Node (build-logic's net.blantz.frontend-conventions).
export JAVA_HOME=$HOME/.sdkman/candidates/java/current
export PATH=$JAVA_HOME/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
# No Gradle daemon: a daemon started from this environment must not serve the user's own builds.
export GRADLE_OPTS="-Dorg.gradle.daemon=false ${GRADLE_OPTS:-}"
export GIT_TERMINAL_PROMPT=0

echo "$(basename "$0" .sh): $repo @ $commit (java $(java -version 2>&1 | head -1 | cut -d'"' -f2))"
mkdir -p "$CI_ROOT"
for r in $REPOS; do
  d=$CI_ROOT/$r
  # forgejo-mcp is in the blantz organization (meant for use outside the cluster), not in ai.
  server=$SERVER
  [[ $r == forgejo-mcp ]] && server=${SERVER%/ai}/blantz
  [[ -d $d/.git ]] || git clone -q "$server/$r.git" "$d"
  git -C "$d" fetch -q --prune origin '+refs/heads/*:refs/remotes/origin/*' \
    '+refs/pull/*/head:refs/remotes/origin/pull/*'
  if [[ $r == "$repo" ]]; then
    git -C "$d" checkout -q --force --detach "$commit"
  else
    git -C "$d" checkout -q --force --detach origin/master
  fi
  # Untracked files go; ignored ones (build/, node_modules/, .gradle/) stay, so Gradle and npm reuse them.
  git -C "$d" clean -q -fd
  echo "  $r $(git -C "$d" log -1 --format='%h %s' | cut -c1-70)"
done

