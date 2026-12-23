# CI: Forgejo Actions on defiant

Every push to a cluster repo's `master` on Forgejo and every pull request runs that repo's
`check-all.sh` (on defiant for `master`, in a VM for a pull request, "Checks in a VM" below): Spotless, PMD, tests and the 95%
coverage gate for the repo and every repo depending on it (the pre-push hook that did this locally
was removed 2026-11-15). The result
shows on the commit and the branch in Forgejo (Actions tab). A passing push to a library's
`master` also publishes that library's snapshot to the Forgejo Maven registry.

The six services also have a **deploy** workflow, started by hand: the repo → Actions → deploy →
**Run workflow** (choose deploy, rollback or list). It runs the repo's `deploy.sh` from CI's copy of
the cluster at that commit, so a deploy goes through the same check-all, release, smoke test and
automatic rollback as running `deploy.sh` yourself, without touching the `~/git/ai` checkouts.

| File | What |
|---|---|
| `check.yml` | The workflow; a copy is each repo's `.forgejo/workflows/check.yml`. Edit here, then copy to all 24. It starts on a push to `master` and on `pull_request_target`, for which Forgejo runs `master`'s copy of the file, never the pull request's own |
| `deploy.yml` | The deploy workflow (`workflow_dispatch`); a copy is `.forgejo/workflows/deploy.yml` in Ai-router, git-agent, spock, music-maker and ingest-watcher. Edit here, then copy to those five |
| `ci-deploy.sh` | What a deploy runs: refuses to restart the router or git-agent while git-agent has a tool run in flight (unless **force**), updates the CI copy, runs `<repo>/deploy.sh` (or `--rollback` / `--list`) |
| `ua-update.sh` | Refreshes one repo's understand-anything graph (`.ua`, not in git) with Claude Code headless and copies it to `~/git/ai/<repo>/.ua` |
| `understand-anything.version`, `install-ua-plugin.sh` | The plugin version CI uses (Renovate bumps it), and its installer and build |
| `ua-worker.sh`, `net.blantz.ua-worker.plist` | The `.ua` worker: takes the repos `ci-check.sh` queued and runs `ua-update.sh` for each, outside the runner |
| `ci-scope.sh` | Decides what a check builds, from the files changed since the last commit CI passed for the repo |
| `ci-env.sh` | Sourced by both: JDK, Node, no Gradle daemon, and the CI copy synced to the commit |
| `ci-check.sh` | What the job runs: updates the CI copy of the cluster, puts the repo at the pushed commit, runs `check-all.sh`, publishes a library snapshot |
| `ci-vm.sh`, `ci-vm-guest.sh` | A check of a commit that isn't on `master`: the part that runs its code, in a throwaway VM ("Checks in a VM" below) |
| `runner-config.yaml` | forgejo-runner config: label `defiant:host`, one job at a time, Forgejo over plain HTTP on :3000 |
| `net.blantz.forgejo-runner.plist` | launchd system daemon running the runner as brian |
| `install-runner.sh` | Writes the config and token, installs and starts the daemon |

## How a check runs

This is a check of a commit on `master`. For any other commit the parts that run its code
(`check-all.sh` in step 3, the ops tests in step 5, step 6) happen in a VM: "Checks in a VM" below.

1. Forgejo hands the job to the runner (`runs-on: defiant`, which the runner's `defiant:host`
   label runs on the Mac itself, no container).
2. The step calls `~/git/ai/cluster-build/ops/ci/ci-check.sh <repo> <commit>` (from the live
   checkout, so a change to it applies at once; nothing is built there).
3. `ci-check.sh` keeps its own clones of all 17 repos in `~/ai-env/ci/ai/`, never the live
   `~/git/ai` checkouts, whose `build/libs` jars the services run from. It fetches all of them,
   puts every repo on `origin/master` and the pushed repo on the pushed commit, removes untracked
   files (keeping ignored `build/`, `node_modules/`, `.gradle/` so builds stay incremental), and
   runs `check-all.sh <repo>`. A push to `build-logic` or `cluster-build` checks everything.
   forgejo-mcp is cloned from the `blantz` organization, every other repo from `ai` (`ci-env.sh`).
4. It sets its own environment, since launchd gives the runner almost none: SDKMAN's `current`
   JDK and no Gradle daemon (Node comes from the builds themselves: build-logic's
   `net.blantz.frontend-conventions` downloads a pinned Node) (a daemon started from the job's environment must not
   serve your own builds; the npm pushes failed that way once). reranker's tests use the live
   `reranker/.venv` through a symlink.
5. **Secrets and lint** (since 2026-12-03), for every push, before the build: `../secrets/scan.sh`
   (gitleaks on the push's commits, `../secrets/README.md`) and `../lint/lint.sh` (ShellCheck, ruff,
   and cluster-build's ops tests, `../lint/README.md`). Either failing fails the check; the build
   doesn't run.
6. **The mutation gate** (since 2026-12-03, `../mutation/gate.py changed`): when the check of a
   JVM repo passed and the push changed something it builds, PIT mutates only the main classes the
   push added or changed (since the commit CI last passed for the repo, from `ci-scope.sh <repo>
   <dir> <commit> --base`; else since where the commit left `master`; else its parent), with the
   repo's whole test set. Their score together must reach the repo's target (the tracking issue's,
   95% by default, 100% for mcp-api, mcpclient and mcpserver), or be no lower than those classes
   scored in the latest weekly full run. Otherwise the check fails, survivors listed by method, and
   nothing is published. It takes seconds in the libraries and a minute or two in the big apps
   (longer for a change to a huge class such as git-agent's `AppGenerator`).
7. If the check passed, the repo is one of the seven libraries (mcp-api, mcpclient, mcpserver,
   rag-common, cloud-chat, app-commons, frontend-protocols) and the push is to `master`, it runs that library's
   `publishAllPublicationsToForgejoRepository`, which publishes its `-SNAPSHOT` to
   `http://synology.blantz.net:3000/api/packages/ai/maven` with the credentials in
   `~/.gradle/gradle.properties`. A failed publish fails the job. Pull requests and other branches
   are never published. A release commit (a version without `-SNAPSHOT`) isn't published here either:
   it goes to Maven Central when its tag is pushed (`../release/README.md`).

8. If the check passed, the repo is an app that runs as a container (`IMAGES` in `ci-check.sh`:
   mealie-helper, music-maker, poster-maker, word-search, maze-maker, bible, spot-the-difference,
   trivia-quiz) and the push is to `master`, it runs that app's `jib` task: the image is built with
   no Docker on defiant and pushed to `synology.blantz.net:3443/ai/<app>`, tagged with the commit's
   short id and `latest` (build-logic's README, "Container image"; `results.log` gets
   `image pushed` or `IMAGE FAILED`). A failed push fails the job. Nothing is deployed:
   `ops/container-deploy.sh` does that, by hand. A push to build-logic or cluster-build builds no
   image; the app's own next push does.

## Checks in a VM (cluster-build#43)

A commit that isn't on `master` (a pull request's head, a pushed branch) was written by whoever
opened the pull request: git-agent's models, or Renovate's new dependency versions. Its tests,
build scripts and ops tests don't run on defiant, where the runner is `brian` with every credential
and the LAN. `ci-check.sh` decides from the fetched repo (is the commit an ancestor of
`origin/master`?), not from anything the workflow passes:

| The commit is | Runs |
|---|---|
| on `master` (your push, or a pull request you merged) | on defiant, as before |
| anything else | the secrets scan and the static lint (ShellCheck, ruff) on defiant, with this checkout's scripts: they read the commit, they don't run it. Then `ci-vm.sh`: cluster-build's ops tests, `check-all.sh` and the mutation gate in a VM |

The VM is a clone of git-agent's build sandbox image (`git-agent/deploy/sandbox`,
`git-agent-sandbox` in `tart list`), deleted when the check ends: Softnet networking (the internet
for Maven Central and npm; not the LAN, not defiant), a `build` user without sudo, no SSH keys,
tokens or `~/.gradle/gradle.properties`. It gets three folders, all read-only: CI's copy
(`~/ai-env/ci/ai`), this checkout's `ops/` and the weekly mutation runs. The guest copies each
repo's `.git` to its own disk and writes the files from it, so the build starts from what is
committed, reuses nothing an earlier pull request built, and leaves nothing behind. Every library
is built from source by the composite build, so the VM needs no registry credential.

- **Slower.** No build outputs are reused and the image's dependency cache is whatever
  `build-base-image.sh --warm` put there. Nobody waits for a pull request's check.
- **reranker and evals** test with the Mac's `.venv`: a pull request to either fails in the VM
  with a line saying so. Read the change, then `CI_TRUST=1 ops/ci/ci-check.sh <repo> <commit>` on
  defiant (it writes `results.log`, not Forgejo's status). A whole-cluster check leaves the two out.
- **The mutation gate's targets** come from a Forgejo issue the VM can't read: `ci-vm.sh` reads
  them on defiant (`gate.py targets`) and hands them in as `MUTATION_TARGETS`.
- **Size**: `CI_VM_CPUS` (8), `CI_VM_MEMORY_MB` (16384), `CI_VM_IMAGE` (`git-agent-sandbox`).
- A failure with exit 70 is the VM itself (no Tart, no image, no boot), not the commit.
- **The workflow file** is `master`'s for every check. The workflow starts on
  `pull_request_target`, for which Forgejo runs the base branch's `.forgejo/workflows/check.yml`
  rather than the pull request's (with `pull_request` it ran the pull request's own copy, on
  defiant, before `ci-check.sh` decided anything). A pushed branch would run the branch's copy, so
  only pushes to `master` start a check; a branch is checked once it is a pull request. A change
  to the workflow in a pull request takes effect when you merge it. The required check's name
  carries the event: `check / check (pull_request_target)` (`ops/forgejo/forgejo-setup.py protect`
  sets it).
- **Forks**: git-agent's forks have Actions off. The runner is registered for the whole Forgejo
  instance, so a fork with Actions on would run its own workflow on defiant; keep them off.

**Check output.** Each check's output is also saved as `~/ai-env/ci/logs/<repo>-<commit>.log`
(full commit id; kept 7 days), so it can be read on defiant without signing in to Forgejo. git-agent
reads a failed pull request check there to repair it (`git-agent.pulls.ci-logs`).

A repo is checked against the other repos' `master`, so a change that needs commits in two repos
fails until both are pushed; push the depended-on repo first.

**Knowledge graphs.** `.ua` (the understand-anything graph that code search and Claude read) is not
in git since 2026-11-15. After a green push to `master`, `ci-check.sh` queues the repo
(a file in `~/ai-env/ci/ua-queue.d`, a `.ua queued` line in `results.log`) and the job ends; the **`.ua` worker**
(`ua-worker.sh`, launchd login agent `net.blantz.ua-worker`, started while the queue directory isn't empty
and every 5 minutes) refreshes it outside the runner, so checks and deploys never wait for Claude. For
each queued repo (once per pass, however often queued; its file is removed before the refresh, so a push
during it queues it again, and no request is lost), in its own copy `~/ai-env/ci/ua/<repo>` at
`origin/master`, `ua-update.sh` runs Claude Code headless on the plugin's incremental update
(`hooks/auto-update-prompt.md`; no tokens when no class, function or import changed) and copies the
graph to `~/git/ai/<repo>/.ua`, where code search and Claude read it. A push that changes no source
file only moves the graph's commit. Result lines: `.ua ok`, `.ua skipped` (no graph or starting
commit, no token), `.ua needs /understand --full` (so much changed that the plugin won't update
incrementally), `.ua waiting (usage limit)` (Claude Code refused the run at the account's usage
limit; the worker tries the repo again 30 minutes later, and again until it runs) or `.ua FAILED`; Claude's output is in `~/ai-env/ci/ua-logs/<repo>.log`, the worker's
own in `~/ai-env/ci/ua-worker.log`. For a full rebuild, run `/understand --full` in
`~/git/ai/<repo>`: a graph there analysed more recently than the worker's copy replaces it on the
next refresh. It needs a long-lived Claude Code token (the runner has no login session): `claude
setup-token`, saved (mode 600) as `~/.config/claude/ci-oauth-token`.

**The plugin's version is pinned** (cluster-build#25): `understand-anything.version` names it,
Renovate proposes a bump from the plugin's GitHub releases (`ops/renovate/config.js`, its own PR),
and merging one is the update. `ua-update.sh` uses only the pinned version, passing its folder to
Claude Code with `--add-dir`; when that version isn't installed or built it runs
`install-ua-plugin.sh`, which updates the plugin through `claude plugin update`, builds it
(`pnpm install --frozen-lockfile` and the core's build, with Node 22: corepack's pnpm fails under
Node 26; `claude plugin update` installs the source only) and checks its structure extraction runs.
Each run's outcome goes to node exporter's textfile collector as `ua_update_*{repo, outcome}` (ok,
skipped, full-needed, limit, failed), and Grafana's "Code graph not updating" alert fires when a repo's
latest update needed a full rebuild or failed for an hour (Ai-router's and git-agent's graphs went
stale for weeks unnoticed before).

Install the worker once (a login agent, no sudo):

```bash
mkdir -p ~/ai-env/ci/ua-queue.d
cp ~/git/ai/cluster-build/ops/ci/net.blantz.ua-worker.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/net.blantz.ua-worker.plist
```

**What a check builds** (`ci-scope.sh`, since 2026-11-15). The push is compared with the last
commit CI passed for that repo (in `results.log`):

| The push changes | Checked |
|---|---|
| only docs and notes (`*.md`, `docs/`, `documentation/`, `.forgejo/`, `.gitignore`, `.ua/`, `.DS_Store`), a service's `deploy.sh` / `restart.sh` / `run.sh`, `deploy/`, `scripts/`; in cluster-build also `ops/`, `hooks/`, `config/`, `install-hooks.sh`, `deploy-all.sh` | nothing: `pass (no build change)` at once, no publish, no `.ua` refresh |
| build-logic's `net.blantz.frontend-conventions` only | Spock, mealie-helper and music-maker |
| anything else in build-logic | the seven apps (not the libraries or reranker, which don't use it) |
| anything else in cluster-build (`settings.gradle`, `build.gradle`, `check-all.sh`, the wrapper) | the whole cluster |
| anything else in another repo | that repo and the repos depending on it (`check-all.sh <repo>`) |

With no earlier pass to compare with, or one the push doesn't descend from (a pull request off an
older `master`), a repo gets its usual check. A **deploy** skips `deploy.sh`'s own checks when CI
already passed that commit (`SKIP_CHECKS=1`); otherwise it checks first, as before.

## Install (once)

1. Forgejo → Site Administration → Actions → Runners → **Create new runner** (name `defiant`).
   Copy the UUID and the token it shows.
2. `brew install forgejo-runner` (done on defiant 2026-11-14; Forgejo publishes only Linux
   binaries, Homebrew builds the macOS one).
3. `~/git/ai/cluster-build/ops/ci/install-runner.sh <UUID>`, then paste the token when asked. It
   writes `~/ai-env/forgejo-runner/config.yaml` and `token` (mode 600) and bootstraps
   `net.blantz.forgejo-runner` (sudo).
4. The runner shows as **Idle** in the Runners list. Log: `~/ai-env/forgejo-runner/runner.log`.
5. Commit and push each repo's `.forgejo/workflows/check.yml`. Each push is its first check.

The first check clones the 17 repos and builds from scratch (several minutes); later ones are
incremental.

## Operating

- Restart: `sudo launchctl kickstart -k system/net.blantz.forgejo-runner`. Stop:
  `sudo launchctl bootout system/net.blantz.forgejo-runner`.
- A stuck or broken CI copy: delete `~/ai-env/ci/ai` (or one repo in it); the next check
  re-clones.
- Run a check by hand, as the job does:
  `~/git/ai/cluster-build/ops/ci/ci-check.sh spock $(git -C ~/git/ai/spock rev-parse origin/master)`.
- Deploy by hand as the job does:
  `~/git/ai/cluster-build/ops/ci/ci-deploy.sh spock $(git -C ~/git/ai/spock rev-parse origin/master) deploy false`.
  Deploys wait behind any checks in the queue (one job at a time), and their result is a
  `deploy ok` / `deploy FAILED` line in `results.log`.
- Re-run a failed job: the job's page in Forgejo → **Re-run**.
- Results without a browser: every check appends a line (time, repo, commit, pass / FAIL, seconds)
  to `~/ai-env/ci/results.log`, plus a `published` (or `PUBLISH FAILED`) line after a library publish. The full output is on the job's page in Forgejo.
- The runner is brian on defiant. Only a commit on `master` has its code run there; anything else
  is checked in a VM ("Checks in a VM"). Forgejo has registration off and only your accounts,
  git-agent's and Renovate's can push or open a pull request; keep it that way.

## Later

- **Protect `master`**: done 2026-11-20 (`ops/forgejo/forgejo-setup.py protect`): merging a pull
  request needs `check / check (pull_request_target)` (`check / check (pull_request)` until
  2026-12-17; `protect --apply` moves a repo to the new name); direct pushes by brian stay allowed.
- **The pre-push hook**: removed 2026-11-15; CI is the check.
- **git-agent (#4)**: done 2026-11-20. Its PR scanner reads a failed check's saved output (above)
  and pushes a repair commit to the pull request. A pull request from git-agent's fork needs one
  approval of its first run in each repo; after that its runs start on their own.
