#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# The nightly dependency scan (cluster-build#8, step 2): launchd starts it at 04:30
# (net.blantz.depscan-nightly.plist; install with install.sh). Not a Forgejo scheduled workflow:
# the runner runs one job at a time (a scan would hold up CI) and CI's environment has no NVD key.
#
# It brings clones of the ai repos up to origin/master in ~/ai-env/depscan/src (never ~/git/ai, so
# uncommitted work isn't scanned), then runs
#   - OWASP dependency-check (dependencyCheckAnalyze, CVSS 7+ fails) on every Gradle build: the
#     six apps (from build-logic) and the six libraries (their own copy), through cluster-build;
#   - npm audit --omit=dev in spock/frontend, mealie-helper/frontend, music-maker/frontend, poster-maker/frontend, word-search/frontend, maze-maker/frontend, bible/frontend, spot-the-difference/frontend, trivia-quiz/frontend and who-am-i/frontend (Gradle's Node);
#   - pip-audit on reranker's requirements.lock and evals' requirements-dev.txt (its own venv).
# Reports go to ~/ai-env/depscan/reports/<run>/, with summary.md and summary.json from
# summarize.py; one line per run in ~/ai-env/depscan/results.log. The newest 14 runs are kept.
# file_issues.py then opens or updates one `bug` issue per repo with findings and closes it once
# that repo scans clean, and triage.py comments on each new finding with a fixed version, the code
# that may use it and gpt-oss's verdict (DEPSCAN_NO_ISSUES=1 skips both, e.g. for a partial run).
#   ops/depscan/nightly.sh            # what launchd runs
#   ops/depscan/nightly.sh ai-router  # by hand: only these Gradle projects (npm and pip too)
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
HOME_DIR=${DEPSCAN_HOME:-$HOME/ai-env/depscan}
SRC=$HOME_DIR/src
SERVER=${DEPSCAN_GIT:-ssh://git@synology.blantz.net:2222/ai}
KEEP=14
REPOS="cluster-build build-logic mcp-api mcpclient mcpserver frontend-protocols rag-common
cloud-chat app-commons mcpsample Ai-router git-agent ingest-watcher spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz java-tips resume-tailor who-am-i job-finder java-runner code-quiz forgejo-mcp reranker evals"
PROJECTS=${*:-"mcp-api mcpclient mcpserver frontend-protocols rag-common cloud-chat app-commons mcpsample
ai-router git-agent ingest-watcher spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz java-tips resume-tailor who-am-i job-finder java-runner code-quiz forgejo-mcp"}
PIP_AUDIT_VERSION=2.9.0

run=$(date +%Y%m%d-%H%M%S)
out=$HOME_DIR/reports/$run
mkdir -p "$out" "$SRC"
exec >>"$out/nightly.log" 2>&1

# launchd's environment has no SDKMAN JDK or Homebrew; no Gradle daemon (one started here must
# not serve the user's own builds).
export JAVA_HOME=$HOME/.sdkman/candidates/java/current
export PATH=$JAVA_HOME/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
export GRADLE_OPTS="-Dorg.gradle.daemon=false ${GRADLE_OPTS:-}"
export GIT_TERMINAL_PROMPT=0

lock=$HOME_DIR/nightly.lock
if ! mkdir "$lock" 2>/dev/null; then
  echo "$(date '+%F %T') another scan holds $lock; not starting"
  exit 0
fi
trap 'rm -rf "${lock:?}"' EXIT
echo "$(date '+%F %T') dependency scan $run"

for repo in $REPOS; do
  if [[ -d $SRC/$repo/.git ]]; then
    git -C "$SRC/$repo" fetch -q origin \
      && git -C "$SRC/$repo" checkout -q --force --detach origin/master \
      && git -C "$SRC/$repo" clean -q -fdx -e build/ -e .gradle/ -e node_modules/
  else
    git clone -q "$SERVER/$repo.git" "$SRC/$repo"
  fi || echo "can't update $repo"
done

dir_of() { [[ $1 == ai-router ]] && echo Ai-router || echo "$1"; }

# One Gradle build per project, one after another: dependency-check's database can't be shared
# by parallel scans.
for p in $PROJECTS; do
  d=$(dir_of "$p")
  rm -f "$SRC/$d/build/reports/dependency-check/dependency-check-report.json"
  (cd "$SRC/cluster-build" && ./gradlew ":$p:dependencyCheckAnalyze" -PskipFrontend \
    --console=plain -q) >"$out/gradle-$p.log" 2>&1
  echo "dependency-check $p: exit $?"
  report=$SRC/$d/build/reports/dependency-check/dependency-check-report.json
  [[ -f $report ]] && cp "$report" "$out/dc-$p.json"
done

npm=$(ls -d "$HOME"/.gradle/nodejs/node-v*/bin/npm 2>/dev/null | sort -V | tail -1)
for app in spock mealie-helper music-maker poster-maker word-search maze-maker bible spot-the-difference trivia-quiz who-am-i; do
  if [[ -n $npm && -f $SRC/$app/frontend/package-lock.json ]]; then
    (cd "$SRC/$app/frontend" && PATH=$(dirname "$npm"):$PATH "$npm" audit --omit=dev --json) \
      >"$out/npm-$app.json" 2>"$out/npm-$app.log"
    echo "npm audit $app: exit $?"
  else
    echo "npm audit $app: skipped (no npm or no package-lock.json)"
  fi
done

venv=$HOME_DIR/venv
if [[ ! -x $venv/bin/pip-audit ]]; then
  python3 -m venv "$venv" && "$venv/bin/pip" install -q "pip-audit==$PIP_AUDIT_VERSION"
fi
for spec in reranker:requirements.lock evals:requirements-dev.txt; do
  repo=${spec%%:*}
  file=$SRC/$repo/${spec#*:}
  if [[ -f $file ]]; then
    "$venv/bin/pip-audit" -r "$file" --format json -o "$out/pip-$repo.json" >"$out/pip-$repo.log" 2>&1
    echo "pip-audit $repo: exit $?"
    # Advisories the repo says don't apply to it, with why: summarize.py lists them apart.
    [[ -f $SRC/$repo/depscan-suppressions.tsv ]] \
      && cp "$SRC/$repo/depscan-suppressions.tsv" "$out/pip-$repo.suppressions"
  fi
done

python3 "$HERE/summarize.py" "$out" "$HOME_DIR/results.log"
# One `bug` issue per repo with findings, updated as they change; closed once clean (step 3).
[[ -z ${DEPSCAN_NO_ISSUES:-} ]] && python3 "$HERE/file_issues.py" "$out"
# Each new finding judged once: fix available, code that uses it, gpt-oss's verdict (step 4).
[[ -z ${DEPSCAN_NO_ISSUES:-} ]] && python3 "$HERE/triage.py" "$out"
# Keep the newest runs (BSD head has no negative count).
ls -d "$HOME_DIR"/reports/*/ | sort | awk -v k=$KEEP '{a[NR]=$0} END {for (i = 1; i <= NR - k; i++) print a[i]}' \
  | while read -r old; do rm -rf "${old:?}"; done
echo "$(date '+%F %T') done"
