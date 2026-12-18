#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Scans commits for secrets with gitleaks: the pre-push hook (hooks/pre-push) and every CI check
# (ops/ci/ci-check.sh) run it, so a key or token never reaches Forgejo's master, which mirrors to the
# public GitHub repos.
#   scan.sh <repo-dir> <git log range>     e.g. "abc123..def456", or "def456 --not --remotes=origin"
# Rules: gitleaks.toml here, or ~/.config/gitleaks/private.toml (extends it with personal rules)
# when that exists. gitleaksignore lists old findings already dealt with. Values are never printed.
# Exit 0: clean; 1: a secret (the report says file, line and rule); 2: usage or gitleaks missing.
set -euo pipefail
dir=${1:?usage: scan.sh <repo-dir> <log range>}
range=${2:?usage: scan.sh <repo-dir> <log range>}
HERE=$(cd "$(dirname "$0")" && pwd)
export PATH=/opt/homebrew/bin:$PATH
command -v gitleaks >/dev/null || { echo "secrets scan: gitleaks isn't installed (brew install gitleaks)" >&2; exit 2; }
config=$HERE/gitleaks.toml
private=${GITLEAKS_PRIVATE:-$HOME/.config/gitleaks/private.toml}
[[ -f $private ]] && config=$private
if gitleaks git "$dir" --log-opts="$range" --config "$config" \
  --gitleaks-ignore-path "$HERE/gitleaksignore" --redact --verbose --no-banner --no-color --exit-code 1; then
  echo "secrets scan: clean ($(basename "$dir"), $range)"
  exit 0
fi
echo "secrets scan: FAILED. Remove the secret from those commits (rewrite them before pushing), move it" >&2
echo "  to ~/.config/ai-secrets, and revoke it if it was ever pushed." >&2
exit 1
