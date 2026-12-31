#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Deploys an app that runs as a container (docs/Container_Hosts_Plan.md, phase 5): the counterpart
# of activate.sh for the container hosts. Run on defiant.
#
#   container-deploy.sh <service>              check, make sure the commit's image is in the
#                                              registry, start it on the service's host, smoke
#                                              test; on failure go back to the tag that ran before
#   container-deploy.sh <service> --rollback   the tag deployed before the current one
#   container-deploy.sh <service> --list       the tags deployed here (* = current)
#
# A service's host is the folder its stack is in: ops/containers/<host>/<service>/compose.yml
# (addresses in ops/containers/hosts). One stack per app. On the host, as the user `ai`:
#   /srv/ai/stacks/base.yml                 ops/containers/base.yml
#   /srv/ai/stacks/<service>/compose.yml    the stack
#   /srv/ai/stacks/<service>/.env           TAG=<the image tag that runs>
#   /srv/ai/stacks/<service>/tags           the tags deployed, oldest first (newest 5 kept, as the
#                                           registry's cleanup rule keeps 5)
#   /srv/ai/cluster/cluster.properties      config/cluster.properties, copied by every deploy
#   /srv/ai/<service>/                      what the app keeps (the stack's /data)
# Secrets are not copied by this script: /srv/ai/secrets/<service>/ is filled once, by hand
# (ops/containers/README.md).
#
# The image is the service's commit in ~/git/ai/<service>: CI pushes it after a green check on
# master, and if the tag isn't in the registry yet this script builds and pushes it (./gradlew jib).
# A work tree with uncommitted changes deploys as <commit>-dirty.
# SKIP_CHECKS=1 skips check-all; SKIP_MUTATION=1 skips the mutation gate (as for activate.sh).
# Exit 0: the new tag runs and passed. Exit 1: it failed and the previous tag runs again (or the
# rollback itself failed; the message says which). Redirect output to a file; never pipe it.
set -euo pipefail

svc=${1:?usage: container-deploy.sh <service> [--rollback|--list]}
arg=${2:-}
OPS="$(cd "$(dirname "$0")" && pwd)"
GIT="$(cd "$OPS/../.." && pwd)"
C=$OPS/containers
REGISTRY=synology.blantz.net:3443/ai
KEEP=5

stack=$(find "$C" -mindepth 3 -maxdepth 3 -path "*/$svc/compose.yml" | head -1)
[[ -n $stack ]] || { echo "container-deploy.sh: no stack for '$svc' under $C/<host>/" >&2; exit 2; }
host=$(basename "$(dirname "$(dirname "$stack")")")
addr=$(awk -v h="$host" '$1 == h { print $2 }' "$C/hosts")
[[ -n $addr ]] || { echo "container-deploy.sh: no address for host '$host' in $C/hosts" >&2; exit 2; }
port=$(sed -n "s/^cluster\.$svc\.port=//p" "$OPS/../config/cluster.properties")
[[ -n $port ]] || { echo "container-deploy.sh: no cluster.$svc.port in cluster.properties" >&2; exit 2; }
S=/srv/ai/stacks/$svc
CURL=/usr/bin/curl # MacPorts curl is blocked by Local Network privacy for LAN hosts

on_host() { ssh -o BatchMode=yes "ai@$addr" "$@"; }
started=$(date +%s)
metric() { # deploy_*{service,outcome} for node exporter's textfile collector; never fails the deploy
  python3 "$OPS/monitoring/textfile_event.py" deploy "service=$svc" "$1" "$(($(date +%s) - started))" || true
}

# start <tag>: writes the tag into .env, pulls it and creates the container anew, also when the tag
# and the stack are the same: the settings are read at start, and a deploy may be for them alone.
# It is a planned restart: recorded as restart_*{service}, as ops/restart-service.sh does for the
# launchd services, so the "Service restarting" alert leaves a deploy or a rollback out.
start() {
  python3 "$OPS/monitoring/textfile_event.py" restart "service=$svc" ok || true
  on_host "cd $S && printf 'TAG=%s\n' '$1' > .env && docker compose pull -q && docker compose up -d --force-recreate --quiet-pull 2>&1 | tail -3"
}
# healthy: the app says UP within two minutes.
healthy() {
  local n=0 answer
  while ((n++ < 60)); do
    answer=$($CURL -fsS --max-time 3 "http://$addr:$port/actuator/health" 2>/dev/null || true)
    grep -q '"status":"UP"' <<<"$answer" && return 0
    sleep 2
  done
  echo "=== $svc: not UP on $host after 2 minutes; its last lines:" >&2
  on_host "docker logs --tail 30 $svc" >&2 || true
  return 1
}
start_and_smoke() { start "$1" && healthy && "$OPS/smoke.sh" "$svc" "$addr"; }
current() { on_host "sed -n 's/^TAG=//p' $S/.env 2>/dev/null" || true; }
previous() { on_host "grep -vx '$(current)' $S/tags 2>/dev/null | tail -1" || true; }

rollback() { # [--drop]: also forget the tag being left (it just failed)
  local now back
  now=$(current); back=$(previous)
  [[ -n $back ]] || { echo "=== $svc: nothing to go back to on $host" >&2; return 1; }
  echo "=== $svc: going back to $back on $host"
  if [[ ${1:-} == --drop ]]; then
    on_host "grep -vx '$now' $S/tags > $S/tags.new; mv $S/tags.new $S/tags"
  else
    # The tag being left moves to the front, so a second rollback goes further back.
    on_host "{ echo '$now'; grep -vx '$now' $S/tags; } > $S/tags.new; mv $S/tags.new $S/tags"
  fi
  if start_and_smoke "$back"; then
    echo "=== $svc: $back runs on $host and passed its smoke test"
  else
    echo "=== $svc: $back FAILED too; look at 'docker logs $svc' on $host" >&2
    return 1
  fi
}

case $arg in
  --list)
    now=$(current)
    on_host "cat $S/tags 2>/dev/null" | while read -r t; do
      [[ $t == "$now" ]] && echo "* $t" || echo "  $t"
    done
    exit 0 ;;
  --rollback)
    if rollback; then metric rollback; exit 0; fi
    metric failed
    exit 1 ;;
  "") ;;
  *) echo "container-deploy.sh: unknown option '$arg'" >&2; exit 2 ;;
esac

cd "$GIT/cluster-build"
[[ "${SKIP_CHECKS:-0}" == 1 ]] || ./check-all.sh "$svc"
python3 "$OPS/mutation/gate.py" deploy "$svc" || exit 1

tag=$(git -C "$GIT/$svc" rev-parse --short=7 HEAD)
[[ -z $(git -C "$GIT/$svc" status --porcelain --untracked-files=no) ]] || tag+="-dirty"
image=$REGISTRY/$svc:$tag
if on_host "docker manifest inspect $image >/dev/null 2>&1"; then
  echo "=== $svc: $image is in the registry"
else
  echo "=== $svc: building and pushing $image"
  ./gradlew --console=plain -q ":$svc:jib"
fi

# The stack, the shared base and the cluster's settings, as they are in git now.
# /srv/ai/<service>/tmp is java.io.tmpdir for an app that takes big uploads (music-maker).
on_host "mkdir -p $S /srv/ai/cluster /srv/ai/$svc/tmp"
scp -q -o BatchMode=yes "$C/base.yml" "ai@$addr:/srv/ai/stacks/base.yml"
scp -q -o BatchMode=yes "$stack" "ai@$addr:$S/compose.yml"
scp -q -o BatchMode=yes "$OPS/../config/cluster.properties" "ai@$addr:/srv/ai/cluster/cluster.properties"

before=$(current)
if start_and_smoke "$tag"; then
  on_host "{ grep -vx '$tag' $S/tags 2>/dev/null; echo '$tag'; } | tail -$KEEP > $S/tags.new; mv $S/tags.new $S/tags"
  echo "=== $svc: deployed $tag on $host"
  metric ok
  exit 0
fi
echo "=== $svc: $tag FAILED on $host" >&2
if [[ -z $before || $before == "$tag" ]]; then
  echo "=== $svc: no earlier tag to go back to; the container is left as it is for a look" >&2
  metric failed
  exit 1
fi
if start_and_smoke "$before"; then
  echo "=== $svc: $before runs again on $host and passed its smoke test"
  metric rolled-back
else
  echo "=== $svc: $before FAILED too; look at 'docker logs $svc' on $host" >&2
  metric failed
fi
exit 1
