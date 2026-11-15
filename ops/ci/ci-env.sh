#!/bin/bash
# Sourced by ci-check.sh and ci-deploy.sh: the build environment the runner's launchd setup lacks,
# and the CI copy of the cluster in $CI_ROOT with every repo on origin/master except $repo, which
# goes to $commit. Never the live ~/git/ai checkouts. Expects $repo, $commit, $CI_ROOT, $SERVER, $REPOS.

# The runner's launchd environment has neither SDKMAN's JDK nor nvm's Node; set both here.
export JAVA_HOME=$HOME/.sdkman/candidates/java/current
export PATH=$JAVA_HOME/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
export NVM_DIR=$HOME/.nvm
# shellcheck disable=SC1091
set +u; . "$NVM_DIR/nvm.sh" --no-use; nvm use --silent default; set -u
# No Gradle daemon: a daemon started from this environment must not serve the user's own builds.
export GRADLE_OPTS="-Dorg.gradle.daemon=false ${GRADLE_OPTS:-}"
export GIT_TERMINAL_PROMPT=0

echo "$(basename "$0" .sh): $repo @ $commit (java $(java -version 2>&1 | head -1 | cut -d'"' -f2), node $(node --version))"
mkdir -p "$CI_ROOT"
for r in $REPOS; do
  d=$CI_ROOT/$r
  [[ -d $d/.git ]] || git clone -q "$SERVER/$r.git" "$d"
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

