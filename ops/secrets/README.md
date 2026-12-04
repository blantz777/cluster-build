# Secrets scan (since 2026-12-03)

The GitHub mirrors of the cluster repos are public, so a key, token or password must never reach
Forgejo's `master`. `scan.sh <repo-dir> <git log range>` runs gitleaks on the commits in the range
and fails on a finding; values are redacted, the report gives file, line and rule.

- **Pre-push hook** (`../../hooks/pre-push`, installed in every repo by `install-hooks.sh`): scans the
  commits being pushed and refuses the push. `git push --no-verify` skips it (don't).
- **CI** (`../ci/ci-check.sh`): every check scans the push's commits first; a finding fails the check
  before anything is built or published (git-agent's pushes don't run the hook).
- **Rules**: `gitleaks.toml` (gitleaks' own rules). `~/.config/gitleaks/private.toml` (0600, never
  committed) extends it with rules that would leak something themselves, such as the owner's email;
  `scan.sh` uses it when it exists.
- **`gitleaksignore`**: old findings already dealt with (the revoked GitHub token and the LAN-only
  Mealie token in Ai-router's and mealie-helper's history), by fingerprint.
- A real finding: take the secret out of the commits (rewrite them before pushing), put it in
  `~/.config/ai-secrets/<property>`, and revoke it if it was ever pushed.
