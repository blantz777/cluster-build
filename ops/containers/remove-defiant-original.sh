#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Takes an app's original service off defiant once it runs as a container (cluster-build#56):
# stops the launchd daemon, disables it and deletes its plist from /Library/LaunchDaemons.
# Needs sudo; run it with the app names, from anywhere:
#   sudo ops/containers/remove-defiant-original.sh bible mealie-helper
# What it does not touch: the app's folder in ~/ai-env (delete it yourself once you are sure) and
# the repo's own deploy.sh and deploy/ plist. Safe to run again.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "run with sudo: sudo $0 <app>..." >&2
  exit 1
fi
if [[ $# -eq 0 ]]; then
  echo "usage: sudo $0 <app>..." >&2
  exit 1
fi

for app in "$@"; do
  label="net.blantz.${app}"
  plist="/Library/LaunchDaemons/${label}.plist"
  if launchctl print "system/${label}" >/dev/null 2>&1; then
    launchctl bootout "system/${label}"
    echo "${app}: stopped"
  else
    echo "${app}: not loaded"
  fi
  launchctl disable "system/${label}"
  if [[ -f ${plist} ]]; then
    rm "${plist}"
    echo "${app}: ${plist} deleted"
  else
    echo "${app}: no plist to delete"
  fi
done
