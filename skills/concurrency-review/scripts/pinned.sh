#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Records a running JVM for a while with Flight Recorder and prints what blocked its threads:
# virtual threads pinned to their carrier, monitors waited for, and long parks.
#   pinned.sh <pid> [seconds=60]
# It starts a recording in that JVM (jcmd JFR.start) and reads it when it ends: low overhead, but
# it does touch a running service, so ask before pointing it at one. The recording is kept in
# ${TMPDIR:-/tmp}/pinned-<pid>.jfr.
set -euo pipefail
pid=${1:?usage: pinned.sh <pid> [seconds]}
secs=${2:-60}
out="${TMPDIR:-/tmp}/pinned-$pid.jfr"
rm -f "$out"
jcmd "$pid" JFR.start name=pinned duration="${secs}s" filename="$out" settings=profile >/dev/null
echo "recording pid $pid for ${secs}s ..."
for _ in $(seq 1 $((secs + 15))); do
  state=$(jcmd "$pid" JFR.check name=pinned 2>/dev/null || true)
  [[ -s $out && $state != *running* ]] && break
  sleep 1
done
[[ -s $out ]] || { echo "pinned.sh: no recording at $out" >&2; exit 1; }
echo "== events (count, bytes)"
jfr summary "$out" | grep -E "jdk\.(VirtualThreadPinned|JavaMonitorEnter|JavaMonitorWait|ThreadPark|VirtualThreadSubmitFailed) " || true
echo "== pinned virtual threads (a carrier thread held: native frame or class initializer on JDK 24+)"
jfr print --events jdk.VirtualThreadPinned --stack-depth 12 "$out" | head -80
echo "== monitors waited for longer than the recording's threshold (contended synchronized)"
jfr print --events jdk.JavaMonitorEnter --stack-depth 8 "$out" | head -60
echo "recording: $out"
