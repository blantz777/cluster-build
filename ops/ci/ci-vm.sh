#!/bin/bash
# Runs the part of a CI check that executes the pushed code inside a throwaway Linux VM
# (cluster-build#43), for a commit that isn't on master: a pull request's head (git-agent's and
# Renovate's come from their forks) or a branch. ci-check.sh calls it; see README.md, "Checks in a VM".
#   ci-vm.sh <repo> <commit> <scope> <base or ""> <gate: 1 or 0>
# The VM is a clone of git-agent's build sandbox image (git-agent/deploy/sandbox): Softnet
# networking (internet yes; the LAN and this Mac no), a build user without sudo, and none of this
# Mac's home folder: no SSH keys, tokens or ~/.gradle/gradle.properties. It sees three folders,
# all read-only: CI's copy of the cluster ($CI_ROOT, already at <commit>), this checkout's ops/
# (for ci-vm-guest.sh) and the weekly mutation runs (the gate's baseline). The guest copies the
# repos to its own disk and builds there, so nothing it writes outlives the VM.
# Exit: the guest's (0 pass); 70 when the VM couldn't be made, booted or reached.
set -uo pipefail

repo=${1:?usage: ci-vm.sh <repo> <commit> <scope> <base> <gate>}
commit=${2:?usage: ci-vm.sh <repo> <commit> <scope> <base> <gate>}
scope=${3:?usage: ci-vm.sh <repo> <commit> <scope> <base> <gate>}
base=${4:-}
gate=${5:-0}
CI_ROOT=${CI_ROOT:-$HOME/ai-env/ci/ai}
OPS=$(cd "$(dirname "$0")/.." && pwd)
TART=${TART:-/opt/homebrew/bin/tart}
IMAGE=${CI_VM_IMAGE:-git-agent-sandbox}
CPUS=${CI_VM_CPUS:-8}
MEMORY_MB=${CI_VM_MEMORY_MB:-16384}
BOOT_SECONDS=${CI_VM_BOOT_SECONDS:-180}
RUNS=${MUTATION_RUNS:-$HOME/ai-env/mutation/runs}
# tart run --net-softnet looks softnet up on the PATH; Homebrew puts both in the same folder.
PATH=$(dirname "$TART"):$PATH
export PATH
vm="ci-check-$$"

[[ -x $TART ]] || { echo "ci-vm: $TART isn't there (brew install cirruslabs/cli/tart)" >&2; exit 70; }
"$TART" clone "$IMAGE" "$vm" || { echo "ci-vm: couldn't clone the image $IMAGE" >&2; exit 70; }
runlog=$(mktemp)
run_pid=
# shellcheck disable=SC2329 # called by the trap
cleanup() {
  "$TART" stop "$vm" --timeout 5 >/dev/null 2>&1
  [[ -z $run_pid ]] || wait "$run_pid" 2>/dev/null
  "$TART" delete "$vm" >/dev/null 2>&1
  rm -f "$runlog"
}
trap cleanup EXIT
trap 'exit 143' TERM INT
"$TART" set "$vm" --cpu "$CPUS" --memory "$MEMORY_MB"

dirs=(--dir="ai:$CI_ROOT:ro" --dir="ops:$OPS:ro")
[[ ! -d $RUNS ]] || dirs+=(--dir="runs:$RUNS:ro")
"$TART" run "$vm" --no-graphics --net-softnet "${dirs[@]}" >"$runlog" 2>&1 </dev/null &
run_pid=$!
deadline=$((SECONDS + BOOT_SECONDS))
until "$TART" exec "$vm" test -d /mnt/shared/ops/ci >/dev/null 2>&1; do
  if ! kill -0 "$run_pid" 2>/dev/null; then
    echo "ci-vm: the VM stopped while booting:" >&2
    tail -20 "$runlog" >&2
    exit 70
  fi
  if ((SECONDS >= deadline)); then
    echo "ci-vm: the VM didn't answer within $BOOT_SECONDS s" >&2
    exit 70
  fi
  sleep 1
done
echo "ci-vm: $repo @ ${commit:0:7} in $vm ($IMAGE, $CPUS CPUs, $MEMORY_MB MB), booted in $SECONDS s"

# The frontends' pinned Node (26) needs libatomic, which the image built for git-agent#12 lacks
# (npm ended with 127). Added here as root, before any of the commit's code runs, until the image
# has it (git-agent/deploy/sandbox/provision.sh): then this does nothing.
"$TART" exec "$vm" sudo -n sh -c 'ldconfig -p | grep -q "libatomic\.so\.1" ||
  { apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends libatomic1; }' \
  >"$runlog.apt" 2>&1 || { echo "ci-vm: couldn't add libatomic1 to the VM:" >&2; tail -5 "$runlog.apt" >&2; }
rm -f "$runlog.apt"

# The targets the mutation gate holds the repo to come from a Forgejo issue the VM can't read;
# this checkout's gate.py reads them here and the guest's gets them in MUTATION_TARGETS.
targets=
if [[ $gate == 1 ]]; then
  targets=$(python3 "$OPS/mutation/gate.py" targets 2>/dev/null | tail -1) || targets=
fi

# The guest's paths in the output become this Mac's, where git-agent reads a failed check's log.
"$TART" exec "$vm" sudo -n -H -u build env "MUTATION_TARGETS=$targets" \
  bash /mnt/shared/ops/ci/ci-vm-guest.sh "$repo" "$commit" "$scope" "${base:--}" "$gate" 2>&1 |
  sed -u "s|/home/build/ci/ai|$CI_ROOT|g"
exit "${PIPESTATUS[0]}"
