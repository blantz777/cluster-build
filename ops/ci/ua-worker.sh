#!/bin/bash
# Works through the .ua refresh queue, outside the CI runner, so checks and deploys never wait for
# Claude. ci-check.sh appends a repo name to $QUEUE after a green push to master; launchd
# (com.lantz.ua-worker: on a change to the queue, and every 5 minutes) runs this. One worker at a
# time (a lock directory); each repo is refreshed once per pass, however often it was queued.
# Each repo has its own copy here ($UA_ROOT/<repo>, on origin/master), never CI's copy, which the
# next check may be switching commits in. The result goes to ~/ai-env/ci/results.log like the
# checks' lines: .ua ok / skipped / needs /understand --full / FAILED.
set -uo pipefail

CI_DIR=${CI_DIR:-$HOME/ai-env/ci}
QUEUE=${UA_QUEUE:-$CI_DIR/ua-queue}
UA_ROOT=${UA_ROOT:-$CI_DIR/ua}
LOCK=$CI_DIR/ua-worker.lock
SERVER=${CI_GIT_SERVER:-ssh://git@synology.blantz.net:2222/ai}
UPDATE=${UA_UPDATE:-$(cd "$(dirname "$0")" && pwd)/ua-update.sh}

export PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
export GIT_TERMINAL_PROMPT=0

mkdir -p "$CI_DIR" "$UA_ROOT"
if ! mkdir "$LOCK" 2>/dev/null; then
  # Another pass is running; it takes whatever is queued when it loops round.
  exit 0
fi
trap 'rmdir "$LOCK"' EXIT

while [[ -s $QUEUE ]]; do
  # Take the queue as it is now; anything queued meanwhile waits for the next loop.
  mv "$QUEUE" "$QUEUE.taking"
  repos=$(awk 'NF && !seen[$1]++ {print $1}' "$QUEUE.taking")
  rm -f "$QUEUE.taking"
  for repo in $repos; do
    d=$UA_ROOT/$repo
    if [[ ! -d $d/.git ]] && ! git clone -q "$SERVER/$repo.git" "$d"; then
      echo "ua-worker: can't clone $repo" >&2
      continue
    fi
    git -C "$d" fetch -q --prune origin '+refs/heads/*:refs/remotes/origin/*' &&
      git -C "$d" checkout -q --force --detach origin/master &&
      git -C "$d" clean -q -fd || { echo "ua-worker: can't update $repo" >&2; continue; }
    commit=$(git -C "$d" rev-parse --short HEAD)
    start=$(date +%s)
    CI_ROOT=$UA_ROOT "$UPDATE" "$repo"
    case $? in 0) ua=".ua ok" ;; 3) ua=".ua skipped" ;; 4) ua=".ua needs /understand --full" ;; *) ua=".ua FAILED" ;; esac
    printf '%s\t%s\t%s\t%s\t%ss\n' "$(date '+%F %T')" "$repo" "$commit" "$ua" \
      "$(($(date +%s) - start))" >> "$CI_DIR/results.log"
  done
done
