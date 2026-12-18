#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Lints one cluster repo's scripts; every CI check runs it (ops/ci/ci-check.sh), whatever the push
# changed, since these scripts deploy and run everything but no build reads them.
#   lint.sh <repo-dir>
# - ShellCheck (warnings and errors) on the tracked *.sh files and git hooks.
# - ruff with ruff.toml here (bugs, not style) on the tracked *.py files.
# - licence_headers.py: an SPDX header on every tracked shell, Python, JavaScript and TypeScript
#   file (cluster-build#55); `python3 ops/lint/licence_headers.py apply .` adds the missing ones.
# - In cluster-build, the ops tests too: every ops/**/test_*.py and skills/**/test_*.py, each on
#   its own.
# LINT_PART=static runs only ShellCheck and ruff, which read the files; LINT_PART=tests only the
# ops tests, which run them. A check in a VM (ops/ci/ci-vm.sh) does the first on the Mac and the
# second in the VM, which has neither tool.
# Exit 0: clean; 1: a finding or a failing test; 2: usage or a tool missing.
set -uo pipefail
dir=${1:?usage: lint.sh <repo-dir>}
HERE=$(cd "$(dirname "$0")" && pwd)
export PATH=/opt/homebrew/bin:$PATH
part=${LINT_PART:-all}
case $part in all | static | tests) ;; *) echo "lint: LINT_PART is all, static or tests" >&2; exit 2 ;; esac
if [[ $part != tests ]]; then
  for tool in shellcheck ruff; do
    command -v $tool >/dev/null || { echo "lint: $tool isn't installed (brew install $tool)" >&2; exit 2; }
  done
fi
cd "$dir" || exit 2
name=$(basename "$dir")
rc=0
shells=()
while IFS= read -r f; do shells+=("$f"); done < <(git ls-files '*.sh' 'hooks/*' | grep -v '\.sample$')
pys=()
while IFS= read -r f; do pys+=("$f"); done < <(git ls-files '*.py')
if [[ $part == tests ]]; then
  shells=()
  pys=()
fi
if ((${#shells[@]})); then
  shellcheck -S warning -f gcc "${shells[@]}" || rc=1
fi
if ((${#pys[@]})); then
  ruff check --no-cache --quiet --config "$HERE/ruff.toml" --output-format concise "${pys[@]}" || rc=1
fi
if [[ $part != tests ]]; then
  python3 "$HERE/licence_headers.py" check . || rc=1
fi
tests=0
if [[ $name == cluster-build && $part != static ]]; then
  while IFS= read -r t; do
    tests=$((tests + 1))
    out=$(python3 "$t" 2>&1) || { echo "$out" | tail -20; echo "lint: FAILED $t"; rc=1; }
  done < <(git ls-files 'ops/*test_*.py' 'skills/*test_*.py')
fi
echo "lint $name: $([[ $rc -eq 0 ]] && echo clean || echo FAILED) (${#shells[@]} shell, ${#pys[@]} Python files$([[ $tests -gt 0 ]] && echo ", $tests ops test files"))"
exit $rc
