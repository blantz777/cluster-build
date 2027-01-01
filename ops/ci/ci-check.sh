#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Forgejo Actions check for one cluster repo, run by the runner on defiant (see README.md here).
#   ci-check.sh <repo> <commit>
# Keeps its own copy of every cluster repo in $CI_ROOT (never the live ~/git/ai checkouts, whose
# build/libs jars the services run from): fetches all of them, puts every repo on origin/master
# except <repo>, which goes to <commit>, and runs cluster-build's check-all.sh for <repo> (that
# repo plus everything depending on it, as the pre-push hook did). build-logic and cluster-build
# check the whole cluster.
# A commit that isn't on master (a pull request's head, a branch) has its code run in a throwaway
# VM, not on this Mac (cluster-build#43, ci-vm.sh). CI_TRUST=1 checks it here all the same: for a
# run by hand, after reading the change.
set -euo pipefail

repo=${1:?usage: ci-check.sh <repo> <commit>}
commit=${2:?usage: ci-check.sh <repo> <commit>}
CI_ROOT=${CI_ROOT:-$HOME/ai-env/ci/ai}
# shellcheck disable=SC2034 # used by ci-env.sh, which this script sources
SERVER=${CI_GIT_SERVER:-ssh://git@synology.blantz.net:2222/ai}
REPOS="mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat app-commons mcpsample Ai-router
git-agent ingest-watcher reranker spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz java-tips resume-tailor who-am-i job-finder java-runner code-quiz forgejo-mcp build-logic cluster-build evals"

if ! grep -qw -- "$repo" <<<"$REPOS"; then
  echo "ci-check.sh: '$repo' is not a cluster repo" >&2
  exit 2
fi

# shellcheck source=ci-env.sh
. "$(dirname "$0")/ci-env.sh"

# reranker's tests need its virtualenv (torch etc.); share the live one rather than a second copy.
# The same for evals (pytest only).
for py in reranker evals; do
  [[ ! -d $CI_ROOT/$py || -e $CI_ROOT/$py/.venv ]] || ln -s "$HOME/git/ai/$py/.venv" "$CI_ROOT/$py/.venv"
done

# Each result is also appended to $CI_ROOT/../results.log (time, repo, commit, exit code, seconds),
# so it can be read on defiant without signing in to Forgejo.
# Only what the push can affect (ci-scope.sh): nothing for docs, notes and CI scripts; the apps for
# build-logic's app conventions, Spock, mealie-helper, music-maker, poster-maker, word-search, maze-maker, bible, spot-the-difference and trivia-quiz for its frontend conventions; the repo and
# its dependents otherwise; the whole cluster for cluster-build's build files.
scope=$("$(dirname "$0")/ci-scope.sh" "$repo" "$CI_ROOT/$repo" "$commit")
echo "ci-check: scope: $scope"
start=$(date +%s)
# The check's output is also saved as $CI_ROOT/../logs/<repo>-<commit>.log (kept 7 days), where
# git-agent reads a failed pull request check to repair it (its PullScanner, git-agent.pulls.ci-logs).
logs="$CI_ROOT/../logs"
mkdir -p "$logs"
find "$logs" -name '*.log' -mtime +7 -delete 2>/dev/null || true
# What this push adds: the commits since the one CI last passed for the repo, else since where it
# left master, else just this commit. The secrets scan and the mutation gate look at that range.
d=$CI_ROOT/$repo
base=$("$(dirname "$0")/ci-scope.sh" "$repo" "$d" "$commit" --base || true)
if [[ -z $base ]]; then
  base=$(git -C "$d" merge-base "$commit" origin/master 2>/dev/null || true)
  [[ $base != $(git -C "$d" rev-parse "$commit") ]] || base=$(git -C "$d" rev-parse -q --verify "$commit^" || true)
fi
range=$([[ -n $base ]] && echo "$base..$commit" || echo "$commit -1")

# Where the commit's code may run (cluster-build#43). On master it is the owner's push or a pull
# request the owner merged, and it runs here as before. Anything else was written by whoever opened
# the pull request or pushed the branch (git-agent's models, Renovate's new dependency versions):
# its tests, build scripts and ops tests run in a VM that has none of this Mac's credentials and
# can't reach the LAN. The answer comes from the fetched repo, not from what the workflow passed.
here=$(cd "$(dirname "$0")" && pwd)
if [[ ${CI_TRUST:-} == 1 ]] || git -C "$d" merge-base --is-ancestor "$commit" origin/master 2>/dev/null; then
  where=host
  tools=$CI_ROOT/cluster-build/ops
else
  where=vm
  # The scan and the static lint only read the commit; they run here, with this checkout's
  # scripts rather than the ones a pull request to cluster-build brings.
  tools=$here/..
  export LINT_PART=static
fi
echo "ci-check: $commit runs $([[ $where == vm ]] && echo "in a VM (not on master)" || echo "on this Mac")"

set +e
# The secrets scan (cluster-build/ops/secrets/scan.sh, gitleaks) runs for every push, docs included;
# a secret fails the check before anything is built or published. The pre-push hook runs it too.
"$tools/secrets/scan.sh" "$d" "$range" 2>&1 | tee "$logs/$repo-$commit.log"
rc=${PIPESTATUS[0]}
# The script lint (cluster-build/ops/lint/lint.sh: ShellCheck, ruff, and in cluster-build the ops
# tests) runs for every push too: no build reads those scripts, so ci-scope.sh's "none" doesn't skip it.
if [[ $rc -eq 0 ]]; then
  "$tools/lint/lint.sh" "$d" 2>&1 | tee -a "$logs/$repo-$commit.log"
  rc=${PIPESTATUS[0]}
fi
JVM="mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat app-commons mcpsample Ai-router git-agent
ingest-watcher spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz java-tips resume-tailor who-am-i job-finder java-runner code-quiz forgejo-mcp"
if [[ $rc -eq 0 && $where == vm ]]; then
  # The VM runs what executes the commit: cluster-build's ops tests, check-all.sh and the mutation
  # gate. Nothing to run for a change no build reads, except in cluster-build (its ops tests).
  if [[ $scope != none || $repo == cluster-build ]]; then
    "$here/ci-vm.sh" "$repo" "$commit" "$scope" "$base" \
      "$(grep -qw -- "$repo" <<<"$JVM" && echo 1 || echo 0)" 2>&1 | tee -a "$logs/$repo-$commit.log"
    rc=${PIPESTATUS[0]}
  fi
elif [[ $rc -eq 0 ]]; then
  case $scope in
    none) true ;;
    all) "$CI_ROOT/cluster-build/check-all.sh" ;;
    *) # shellcheck disable=SC2086
      "$CI_ROOT/cluster-build/check-all.sh" $scope ;;
  esac 2>&1 | tee -a "$logs/$repo-$commit.log"
  rc=${PIPESTATUS[0]}
else
  scope=failed # so the result below says FAIL, not "no build change"
fi

# The mutation gate (cluster-build/ops/mutation/gate.py, cluster-build#35): after a passing check of
# a JVM repo, PIT mutates the main classes the push changed (in the range above) and their score must reach the repo's target, or be
# no lower than in the latest weekly full run. A failure fails the check, so nothing is published.
if [[ $rc -eq 0 && $scope != none && $where == host ]] && grep -qw -- "$repo" <<<"$JVM"; then
  if [[ -n $base ]]; then
    python3 "$CI_ROOT/cluster-build/ops/mutation/gate.py" changed "$repo" "$d" "$base" "$commit" 2>&1 |
      tee -a "$logs/$repo-$commit.log"
    rc=${PIPESTATUS[0]}
  else
    echo "mutation gate $repo: skipped, nothing to compare $commit with" | tee -a "$logs/$repo-$commit.log"
  fi
fi
if [[ $scope == none ]]; then
  result="pass (no build change)"
else
  result=$([[ $rc -eq 0 ]] && echo pass || echo "FAIL rc=$rc")
fi
printf '%s\t%s\t%s\t%s\t%ss\n' "$(date '+%F %T')" "$repo" "${commit:0:7}" "$result" \
  "$(($(date +%s) - start))" >> "$CI_ROOT/../results.log"
# Ai-router#1 phase E: ci_check_{last_timestamp_seconds,total}{repo,outcome} and
# ci_check_duration_seconds{repo} for node exporter's textfile collector (never fails the check).
outcome=$([[ $scope == none ]] && echo skipped || { [[ $rc -eq 0 ]] && echo pass || echo fail; })
python3 "$(dirname "$0")/../monitoring/textfile_event.py" ci_check "repo=$repo" "$outcome" \
  "$(($(date +%s) - start))" || true
[[ $scope == none ]] && exit 0 # nothing built: nothing to publish, no .ua to refresh

# A library that passed on master is published as its snapshot to the ai organization's Maven
# registry on Forgejo, where standalone builds (git-agent's build checks, other machines) get it.
# Credentials: forgejoMavenUser / forgejoMavenToken in ~/.gradle/gradle.properties (the runner
# runs as the same user). Pull requests and other branches are checked, never published.
LIBRARIES="mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat app-commons"
# A release commit (a version without -SNAPSHOT) is not published here: that version goes to Maven
# Central once, signed, when its tag is pushed (ops/release), and a registry refuses it a second time.
if [[ $rc -eq 0 ]] && grep -qw -- "$repo" <<<"$LIBRARIES" &&
  grep -Eq "^version[[:space:]]*=[[:space:]]*'[^']*-SNAPSHOT'" "$CI_ROOT/$repo/build.gradle" &&
  [[ $(git -C "$CI_ROOT/$repo" rev-parse HEAD) == $(git -C "$CI_ROOT/$repo" rev-parse origin/master) ]]; then
  echo "ci-check: publishing $repo to the Forgejo Maven registry"
  (cd "$CI_ROOT/cluster-build" &&
    ./gradlew --console=plain -q ":$repo:publishAllPublicationsToForgejoRepository")
  rc=$?
  printf '%s\t%s\t%s\t%s\n' "$(date '+%F %T')" "$repo" "${commit:0:7}" \
    "$([[ $rc -eq 0 ]] && echo published || echo "PUBLISH FAILED rc=$rc")" >> "$CI_ROOT/../results.log"
fi

# An app that runs as a container (docs/Container_Hosts_Plan.md, cluster-build#56) and passed on
# master gets its image built by Jib and pushed to the ai organization's container registry on
# Forgejo, tagged with the commit and `latest` (build-logic's app conventions, "Container image").
# Same credentials as Maven. Nothing is deployed: ops/container-deploy.sh does that, by hand. A
# push to build-logic or cluster-build builds no image; the app's own next push does.
IMAGES="spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz resume-tailor java-tips who-am-i job-finder code-quiz"
if [[ $rc -eq 0 ]] && grep -qw -- "$repo" <<<"$IMAGES" &&
  [[ $(git -C "$CI_ROOT/$repo" rev-parse HEAD) == $(git -C "$CI_ROOT/$repo" rev-parse origin/master) ]]; then
  echo "ci-check: building and pushing $repo's image" | tee -a "$logs/$repo-$commit.log"
  (cd "$CI_ROOT/cluster-build" && ./gradlew --console=plain -q ":$repo:jib") 2>&1 |
    tee -a "$logs/$repo-$commit.log"
  rc=${PIPESTATUS[0]}
  printf '%s\t%s\t%s\t%s\n' "$(date '+%F %T')" "$repo" "${commit:0:7}" \
    "$([[ $rc -eq 0 ]] && echo "image pushed" || echo "IMAGE FAILED rc=$rc")" >> "$CI_ROOT/../results.log"
fi

# After a green push to master, queue the repo's understand-anything knowledge graph refresh for the
# .ua worker (ua-worker.sh, launchd net.blantz.ua-worker), which runs Claude Code headless outside the
# runner, so later checks and deploys don't wait for it. Its result is a later .ua line here.
if [[ $rc -eq 0 ]] &&
  [[ $(git -C "$CI_ROOT/$repo" rev-parse HEAD) == $(git -C "$CI_ROOT/$repo" rev-parse origin/master) ]]; then
  mkdir -p "$CI_ROOT/../ua-queue.d" && touch "$CI_ROOT/../ua-queue.d/$repo"
  printf '%s\t%s\t%s\t%s\n' "$(date '+%F %T')" "$repo" "${commit:0:7}" ".ua queued" \
    >> "$CI_ROOT/../results.log"
fi
exit $rc
