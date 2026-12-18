# Script lint (since 2026-12-03)

`lint.sh <repo-dir>` lints a repo's scripts; every CI check runs it, whatever the push changed:

- **ShellCheck** at warning level on the tracked `*.sh` files and git hooks. Silence a false
  positive with `# shellcheck disable=SCxxxx # why` on the line before.
- **ruff** with `ruff.toml` (pyflakes, import and syntax errors, bugbear, pylint errors; not style)
  on the tracked `*.py` files. The config is pinned here so a personal ruff config doesn't change it.
- **The ops tests** in cluster-build: every `ops/**/test_*.py`, each run on its own. CI used to skip
  them, since no build reads `ops/`.

`LINT_PART=static` runs only ShellCheck and ruff, `LINT_PART=tests` only the ops tests: a CI check
of a commit that isn't on `master` does the first on defiant and the second in a VM
(`../ci/README.md`, "Checks in a VM").

Install the tools with `brew install shellcheck ruff`.
