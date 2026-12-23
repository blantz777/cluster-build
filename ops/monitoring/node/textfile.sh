#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Metrics node_exporter can't read on macOS, written every 30 s for its textfile collector
# (Ai-router#1 phase B; launchd agent net.blantz.node-textfile, installed by install.sh):
#   macos_memory_pressure_level  1 normal, 2 warning, 4 critical (kern.memorystatus_vm_pressure_level)
#   macos_memory_free_percent    the "memory free percentage" of `memory_pressure -Q`
#   fm_serve_up                  1 if fm serve answers /v1/models (only where ~/ai-env/node-exporter/fm-url
#                                names it: defiant's is on loopback, which mini3's probes can't reach)
#   macos_timemachine_running    1 while a Time Machine backup runs (`tmutil status`), else 0
#   macos_timemachine_copied_bytes  what the running backup has copied so far. defiant backs up to
#                                the NAS: a backup of tens of GB (new model weights in a folder
#                                that isn't excluded) stalls the NAS's disks, and Grafana there
#                                fails its health check (cluster-build#41)
set -u
DIR=$HOME/ai-env/node-exporter
OUT=$DIR/textfile/macos.prom
mkdir -p "$DIR/textfile"
level=$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 0)
free=$(memory_pressure -Q 2>/dev/null | sed -n 's/.*percentage: \([0-9]*\)%.*/\1/p')
{
  echo "# HELP macos_memory_pressure_level macOS memory pressure: 1 normal, 2 warning, 4 critical."
  echo "# TYPE macos_memory_pressure_level gauge"
  echo "macos_memory_pressure_level ${level:-0}"
  if [ -n "$free" ]; then
    echo "# HELP macos_memory_free_percent System-wide memory free percentage (memory_pressure -Q)."
    echo "# TYPE macos_memory_free_percent gauge"
    echo "macos_memory_free_percent $free"
  fi
  tm=$(tmutil status 2>/dev/null)
  if [ -n "$tm" ]; then
    running=$(printf '%s\n' "$tm" | sed -n 's/^ *Running = \([0-9]*\);.*/\1/p' | head -1)
    copied=$(printf '%s\n' "$tm" | sed -n 's/^ *bytes = \([0-9]*\);.*/\1/p' | head -1)
    echo "# HELP macos_timemachine_running Whether a Time Machine backup is running on this host."
    echo "# TYPE macos_timemachine_running gauge"
    echo "macos_timemachine_running ${running:-0}"
    echo "# HELP macos_timemachine_copied_bytes Bytes the running Time Machine backup has copied so far."
    echo "# TYPE macos_timemachine_copied_bytes gauge"
    echo "macos_timemachine_copied_bytes ${copied:-0}"
  fi
  if [ -r "$DIR/fm-url" ]; then
    url=$(head -1 "$DIR/fm-url")
    up=0
    /usr/bin/curl -s -m 5 -o /dev/null -f "$url/v1/models" && up=1
    echo "# HELP fm_serve_up Whether Apple's fm serve answers on this host."
    echo "# TYPE fm_serve_up gauge"
    echo "fm_serve_up{url=\"$url\"} $up"
  fi
} > "$OUT.tmp" && mv "$OUT.tmp" "$OUT"
