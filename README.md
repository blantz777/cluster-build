# cluster-build

The umbrella build and shared tooling for the private AI cluster repos in `~/git/ai`. It holds:

- the Gradle composite build that builds every Java repo together;
- `check-all.sh` and the git hooks (pre-push check, post-commit code re-index);
- the canonical cluster topology file, `config/cluster.properties`;
- the shared launchd restart script, `ops/restart-service.sh`;
- deploy safety: `ops/activate.sh` (releases, restart, smoke test, automatic rollback),
  `ops/release.sh`, `ops/smoke.sh`, `ops/mcp-tools.py`, and `deploy-all.sh`;
- `ops/claude-local`, which runs Claude Code on the cluster's local models through the router;
- `ops/forgejo/`, moving the git server from GitBlit to Forgejo on the Synology: compose file,
  migration and cutover scripts, `MIGRATION.md` and `CUTOVER.md` (cutover done 2026-11-14);
- `ops/ci/`, CI on Forgejo Actions: the defiant runner (launchd), `ci-check.sh` and the
  `check.yml` workflow every repo carries in `.forgejo/workflows/`;
- `workspace-CLAUDE.md`, the versioned copy of `~/git/ai/CLAUDE.md` (the workspace map Claude Code
  reads), since `~/git/ai` isn't a repo. Copy it here whenever the original changes;
- the architecture overview of the whole cluster, `docs/private-ai-cluster.html`: hosts, request
  and routing flow, RAG, build dependencies, configuration and deploys, with diagrams.

It is for local development and deploys only. Every repo still builds, tests and publishes on its
own; this build just lets one command build them together.

## Composite build

`settings.gradle` includes each sibling repo that exists (`../mcp-api`, `../mcpclient`,
`../mcpserver`, `../frontend-protocols`, `../rag-common`, `../cloud-chat`, `../mcpsample`,
`../Ai-router`, `../git-agent`, `../ingest-watcher`, `../spock`, `../mealie-helper`). Inside this
build, Gradle substitutes every `com.lantz:*` dependency with the sibling's source. That means no
publish round trip, no build order to get right, and no stale library jar.

```bash
./gradlew checkAll              # Spotless, PMD, tests and coverage in every Java repo
./gradlew :ai-router:bootJar    # any task of any included build
./gradlew publishLibraries      # publish the six library snapshots to the Forgejo Maven registry
```

A repo built on its own (outside this build) resolves `com.lantz:*` snapshots from the `ai` org's
Maven registry on Forgejo (`http://synology.blantz.net:3000/api/packages/ai/maven`), with
`forgejoMavenUser` and `forgejoMavenToken` from `~/.gradle/gradle.properties`. CI publishes a
library's snapshot after a passing push to its master; `publishLibraries` is for doing it by hand.

## check-all.sh

It checks the named repos plus every repo that depends on them:

```bash
./check-all.sh                  # the whole cluster, including reranker's pytest suite
./check-all.sh mcpserver        # mcpserver, mcpsample, git-agent and ai-router
./check-all.sh rag-common       # rag-common, ingest-watcher and ai-router
./check-all.sh reranker         # reranker's pytest suite (same 95% gate) from its .venv
```

The dependents map is the `dependents()` function in the script. Add a repo there when one starts
depending on another. Every Java repo enforces LINE ≥ 0.95 and BRANCH ≥ 0.95 coverage. The
`deploy.sh` scripts call `check-all.sh` before they build.

## Git hooks

`./install-hooks.sh` copies `hooks/pre-push` and `hooks/post-commit` into each repo's `.git/hooks`.
Before a push, the pre-push hook runs `check-all.sh <repo>`. To skip it once, use `git push
--no-verify`. After a commit, the post-commit hook asks the router on this machine (`POST
localhost:8080/api/code/index`) to re-index its code search, in the background; it never fails the
commit, and without it the router's 10-minute sweep catches up. Re-run the installer after changing
a hook or moving the repos, because the installed copies are files, not links.

## config/cluster.properties

This file is the single place for cluster topology:

- the Ollama node URLs (`cluster.ollama.*`);
- the model for each role (`cluster.model.*`);
- `num_ctx` for each model (`cluster.num-ctx.*`);
- the URLs and ports of the other services (Qdrant, reranker, Whisper, SearXNG, git-agent, Spock,
  mealie-helper).

`Ai-router/deploy.sh` installs it on defiant as `~/ai-env/cluster/cluster.properties`, and
`ingest-watcher/deploy.sh` copies it to mini3 as `~/cluster/cluster.properties`. The router, git-agent, Spock, mealie-helper and
ingest-watcher import that file last, so it overrides their built-in defaults. To move a host or
swap a model, edit it and restart; no rebuild is needed. Every client of the same Ollama model must
send the same `num_ctx`, or Ollama reloads the model.

## Deploys: releases, smoke test, rollback

Each service's `deploy.sh` checks and builds, then calls `ops/activate.sh <service> <jar>`:

1. **Release.** `ops/release.sh` copies the jar to `<home>/releases/<yyyyMMdd-HHmmss>-<commit>.jar`
   (`-dirty` when the repo had uncommitted changes), marks it current, and puts it where `run.sh`
   starts it, by rename, so the running JVM keeps its own file until the restart. The newest 3 are
   kept; the first deploy also keeps the jar that was running, as `…-pre.jar`.
2. **Restart** through the service's `restart.sh` (launchd, then the health URL).
3. **Smoke test.** `ops/smoke.sh <service>`:

   | Service | Checks |
   |---|---|
   | router | `/api/status`; a one-word chat on the fast model; `/mcp` lists git-agent's 13 tools |
   | git-agent | health UP with the Ollama component UP; `/mcp` lists all 13 tools |
   | spock | health; the page; `/api/repos` lists repos (through the router and git-agent) |
   | mealie-helper | health; the page; `/api/config` |
   | ingest-watcher | `/ingest/status`; `/ingest/access` ok (staging writable: Full Disk Access) |

4. **On a failure** the previous release goes back in, is restarted and smoke-tested, and the deploy
   exits 1 saying whether the old one passed.

| Service | Home (releases in `<home>/releases`) | Active jar |
|---|---|---|
| router | `~/ai-env/router` | `ai-router-0.0.1-SNAPSHOT.jar` |
| git-agent | `~/ai-env/git-agent` | `git-agent-0.0.1-SNAPSHOT.jar` |
| spock | `~/ai-env/spock` | `spock-1.0.0.jar` |
| mealie-helper | `~/ai-env/mealie-helper` | `mealie-helper-1.0.0.jar` |
| ingest-watcher | mini3 `~/ingest` (`release.sh` runs there over ssh) | `lib/ingest-watcher-0.0.1-SNAPSHOT.jar` |

```bash
~/git/ai/spock/deploy.sh --list        # releases kept, * = current
~/git/ai/spock/deploy.sh --rollback    # previous release, restart, smoke test (again to go further back)
ops/smoke.sh router                    # smoke-test a running service by hand
./deploy-all.sh                        # one check-all, then every service in order
./deploy-all.sh git-agent router       # only these
```

`deploy-all.sh` runs one `check-all.sh` for everything the chosen services are built from, then each
`deploy.sh` with `SKIP_CHECKS=1` in the order git-agent, router (it lists git-agent's tools only when it
connects), Spock (reads repos through the router), mealie-helper, ingest-watcher. It stops at the first
failure; that service was rolled back, the ones after it are untouched. reranker isn't covered (Python,
edited in place). Redirect deploy output to a file; never pipe it.

## ops/restart-service.sh

This is the shared restart that every service's `restart.sh` calls:

```bash
ops/restart-service.sh <launchd-label> <health-url> [process-pattern] [fallback-command]
```

How it restarts depends on how the service is installed:

- **System daemon** (`/Library/LaunchDaemons`): it runs `sudo -n launchctl kickstart -k` when
  passwordless sudo is available. Otherwise it sends SIGTERM to the service's own process, and
  launchd's KeepAlive starts it again.
- **Login agent** (`~/Library/LaunchAgents`): it runs `launchctl kickstart -k gui/<uid>/<label>`.
- **Neither installed:** it runs the fallback command if one is given.

It then waits for the old process to exit and for the health URL to answer (180 s by default; set
`RESTART_TIMEOUT` to change it). Redirect its output to a file rather than piping it.

## ops/claude-local

Runs Claude Code with the router as its backend and a local model (brainiac, `gpt-oss:120b`, by
default) doing all the work. Nothing leaves the LAN.

```bash
ln -s ~/git/ai/cluster-build/ops/claude-local ~/bin/claude-local   # once
claude-local                                   # interactive, in the current directory
claude-local -p "add a test for Parser and run the build"
CLAUDE_LOCAL_MODEL=coder claude-local          # another role alias or served model
claude-local --cluster                         # Mode B: plus git-agent, web and code search
```

It keeps Claude Code's request small: no MCP servers, and only the Bash, Read, Write, Edit, Glob
and Grep tools. That brings the request from about 32k tokens to about 4.7k. It also caps output at
8192 tokens and tells Claude Code a window 10k larger than the model's real 32k. Claude Code
compacts once the prompt passes the window minus the output cap minus about 13k. With these
settings that happens at about 21.5k, which leaves room for a full answer in the real window.

The router reports each prompt's real token count, so Claude Code knows when to compact. When a
model refuses an over-long prompt, the router returns Anthropic's "prompt is too long" error.

Environment overrides:

| Variable | Default |
|---|---|
| `CLAUDE_LOCAL_URL` | `http://defiant.blantz.net:8080` |
| `CLAUDE_LOCAL_MODEL` | `brainiac` |
| `CLAUDE_LOCAL_CONTEXT` | `32768` (the model's real `num_ctx`) |
| `CLAUDE_LOCAL_OUTPUT` | `8192` (the router's `cluster.tools.native.num-predict`) |
| `CLAUDE_LOCAL_TOOLS` | `Bash,Read,Write,Edit,Glob,Grep` |
| `CLAUDE_LOCAL_MCP_OUTPUT` | `8000` (`MAX_MCP_OUTPUT_TOKENS`: a larger MCP result is saved to a file) |
| `CLAUDE_LOCAL_CLUSTER_SKIP` | `generate_image,get_weather_forecast` (router tools `--cluster` leaves out) |

### Mode B: `--cluster`

`--cluster` adds the router's MCP server (`/mcp`, as `private-cluster`): git-agent's tools
(`review_file`, `add_unit_tests`, `fix_issue`, `generate_with_plan`, the `git_*` tools…), plus
`web_search`, `fetch_page` and `search_code`. The local model can then hand the long, multi-model
jobs to git-agent.

- **They work on the git server, not this folder.** Every git-agent tool takes a ref such as
  `spock:master:src/main/java/…/Foo.java`. The launcher tells the model this folder's repo (the
  origin URL's name) and branch. Push your work before asking for a review of it; results come
  back as `git-agent/…` branches.
- **Long calls.** The server entry has `"timeout": 10800000` (3 hours). Claude Code otherwise
  aborts an MCP call that sends nothing for 5 minutes, and git-agent sends no progress (SSE
  keepalives don't count). `create_app` took 51 minutes for a backend and a frontend, before it
  built and repaired its output. The router's limits to git-agent are 3 hours too.
- **Cost.** The tools add about 5.8k tokens to every request on brainiac (5.3k measured for 13
  tools, before `create_app` and `enhance_app` were included), leaving about 11k before
  compaction. Leave out more with `CLAUDE_LOCAL_CLUSTER_SKIP`.
- **Large results.** A tool result over 8,000 tokens is saved to a file, which the model reads
  with `Read` (a 7-file `deep_code_review` returns ~38k characters, about 9k tokens). brainiac
  doesn't refuse an over-long prompt, so without the cap a 25-file review would silently overflow
  the 32k window. Ask for narrow refs: a package rather than the whole repo.
- **Permissions.** Nothing is allow-listed: approve each git-agent call: a run can take many minutes,
  and `fix_issue`, `add_unit_tests`, `generate_with_plan` and `git_apply_files` push a branch.

Keep Claude Code's permission prompts on with local models. The measurements and design are in
`Ai-router/documentation/pending/Claude_Code_Frontend_Design.md`.
