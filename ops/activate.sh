#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Puts a freshly built jar into service, or goes back to the previous one, with a smoke test and an
# automatic rollback. The last step of every deploy.sh; also `deploy.sh --rollback`.
#
#   activate.sh <service> <built-jar>     save as a release, restart, smoke; on failure roll back
#                                         and delete the failed release
#   activate.sh <service> --rollback      previous release, restart, smoke
#   activate.sh <service> --list          the releases kept (* = current)
#
# Services: router, git-agent, spock, mealie-helper, music-maker, poster-maker, word-search, maze-maker, bible, spot-the-difference, trivia-quiz (defiant, ~/ai-env/<home>) and ingest-watcher
# (mini3, ~/ingest; release.sh runs there over ssh). Releases: <home>/releases, newest 3 kept.
# Exit 0: the new jar runs and passed. Exit 1: it failed and the previous release runs again (or
# the rollback itself failed; the message says which), or the mutation gate stopped it before
# anything changed. Redirect output to a file; never pipe it.
set -euo pipefail

svc=${1:?usage: activate.sh <service> <built-jar>|--rollback|--list}
arg=${2:?usage: activate.sh <service> <built-jar>|--rollback|--list}
OPS="$(cd "$(dirname "$0")" && pwd)"
GIT="$(cd "$OPS/../.." && pwd)"

remote=""
case $svc in
  router)         home=$HOME/ai-env/router;        active=ai-router-0.0.1-SNAPSHOT.jar;    restart=$GIT/Ai-router/restart.sh;      repo=Ai-router ;;
  git-agent)      home=$HOME/ai-env/git-agent;     active=git-agent-0.0.1-SNAPSHOT.jar;    restart=$GIT/git-agent/restart.sh;      repo=git-agent ;;
  spock)          home=$HOME/ai-env/spock;         active=spock-1.0.0.jar;                 restart=$GIT/spock/restart.sh;          repo=spock ;;
  mealie-helper)  home=$HOME/ai-env/mealie-helper; active=mealie-helper-1.0.0.jar;         restart=$GIT/mealie-helper/restart.sh;  repo=mealie-helper ;;
  music-maker)    home=$HOME/ai-env/music-maker;   active=music-maker-1.0.0.jar;           restart=$GIT/music-maker/restart.sh;    repo=music-maker ;;
  poster-maker)   home=$HOME/ai-env/poster-maker;  active=poster-maker-1.0.0.jar;          restart=$GIT/poster-maker/restart.sh;   repo=poster-maker ;;
  word-search)    home=$HOME/ai-env/word-search;   active=word-search-1.0.0.jar;           restart=$GIT/word-search/restart.sh;    repo=word-search ;;
  maze-maker)     home=$HOME/ai-env/maze-maker;    active=maze-maker-1.0.0.jar;            restart=$GIT/maze-maker/restart.sh;     repo=maze-maker ;;
  bible)          home=$HOME/ai-env/bible;         active=bible-1.0.0.jar;                 restart=$GIT/bible/restart.sh;          repo=bible ;;
  spot-the-difference) home=$HOME/ai-env/spot-the-difference; active=spot-the-difference-1.0.0.jar; restart=$GIT/spot-the-difference/restart.sh; repo=spot-the-difference ;;
  trivia-quiz)    home=$HOME/ai-env/trivia-quiz;   active=trivia-quiz-1.0.0.jar;           restart=$GIT/trivia-quiz/restart.sh;    repo=trivia-quiz ;;
  ingest-watcher) home=/Users/brian/ingest;        active=lib/ingest-watcher-0.0.1-SNAPSHOT.jar; restart=$GIT/ingest-watcher/restart.sh; repo=ingest-watcher; remote=mini3 ;;
  *) echo "activate.sh: unknown service '$svc'" >&2; exit 2 ;;
esac

started=$(date +%s)
# Ai-router#1 phase E: deploy_{last_timestamp_seconds,total}{service,outcome} and
# deploy_duration_seconds{service} for node exporter's textfile collector on this host (outcome:
# ok, rolled-back, rollback, failed). Never fails the deploy.
metric() {
  python3 "$OPS/monitoring/textfile_event.py" deploy "service=$svc" "$1" "$(($(date +%s) - started))" || true
}

release() { # release.sh <cmd> <releases-dir> ... , here or on $remote
  if [[ -n $remote ]]; then ssh "$remote" bash -s -- "$@" < "$OPS/release.sh"; else "$OPS/release.sh" "$@"; fi
}

restart_and_smoke() {
  "$restart" && "$OPS/smoke.sh" "$svc"
}

rollback() { # [--drop]: delete the release being left (it just failed its smoke test)
  echo "=== $svc: rolling back"
  release rollback "$home/releases" "$home/$active" "$@"
  if restart_and_smoke; then
    echo "=== $svc: the previous release runs and passed its smoke test"
  else
    echo "=== $svc: the previous release FAILED too; look at the service log" >&2
    return 1
  fi
}

case $arg in
  --list) release list "$home/releases"; exit 0 ;;
  --rollback)
    if rollback; then metric rollback; exit 0; fi
    metric failed
    exit 1 ;;
esac

jar=$arg
[[ -f $jar ]] || { echo "activate.sh: no jar $jar" >&2; exit 2; }
# The deploy's mutation gate (mutation/gate.py, cluster-build#35): the repo's score in its latest
# weekly full run must reach its target. SKIP_MUTATION=1 deploys anyway. Rollbacks don't check.
python3 "$OPS/mutation/gate.py" deploy "$repo" || exit 1
tag=$(git -C "$GIT/$repo" rev-parse --short HEAD)
[[ -z $(git -C "$GIT/$repo" status --porcelain --untracked-files=no) ]] || tag+="-dirty"

if [[ -n $remote ]]; then
  scp -q "$jar" "$remote:$home/releases.incoming.jar"
  release save "$home/releases" "$home/$active" "$home/releases.incoming.jar" "$tag"
  ssh "$remote" rm -f "$home/releases.incoming.jar"
else
  mkdir -p "$home"
  release save "$home/releases" "$home/$active" "$jar" "$tag"
fi

if restart_and_smoke; then
  echo "=== $svc: deployed $tag"
  metric ok
  exit 0
fi
echo "=== $svc: the new release FAILED; going back" >&2
if rollback --drop; then metric rolled-back; else metric failed; fi
exit 1
