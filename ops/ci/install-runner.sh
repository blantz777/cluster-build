#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Installs the Forgejo Actions runner on defiant as the launchd daemon net.blantz.forgejo-runner.
#   install-runner.sh <runner UUID>
# The UUID and token come from Forgejo → Site Administration → Actions → Runners → Create new
# runner. The token is read from the terminal (not an argument, so it stays out of shell history)
# and kept in ~/ai-env/forgejo-runner/token (mode 600). Re-running keeps an existing token unless
# you type a new one. Needs sudo for /Library/LaunchDaemons. Prerequisite: brew install forgejo-runner
set -euo pipefail
cd "$(dirname "$0")"

uuid=${1:?usage: install-runner.sh <runner UUID from Forgejo>}
dir=$HOME/ai-env/forgejo-runner
plist=/Library/LaunchDaemons/net.blantz.forgejo-runner.plist
[[ -x /opt/homebrew/bin/forgejo-runner ]] || { echo "brew install forgejo-runner first" >&2; exit 1; }

mkdir -p "$dir/work" "$HOME/ai-env/ci"
read -rsp "Runner token (Enter keeps the current one): " token; echo
if [[ -n $token ]]; then
  (umask 077 && printf '%s' "$token" > "$dir/token")
elif [[ ! -s $dir/token ]]; then
  echo "No token yet; run again and paste it." >&2
  exit 1
fi
chmod 600 "$dir/token"
sed "s/RUNNER_UUID/$uuid/" runner-config.yaml > "$dir/config.yaml"

sudo launchctl bootout system/net.blantz.forgejo-runner 2>/dev/null || true
sudo install -m 644 -o root -g wheel net.blantz.forgejo-runner.plist "$plist"
sudo launchctl bootstrap system "$plist"
sleep 5
echo "--- $dir/runner.log"
tail -5 "$dir/runner.log" || true
echo "The runner should now show as Idle under Site Administration → Actions → Runners."
