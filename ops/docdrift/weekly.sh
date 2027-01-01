#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# The weekly doc drift check (cluster-build#15): launchd starts it on Mondays at 06:00
# (net.blantz.docdrift-weekly.plist; install with install.sh).
#
# Brings clones of the ai repos up to origin/master in ~/ai-env/docdrift/src (never ~/git/ai, so
# uncommitted work isn't checked), runs check.py over them, keeps findings.json and findings.txt
# in ~/ai-env/docdrift/runs/<run>/ (newest 8 kept), and files one issue per repo with findings
# (drift_issues.py; DOCDRIFT_NO_ISSUES=1 skips that). One line per run in ~/ai-env/docdrift/results.log.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
HOME_DIR=${DOCDRIFT_HOME:-$HOME/ai-env/docdrift}
SRC=$HOME_DIR/src
SERVER=${DOCDRIFT_GIT:-ssh://git@synology.blantz.net:2222/ai}
REPOS="cluster-build build-logic mcp-api mcpclient mcpserver frontend-protocols rag-common
cloud-chat app-commons mcpsample Ai-router git-agent ingest-watcher spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz java-tips resume-tailor who-am-i job-finder java-runner code-quiz forgejo-mcp reranker evals"
KEEP=8

run=$(date +%Y%m%d-%H%M%S)
out=$HOME_DIR/runs/$run
mkdir -p "$out" "$SRC"
exec >>"$out/weekly.log" 2>&1
export PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin
export GIT_TERMINAL_PROMPT=0
echo "$(date '+%F %T') doc drift check $run"

for repo in $REPOS; do
  if [[ -d $SRC/$repo/.git ]]; then
    git -C "$SRC/$repo" fetch -q origin \
      && git -C "$SRC/$repo" checkout -q --force --detach origin/master
  else
    git clone -q "$SERVER/$repo.git" "$SRC/$repo"
  fi || echo "can't update $repo"
done

python3 "$HERE/check.py" "$SRC" > "$out/findings.json"
python3 "$HERE/check.py" "$SRC" --text > "$out/findings.txt"
n=$(wc -l < "$out/findings.txt" | tr -d ' ')
printf '%s\t%s\t%s finding(s)\n' "$(date '+%F %T')" "$run" "$n" >> "$HOME_DIR/results.log"
[[ -z ${DOCDRIFT_NO_ISSUES:-} ]] && python3 "$HERE/drift_issues.py" "$out"
ls -d "$HOME_DIR"/runs/*/ | sort | awk -v k=$KEEP '{a[NR]=$0} END {for (i = 1; i <= NR - k; i++) print a[i]}' \
  | while read -r old; do rm -rf "${old:?}"; done
echo "$(date '+%F %T') done: $n finding(s)"
