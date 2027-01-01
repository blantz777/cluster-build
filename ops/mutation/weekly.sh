#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# The weekly mutation test run (cluster-build#29): launchd starts it on Saturdays at 22:00
# (net.blantz.mutation-weekly.plist; install with install.sh). Usage: weekly.sh [repo ...]
# (default: every JVM repo below).
#
# PIT runs only in this job's own clones, ~/ai-env/mutation/src/<repo> on origin/master, never in
# ~/git/ai: in the first pass (2026-11-29) a git-agent mutant sent a test's git commands to the
# real repo and checked out another branch. The clones can't push either (their push URL is
# "no-push"), and each is reset and cleaned before its run. One repo at a time, each with a time
# limit (mcpserver once hung 27 min on stdin); a whole pass took ~1 h 50 min.
#
# Per repo: build/reports/pitest copied to ~/ai-env/mutation/runs/<run>/<repo>/ (newest 4 runs
# kept), then report.py: mutation_score / mutation_survivors / mutation_duration_seconds{repo} for
# node exporter's textfile collector, and one Forgejo issue per repo with the surviving mutants
# grouped by method (MUTATION_NO_ISSUES=1 skips the issues). One line per repo in
# ~/ai-env/mutation/results.log. At the end, progress.py updates the cluster-build issue that
# tracks every repo's score against the target, from this run's summary.tsv.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
HOME_DIR=${MUTATION_HOME:-$HOME/ai-env/mutation}
SRC=$HOME_DIR/src
SERVER=${MUTATION_GIT:-ssh://git@synology.blantz.net:2222/ai}
LIMIT=${MUTATION_LIMIT:-5400} # seconds per repo; git-agent took 56 min
KEEP=4
# Small and fast first, so a slow repo's trouble doesn't hold up the rest.
REPOS=${*:-"mcp-api rag-common cloud-chat app-commons mcpsample mcpserver mcpclient spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz java-tips resume-tailor who-am-i job-finder java-runner code-quiz forgejo-mcp
frontend-protocols ingest-watcher Ai-router git-agent"}

run=$(date +%Y%m%d-%H%M%S)
out=$HOME_DIR/runs/$run
mkdir -p "$out" "$SRC"
exec >>"$out/weekly.log" 2>&1
# launchd gives no JAVA_HOME, and /usr/bin/java finds no JDK by itself: the JDKs are SDKMAN's.
export JAVA_HOME=${JAVA_HOME:-$HOME/.sdkman/candidates/java/current}
export PATH=$JAVA_HOME/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin
if ! [[ -x $JAVA_HOME/bin/java ]]; then
  echo "no JDK at $JAVA_HOME: nothing run"
  printf '%s\tall\tFAILED (no JDK at %s)\n' "$(date '+%F %T')" "$JAVA_HOME" >> "$HOME_DIR/results.log"
  exit 1
fi
export GIT_TERMINAL_PROMPT=0
echo "$(date '+%F %T') mutation run $run: $(echo $REPOS)"

update() { # $1 repo: a clean clone at origin/master that can't push
  local d=$SRC/$1
  if [[ -d $d/.git ]]; then
    git -C "$d" fetch -q origin || return 1
  else
    git clone -q "$SERVER/$1.git" "$d" || return 1
  fi
  git -C "$d" remote set-url --push origin no-push &&
    git -C "$d" checkout -q --force --detach origin/master &&
    git -C "$d" clean -fdq
}

# The apps build build-logic from source (includeBuild '../build-logic'): keep it beside them.
update build-logic || echo "can't update build-logic"

for repo in $REPOS; do
  started=$(date +%s)
  if ! update "$repo"; then
    echo "$repo: can't update the clone"
    printf '%s\t%s\tclone FAILED\n' "$(date '+%F %T')" "$repo" >> "$HOME_DIR/results.log"
    continue
  fi
  d=$SRC/$repo
  rm -rf "$d/build/reports/pitest"
  echo "$(date '+%F %T') $repo: pitest at $(git -C "$d" rev-parse --short HEAD)"
  (cd "$d" && gtimeout -k 60 "$LIMIT" ./gradlew --no-daemon -q pitest) > "$out/$repo.log" 2>&1
  rc=$?
  took=$(($(date +%s) - started))
  if [[ -f $d/build/reports/pitest/mutations.xml ]]; then
    cp -R "$d/build/reports/pitest" "$out/$repo"
  fi
  if [[ $rc -eq 124 || $rc -eq 137 ]]; then
    outcome="timed out after ${LIMIT}s"
  elif [[ $rc -ne 0 || ! -f $out/$repo/mutations.xml ]]; then
    outcome="FAILED (rc=$rc, $out/$repo.log)"
  else
    outcome=ok
  fi
  args=()
  [[ -n ${MUTATION_NO_ISSUES:-} ]] && args+=(--no-issues)
  # A failed or partial run still records its outcome; report.py files an issue only for ok.
  summary=$(python3 "$HERE/report.py" "$repo" "$out/$repo" "$run" "$took" "${outcome%% *}" \
    "${args[@]+"${args[@]}"}" 2>&1)
  echo "$summary"
  printf '%s\t%s\t%s\t%ss\t%s\n' "$(date '+%F %T')" "$repo" "$outcome" "$took" \
    "$(echo "$summary" | tail -1)" >> "$HOME_DIR/results.log"
  printf '%s\t%s\t%s\n' "$repo" "${outcome%% *}" "$took" >> "$out/summary.tsv"
done

python3 "$HERE/progress.py" "$out" "${args[@]+"${args[@]}"}"

ls -d "$HOME_DIR"/runs/*/ | sort | awk -v k=$KEEP '{a[NR]=$0} END {for (i = 1; i <= NR - k; i++) print a[i]}' \
  | while read -r old; do rm -rf "${old:?}"; done
echo "$(date '+%F %T') done"
