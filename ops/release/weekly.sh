#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# The weekly release watch (cluster-build#88): what is due for each library that is released to
# Maven Central, filed as one "Release due" issue per library (closed again when nothing is due).
# Run by launchd on Mondays at 06:30 (net.blantz.release-weekly.plist; install with install.sh).
set -euo pipefail
export PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$HOME/ai-env/release"
{
  echo "== $(date '+%F %T')"
  python3 "$here/release.py" watch --file
  # Release notes that are still missing on the GitHub mirror (a release published by hand).
  python3 "$here/release.py" announce
} >> "$HOME/ai-env/release/watch.log" 2>&1
