#!/bin/bash
# Lints one cluster repo's scripts; every CI check runs it (ops/ci/ci-check.sh), whatever the push
# changed, since these scripts deploy and run everything but no build reads them.
#   lint.sh <repo-dir>
# - ShellCheck (warnings and errors) on the tracked *.sh files and git hooks.
# - ruff with ruff.toml here (bugs, not style) on the tracked *.py files.
# - In cluster-build, the ops tests too: every ops/**/test_*.py and skills/**/test_*.py, each on
#   its own.
# Exit 0: clean; 1: a finding or a failing test; 2: usage or a tool missing.
set -uo pipefail
dir=${1:?usage: lint.sh <repo-dir>}
HERE=$(cd "$(dirname "$0")" && pwd)
export PATH=/opt/homebrew/bin:$PATH
for tool in shellcheck ruff; do
  command -v $tool >/dev/null || { echo "lint: $tool isn't installed (brew install $tool)" >&2; exit 2; }
done
cd "$dir" || exit 2
name=$(basename "$dir")
rc=0
shells=()
while IFS= read -r f; do shells+=("$f"); done < <(git ls-files '*.sh' 'hooks/*' | grep -v '\.sample$')
pys=()
while IFS= read -r f; do pys+=("$f"); done < <(git ls-files '*.py')
if ((${#shells[@]})); then
  shellcheck -S warning -f gcc "${shells[@]}" || rc=1
fi
if ((${#pys[@]})); then
  ruff check --no-cache --quiet --config "$HERE/ruff.toml" --output-format concise "${pys[@]}" || rc=1
fi
tests=0
if [[ $name == cluster-build ]]; then
  while IFS= read -r t; do
    tests=$((tests + 1))
    out=$(python3 "$t" 2>&1) || { echo "$out" | tail -20; echo "lint: FAILED $t"; rc=1; }
  done < <(git ls-files 'ops/*test_*.py' 'skills/*test_*.py')
fi
echo "lint $name: $([[ $rc -eq 0 ]] && echo clean || echo FAILED) (${#shells[@]} shell, ${#pys[@]} Python files$([[ $tests -gt 0 ]] && echo ", $tests ops test files"))"
exit $rc
