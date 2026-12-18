#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# The inside of a CI check in a VM (cluster-build#43): run by ci-vm.sh as the VM's build user,
# never on the Mac.
#   ci-vm-guest.sh <repo> <commit> <scope> <base or ""> <gate: 1 or 0>
# /mnt/shared/ai is CI's copy of the cluster, read-only, with <repo> at <commit> and the others on
# master. Each repo's .git is copied to the VM's disk and its files written from it, so the build
# starts from exactly what is committed and can write where it likes. Then, as ci-check.sh does on
# the Mac: cluster-build's ops tests (for cluster-build itself), check-all.sh for <scope>, and the
# mutation gate for the classes changed since <base>.
set -uo pipefail

# One function, called on the last line: bash has then read the whole file before anything runs,
# so an edit to this script on the Mac during a check can't change the check half-way.
main() {
  local repo commit scope base gate r d rc src SRC WORK
  repo=${1:?usage: ci-vm-guest.sh <repo> <commit> <scope> <base> <gate>}
  commit=${2:?usage: ci-vm-guest.sh <repo> <commit> <scope> <base> <gate>}
  scope=${3:?usage: ci-vm-guest.sh <repo> <commit> <scope> <base> <gate>}
  base=${4:-}
  [[ $base != - ]] || base= # ci-vm.sh sends "-" for none: tart exec drops an empty argument
  gate=${5:-0}
  SRC=${CI_VM_SRC:-/mnt/shared/ai}
  WORK=${CI_VM_WORK:-$HOME/ci/ai}
  # shellcheck disable=SC1091 # the image's profile: JAVA_HOME, PATH, the Gradle and npm caches
  [[ ! -f /etc/profile.d/git-agent-sandbox.sh ]] || . /etc/profile.d/git-agent-sandbox.sh
  export MUTATION_RUNS=${CI_VM_RUNS:-/mnt/shared/runs}
  # gate.py limits PIT's run with gtimeout, Homebrew's name for coreutils' timeout.
  mkdir -p "$HOME/bin"
  command -v gtimeout >/dev/null || ln -sf "$(command -v timeout)" "$HOME/bin/gtimeout"
  PATH=$HOME/bin:$PATH

  [[ $(uname -s) == Linux || -n ${CI_VM_ANYWHERE:-} ]] || {
    echo "ci-vm-guest: this runs inside the VM only" >&2
    exit 2
  }
  rm -rf "$WORK"
  mkdir -p "$WORK"
  for src in "$SRC"/*/; do
    r=$(basename "$src")
    [[ -d $src/.git ]] || continue
    mkdir "$WORK/$r"
    cp -a "$src/.git" "$WORK/$r/.git"
    git -C "$WORK/$r" reset -q --hard
  done
  d=$WORK/$repo
  if [[ $(git -C "$d" rev-parse HEAD) != "$commit" ]]; then
    echo "ci-vm-guest: $repo is at $(git -C "$d" rev-parse HEAD), not $commit" >&2
    exit 2
  fi

  rc=0
  if [[ $repo == cluster-build ]]; then
    LINT_PART=tests "$WORK/cluster-build/ops/lint/lint.sh" "$d" || rc=$?
  fi
  if [[ $rc -eq 0 && $scope != none ]]; then
    # reranker and evals test with a Python environment made on the Mac; the VM has none. A change
    # to one of them can't be checked here. A check of the whole cluster (a change to cluster-build's
    # build files) leaves the two out and says so: they are checked again on the Mac after the merge.
    if [[ $scope == all ]]; then
      echo "ci-vm-guest: reranker and evals are left out (their tests need the Mac's .venv)"
      (cd "$WORK/cluster-build" && ./gradlew --parallel checkAll) || rc=$?
    elif grep -qwE -- 'reranker|evals' <<<"$scope"; then
      echo "ci-vm-guest: $scope can't be checked in the VM (its tests need the Mac's .venv)."
      echo "  Read the change, then check it on the Mac: CI_TRUST=1 ops/ci/ci-check.sh $repo $commit"
      rc=1
    else
      # shellcheck disable=SC2086 # the scope is a list of builds
      "$WORK/cluster-build/check-all.sh" $scope || rc=$?
    fi
  fi
  if [[ $rc -eq 0 && $gate == 1 && $scope != none ]]; then
    if [[ -n $base ]]; then
      # The gate builds the repo on its own, which takes the libraries from Forgejo's registry on
      # the Mac. The VM has no credential for it and can't reach it: the libraries come from their
      # folders here instead, at master, as check-all.sh's composite build takes them.
      local lib
      MUTATION_GRADLE_ARGS=
      for lib in mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat app-commons; do
        [[ $lib == "$repo" || ! -d $WORK/$lib ]] || MUTATION_GRADLE_ARGS+=" --include-build ../$lib"
      done
      export MUTATION_GRADLE_ARGS
      python3 "$WORK/cluster-build/ops/mutation/gate.py" changed "$repo" "$d" "$base" "$commit" || rc=$?
    else
      echo "mutation gate $repo: skipped, nothing to compare $commit with"
    fi
  fi
  return "$rc"
}

main "$@"
