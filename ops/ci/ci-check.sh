#!/bin/bash
# Forgejo Actions check for one cluster repo, run by the runner on defiant (see README.md here).
#   ci-check.sh <repo> <commit>
# Keeps its own copy of every cluster repo in $CI_ROOT (never the live ~/git/ai checkouts, whose
# build/libs jars the services run from): fetches all of them, puts every repo on origin/master
# except <repo>, which goes to <commit>, and runs cluster-build's check-all.sh for <repo> (that
# repo plus everything depending on it, as the pre-push hook did). build-logic and cluster-build
# check the whole cluster.
set -euo pipefail

repo=${1:?usage: ci-check.sh <repo> <commit>}
commit=${2:?usage: ci-check.sh <repo> <commit>}
CI_ROOT=${CI_ROOT:-$HOME/ai-env/ci/ai}
SERVER=${CI_GIT_SERVER:-ssh://git@synology.blantz.net:2222/ai}
REPOS="mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat mcpsample Ai-router
git-agent ingest-watcher reranker spock mealie-helper build-logic cluster-build"

if ! grep -qw -- "$repo" <<<"$REPOS"; then
  echo "ci-check.sh: '$repo' is not a cluster repo" >&2
  exit 2
fi

# shellcheck source=ci-env.sh
. "$(dirname "$0")/ci-env.sh"

# reranker's tests need its virtualenv (torch etc.); share the live one rather than a second copy.
[[ -e $CI_ROOT/reranker/.venv ]] || ln -s "$HOME/git/ai/reranker/.venv" "$CI_ROOT/reranker/.venv"

# Each result is also appended to $CI_ROOT/../results.log (time, repo, commit, exit code, seconds),
# so it can be read on defiant without signing in to Forgejo.
start=$(date +%s)
set +e
case $repo in
  build-logic | cluster-build) "$CI_ROOT/cluster-build/check-all.sh" ;;
  *) "$CI_ROOT/cluster-build/check-all.sh" "$repo" ;;
esac
rc=$?
printf '%s\t%s\t%s\t%s\t%ss\n' "$(date '+%F %T')" "$repo" "${commit:0:7}" \
  "$([[ $rc -eq 0 ]] && echo pass || echo "FAIL rc=$rc")" "$(($(date +%s) - start))" \
  >> "$CI_ROOT/../results.log"

# A library that passed on master is published as its snapshot to the ai organization's Maven
# registry on Forgejo, where standalone builds (git-agent's build checks, other machines) get it.
# Credentials: forgejoMavenUser / forgejoMavenToken in ~/.gradle/gradle.properties (the runner
# runs as the same user). Pull requests and other branches are checked, never published.
LIBRARIES="mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat"
if [[ $rc -eq 0 ]] && grep -qw -- "$repo" <<<"$LIBRARIES" &&
  [[ $(git -C "$CI_ROOT/$repo" rev-parse HEAD) == $(git -C "$CI_ROOT/$repo" rev-parse origin/master) ]]; then
  echo "ci-check: publishing $repo to the Forgejo Maven registry"
  (cd "$CI_ROOT/cluster-build" &&
    ./gradlew --console=plain -q ":$repo:publishAllPublicationsToForgejoRepository")
  rc=$?
  printf '%s\t%s\t%s\t%s\n' "$(date '+%F %T')" "$repo" "${commit:0:7}" \
    "$([[ $rc -eq 0 ]] && echo published || echo "PUBLISH FAILED rc=$rc")" >> "$CI_ROOT/../results.log"
fi

# After a green push to master, refresh the repo's understand-anything knowledge graph with Claude
# Code headless (ua-update.sh); a failure is logged but doesn't fail the check.
if [[ $rc -eq 0 ]] &&
  [[ $(git -C "$CI_ROOT/$repo" rev-parse HEAD) == $(git -C "$CI_ROOT/$repo" rev-parse origin/master) ]]; then
  ua_start=$(date +%s)
  "$(dirname "$0")/ua-update.sh" "$repo"
  case $? in 0) ua=".ua ok" ;; 3) ua=".ua skipped" ;; 4) ua=".ua needs /understand --full" ;; *) ua=".ua FAILED" ;; esac
  printf '%s\t%s\t%s\t%s\t%ss\n' "$(date '+%F %T')" "$repo" "${commit:0:7}" "$ua" \
    "$(($(date +%s) - ua_start))" >> "$CI_ROOT/../results.log"
fi
exit $rc
