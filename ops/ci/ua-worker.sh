#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Works through the .ua refresh queue, outside the CI runner, so checks and deploys never wait for
# Claude. The queue is a directory, $QUEUE: ci-check.sh creates (touches) a file named after the repo
# after a green push to master. launchd (net.blantz.ua-worker, QueueDirectories) starts this while the
# directory isn't empty, and every 5 minutes as a fallback.
#
# No request is lost: the worker removes a repo's file *before* refreshing it, so a push during the
# refresh creates it again and the repo is refreshed once more on the next loop; a repo queued several
# times while waiting is one file, refreshed once. A refresh that fails is logged (.ua FAILED); the
# next push queues it again. A refresh Claude Code refused at its usage limit (.ua waiting) is tried
# again without a push: the repo's file goes to $LATER, and a later start of this worker (every 5
# minutes) moves it back to the queue once it is $RETRY_MINUTES old. One worker at a time: a lock directory holding the worker's pid; a lock
# whose process is gone (a crash, a reboot) is taken over.
#
# Each repo has its own copy here ($UA_ROOT/<repo>, on origin/master), never CI's copy, which the
# next check may be switching commits in. The result goes to ~/ai-env/ci/results.log like the
# checks' lines: .ua ok / skipped / needs /understand --full / waiting (usage limit) / FAILED.
set -uo pipefail

CI_DIR=${CI_DIR:-$HOME/ai-env/ci}
QUEUE=${UA_QUEUE:-$CI_DIR/ua-queue.d}
UA_ROOT=${UA_ROOT:-$CI_DIR/ua}
LATER=${UA_LATER:-$CI_DIR/ua-later.d}
RETRY_MINUTES=${UA_RETRY_MINUTES:-30}
LOCK=$CI_DIR/ua-worker.lock
SERVER=${CI_GIT_SERVER:-ssh://git@synology.blantz.net:2222/ai}
UPDATE=${UA_UPDATE:-$(cd "$(dirname "$0")" && pwd)/ua-update.sh}

export PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
export GIT_TERMINAL_PROMPT=0

mkdir -p "$CI_DIR" "$UA_ROOT" "$QUEUE" "$LATER"

# The old single-file queue (before 2026-11-15 evening): move its entries over.
if [[ -s $CI_DIR/ua-queue ]]; then
  awk 'NF {print $1}' "$CI_DIR/ua-queue" | while read -r r; do touch "$QUEUE/$r"; done
  rm -f "$CI_DIR/ua-queue"
fi

if ! mkdir "$LOCK" 2>/dev/null; then
  holder=$(cat "$LOCK/pid" 2>/dev/null)
  if [[ -n $holder ]] && kill -0 "$holder" 2>/dev/null; then
    exit 0 # another worker is running; it loops until the queue is empty
  fi
  echo "ua-worker: taking over a stale lock (pid ${holder:-none})"
fi
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT

# Refreshes the usage limit refused long enough ago are due again.
find "$LATER" -type f -mmin "+$((RETRY_MINUTES - 1))" -exec mv {} "$QUEUE"/ \;

while :; do
  repos=$(ls -1 "$QUEUE" 2>/dev/null)
  [[ -z $repos ]] && break
  for repo in $repos; do
    rm -f "$QUEUE/$repo" # before the refresh: a push meanwhile queues it again
    d=$UA_ROOT/$repo
    if [[ ! -d $d/.git ]] && ! git clone -q "$SERVER/$repo.git" "$d"; then
      echo "ua-worker: can't clone $repo"
      printf '%s\t%s\t%s\t%s\n' "$(date '+%F %T')" "$repo" "-" ".ua FAILED (clone)" >> "$CI_DIR/results.log"
      continue
    fi
    if ! { git -C "$d" fetch -q --prune origin '+refs/heads/*:refs/remotes/origin/*' &&
      git -C "$d" checkout -q --force --detach origin/master &&
      git -C "$d" clean -q -fd; }; then
      echo "ua-worker: can't update $repo"
      printf '%s\t%s\t%s\t%s\n' "$(date '+%F %T')" "$repo" "-" ".ua FAILED (fetch)" >> "$CI_DIR/results.log"
      continue
    fi
    commit=$(git -C "$d" rev-parse --short HEAD)
    start=$(date +%s)
    CI_ROOT=$UA_ROOT "$UPDATE" "$repo"
    case $? in
      0) ua=".ua ok" ;;
      3) ua=".ua skipped" ;;
      4) ua=".ua needs /understand --full" ;;
      5)
        ua=".ua waiting (usage limit)"
        touch "$LATER/$repo"
        ;;
      *) ua=".ua FAILED" ;;
    esac
    printf '%s\t%s\t%s\t%s\t%ss\n' "$(date '+%F %T')" "$repo" "$commit" "$ua" \
      "$(($(date +%s) - start))" >> "$CI_DIR/results.log"
  done
done
