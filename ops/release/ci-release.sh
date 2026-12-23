#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Publishes one library's tagged release to Maven Central (cluster-build#88). Run by the runner on
# defiant when a v<version> tag is pushed (each library's .forgejo/workflows/release.yml, a copy of
# release.yml here); by hand: ci-release.sh <library> <tag>.
#
# It publishes from its own clone (~/ai-env/ci/release/<library>), never a live checkout:
#   1. release.py verify: the tag matches the build's version, which is no snapshot; the commit is
#      on master and CI passed it; every net.blantz dependency is a release that is on Central;
#      the version is above the last release and not on Central yet.
#   2. The public API against the last release (skills/api-compat): a break needs a new major
#      version.
#   3. ./gradlew check publishToMavenCentral, the library on its own, signed.
#   4. Waits for the Central Portal's verdict on the upload; a failed validation fails the job.
#   5. release.py announce: the release notes on the GitHub mirror, once the version is on Central.
# The upload stops in the Central Portal as a deployment to look at and publish by hand
# (https://central.sonatype.com/publishing/deployments); CENTRAL_AUTO=1 publishes it at once.
# Nothing on Central can be changed or removed afterwards.
#
# Secrets, one file each in ~/.config/ai-secrets (0600, never in a repo; README.md here):
#   central.username, central.password   the Central Portal user token
#   central.signing-key                  the armored private key (gpg --export-secret-keys --armor)
#   central.signing-key-password         only if the key has a passphrase
# Output also goes to ~/ai-env/ci/logs/release-<library>-<tag>.log and a line to results.log.
set -euo pipefail

repo=${1:?usage: ci-release.sh <library> <tag>}
tag=${2:?usage: ci-release.sh <library> <tag>}
here=$(cd "$(dirname "$0")" && pwd)
ROOT=${RELEASE_ROOT:-$HOME/ai-env/ci/release}
CI_ROOT=${CI_ROOT:-$HOME/ai-env/ci/ai}
SERVER=${CI_GIT_SERVER:-ssh://git@synology.blantz.net:2222/ai}
SECRETS=${RELEASE_SECRETS:-$HOME/.config/ai-secrets}
logs=$HOME/ai-env/ci/logs
results=${CI_RESULTS:-$HOME/ai-env/ci/results.log}
mkdir -p "$ROOT" "$logs"
log=$logs/release-$repo-$tag.log

export JAVA_HOME=$HOME/.sdkman/candidates/java/current
export PATH=$JAVA_HOME/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
export GRADLE_OPTS="-Dorg.gradle.daemon=false ${GRADLE_OPTS:-}"
export GIT_TERMINAL_PROMPT=0

release() {
  if [[ ! $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "ci-release: '$tag' is not a release tag (v1.2.3)"
    return 2
  fi
  local d=$ROOT/$repo
  [[ -d $d/.git ]] || git clone -q "$SERVER/$repo.git" "$d"
  git -C "$d" fetch -q --prune --tags --force origin '+refs/heads/*:refs/remotes/origin/*'
  git -C "$d" checkout -q --force --detach "$tag"
  git -C "$d" clean -q -fdx -e .gradle
  echo "ci-release: $repo $tag is $(git -C "$d" log -1 --format='%h %s')"

  python3 "$here/release.py" verify "$d" "$tag" || return 1

  # A break in the public API since the last release is allowed only with a new major version.
  local previous
  previous=$(git -C "$d" describe --tags --abbrev=0 --match 'v[0-9]*' "$tag^" 2>/dev/null || true)
  if [[ -n $previous && ${previous%%.*} == "${tag%%.*}" ]]; then
    # apicheck.py compares through the composite build, so it works in CI's copy of the cluster
    # with this library put on the tag (the next check puts every repo back where it belongs).
    echo "ci-release: public API against $previous"
    git -C "$CI_ROOT/$repo" fetch -q --tags --force origin
    git -C "$CI_ROOT/$repo" checkout -q --force --detach "$tag"
    AI_WORKSPACE=$CI_ROOT python3 "$here/../../skills/api-compat/scripts/apicheck.py" "$repo" \
      --base "$previous" --gate --all-callers || {
      echo "ci-release: the public API broke since $previous: that needs a new major version"
      return 1
    }
  fi

  local f
  for f in central.username central.password central.signing-key; do
    if [[ ! -s $SECRETS/$f ]]; then
      echo "ci-release: $SECRETS/$f is missing (see ops/release/README.md)"
      return 1
    fi
  done
  ORG_GRADLE_PROJECT_mavenCentralUsername=$(<"$SECRETS/central.username")
  ORG_GRADLE_PROJECT_mavenCentralPassword=$(<"$SECRETS/central.password")
  ORG_GRADLE_PROJECT_signingInMemoryKey=$(<"$SECRETS/central.signing-key")
  export ORG_GRADLE_PROJECT_mavenCentralUsername ORG_GRADLE_PROJECT_mavenCentralPassword
  export ORG_GRADLE_PROJECT_signingInMemoryKey
  if [[ -s $SECRETS/central.signing-key-password ]]; then
    ORG_GRADLE_PROJECT_signingInMemoryKeyPassword=$(<"$SECRETS/central.signing-key-password")
    export ORG_GRADLE_PROJECT_signingInMemoryKeyPassword
  fi
  local task=publishToMavenCentral
  [[ ${CENTRAL_AUTO:-0} == 1 ]] && task=publishAndReleaseToMavenCentral
  echo "ci-release: ./gradlew check $task"
  (cd "$d" && ./gradlew --console=plain check "$task") | tee "$ROOT/$repo.gradle.out"
  # An upload is only worth something once the Portal has validated it: a signature it can't
  # check (a key no keyserver has yet) fails there, after the build has ended well.
  local id
  id=$(sed -n 's/.*deployment id: \([0-9a-f-]*\).*/\1/p' "$ROOT/$repo.gradle.out" | tail -1)
  if [[ -z $id ]]; then
    echo "ci-release: the build named no deployment id"
    return 1
  fi
  python3 "$here/release.py" deployment "$id" || return 1
  # The notes go on the GitHub mirror once the version is on Central: at once with CENTRAL_AUTO=1,
  # otherwise after Publish is pressed, by `release.py announce` (by hand, or the weekly watch).
  python3 "$here/release.py" announce || true
}

start=$(date +%s)
rc=0
release 2>&1 | tee "$log" || rc=${PIPESTATUS[0]}
if [[ $rc -eq 0 ]]; then
  what=$([[ ${CENTRAL_AUTO:-0} == 1 ]] && echo "released $tag" || echo "uploaded $tag (publish it in the Central Portal)")
else
  what="RELEASE FAILED $tag rc=$rc"
fi
commit=$(git -C "$ROOT/$repo" rev-parse --short=7 HEAD 2>/dev/null || echo "-------")
printf '%s\t%s\t%s\t%s\t%ss\n' "$(date '+%F %T')" "$repo" "$commit" "$what" "$(($(date +%s) - start))" >> "$results"
echo "ci-release: $repo $what"
exit "$rc"
