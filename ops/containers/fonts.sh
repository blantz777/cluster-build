#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Copies the macOS fonts the apps letter with from defiant to a container host
# (docs/Container_Hosts_Plan.md, "Fonts"): poster-maker's posters and music-maker's lyrics
# pictures name them by family, and Java only finds a font that is installed under that name.
#
#   fonts.sh [host]      default: mini1
#
# They go to /srv/ai/fonts, which the two apps' stacks mount read-only at /usr/share/fonts/mac.
# The files are Apple's: they stay on the user's own Macs, never in git, an image or a backup.
# Rerun after a macOS update that changes them, or when an app names a new font (add it below),
# then deploy the apps again so they start with the new files.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
host=${1:-mini1}
addr=$(awk -v h="$host" '$1 == h { print $2 }' "$HERE/hosts")
[[ -n $addr ]] || { echo "fonts.sh: no host '$host' in ops/containers/hosts" >&2; exit 2; }
F=/System/Library/Fonts
S=$F/Supplemental
fonts=(
  "$F/HelveticaNeue.ttc"
  "$S/AmericanTypewriter.ttc"
  "$S/Baskerville.ttc"
  "$S/ChalkboardSE.ttc"
  "$S/Didot.ttc"
  "$S/Futura.ttc"
  "$S/Impact.ttf"
  "$S/Georgia.ttf" "$S/Georgia Bold.ttf" "$S/Georgia Italic.ttf" "$S/Georgia Bold Italic.ttf"
  "$S/Courier New.ttf" "$S/Courier New Bold.ttf" "$S/Courier New Italic.ttf" "$S/Courier New Bold Italic.ttf"
)
for f in "${fonts[@]}"; do
  [[ -f $f ]] || { echo "fonts.sh: missing $f" >&2; exit 1; }
done
ssh -o BatchMode=yes "ai@$addr" 'mkdir -p /srv/ai/fonts'
rsync -a --delete --chmod=F644 -e 'ssh -o BatchMode=yes' "${fonts[@]}" "ai@$addr:/srv/ai/fonts/"
ssh -o BatchMode=yes "ai@$addr" 'ls /srv/ai/fonts | wc -l; du -sh /srv/ai/fonts | cut -f1'
