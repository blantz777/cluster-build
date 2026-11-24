#!/bin/bash
# Metrics node_exporter can't read on macOS, written every 30 s for its textfile collector
# (Ai-router#1 phase B; launchd agent com.lantz.node-textfile, installed by install.sh):
#   macos_memory_pressure_level  1 normal, 2 warning, 4 critical (kern.memorystatus_vm_pressure_level)
#   macos_memory_free_percent    the "memory free percentage" of `memory_pressure -Q`
#   fm_serve_up                  1 if fm serve answers /v1/models (only where ~/ai-env/node-exporter/fm-url
#                                names it: defiant's is on loopback, which mini3's probes can't reach)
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
  if [ -r "$DIR/fm-url" ]; then
    url=$(head -1 "$DIR/fm-url")
    up=0
    /usr/bin/curl -s -m 5 -o /dev/null -f "$url/v1/models" && up=1
    echo "# HELP fm_serve_up Whether Apple's fm serve answers on this host."
    echo "# TYPE fm_serve_up gauge"
    echo "fm_serve_up{url=\"$url\"} $up"
  fi
} > "$OUT.tmp" && mv "$OUT.tmp" "$OUT"
