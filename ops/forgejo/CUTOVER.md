# GitBlit → Forgejo: the cutover (phase 2) and what follows (phase 3)

Do this after phase 1 ([MIGRATION.md](MIGRATION.md)) checked out. It takes about an hour, most of
it checking. The order matters: re-import while nothing is being pushed, then move the clones,
then git-agent.

## Phase 2: the switch

### 1. Freeze

- Push everything you have (`~/git/ai/changes.sh` lists uncommitted work).
- Make sure git-agent is idle (its status page, `http://defiant.blantz.net:8082/`: nothing
  running), since it pushes proposal branches to GitBlit.
- From here until step 6, push nowhere.

### 2. Final import

The phase 1 copies may be days old. Delete and re-import every repo, then verify:

```bash
cd ~/git/ai/cluster-build/ops/forgejo
export FORGEJO_TOKEN=<migration token>
./migrate-gitblit.py --gitblit-root "$ROOT" migrate --replace
./migrate-gitblit.py --gitblit-root "$ROOT" verify          # must end: N match, 0 differ
```

`--replace` deletes the phase 1 repos first, so make no settings in Forgejo before this step
(mirrors and forks come after).

### 3. Stop GitBlit

Package Center → GitBlit → Stop (don't uninstall: its data stays as the fallback). From now on a
push to `:29418` fails loudly instead of landing in the old server.

### 4. Move the clones

```bash
./rewrite-remotes.py --mapping mapping.tsv            # read the list
./rewrite-remotes.py --mapping mapping.tsv --apply
```

It repoints every checkout under `~/git` whose remotes point at GitBlit (the `ai/` repos and the
others such as `assorted/missionlog`), plus git-agent's bare caches under
`~/ai-env/git-agent-workspace/repos`. Remote names stay the same, so `origin/master` tracking
is unchanged. Checkouts on other machines: copy the script and `mapping.tsv` there and run it
the same way. Remotes on `repo.lantz.com:29418` or `fs.lantz.com:29418` (old names) are rewritten
only if you add `--gitblit-host repo.lantz.com --gitblit-host fs.lantz.com` and those repos are in
the mapping.

Then, in `~/.ssh/config`, add the `Host forgejo` block the script prints and later remove
`Host gitblit`. Check a clone:

```bash
cd ~/git/ai/spock && git fetch origin && git status -sb
```

### 5. git-agent

1. In `git-agent/src/main/resources/application.properties`, replace the `git-agent.repos.*` and
   `git-agent.new-repo-url-template` lines with the ones the script printed. Also the default in
   `GitAgentProperties.newRepoUrlTemplate`, and the URLs in git-agent's README, CLAUDE.md and
   `documentation/Git_Agent_MCP_Design.md` (Claude can do these edits).
2. Deploy git-agent (`./deploy.sh`). Its caches were repointed in step 4; if one still fetches from
   GitBlit, delete `~/ai-env/git-agent-workspace/repos/<repo>.git` and it re-clones.
3. The git-agent user on defiant connects as you (your default SSH identity), so your key from
   MIGRATION.md step 3 is what it uses until phase 3.

The router and Spock need nothing: they reach the repos only through git-agent.

### 6. GitHub mirror (master only)

1. On GitHub, create a fine-grained token: Repository access → the mirrored repos; Permissions →
   Contents: Read and write.
2. Add the mirrors (dry run first; it finds each repo's GitHub URL from the checkout's `github`
   remote):

   ```bash
   export GITHUB_TOKEN=<github token>
   ./forgejo-setup.py mirrors
   ./forgejo-setup.py mirrors --apply
   ```

   Each repo gets a push mirror with branch filter `master`, sync on every push and every 8 h.
   Other branches on GitHub are left as they are; only `master` is pushed.
3. Check one: Forgejo → repo → Settings → Mirror settings → **Synchronize now**, then compare the
   commit on GitHub.
4. `git pushall` (`git push origin && git push github`) is now redundant for `master`, and pushes
   other branches to GitHub, which you no longer want. Change it to plain `git push`:

   ```bash
   git config --global alias.pushall '!git push origin'
   ```

   (Or drop the `github` remotes from the checkouts.) Tell Claude, so its "push means pushall"
   memory follows.

**New repos and GitHub.** Nothing creates a GitHub repo, so nothing ever makes one public or
private for you. A push mirror only updates a repo that already exists on GitHub (GitHub has no
push-to-create, so a mirror to a missing repo just fails), and `forgejo-setup.py mirrors` only adds
mirrors for checkouts that already have a `github` remote. A new Forgejo repo (created in the web
UI, by push-to-create, or by git-agent's `create_app`) stays on Forgejo only, which is private
(registration off, sign-in required to view). To put one on GitHub:

1. Create it on GitHub yourself and **choose Private** explicitly: on the New repository page
   check the visibility radio rather than trusting the default, or
   `gh repo create <name> --private`.
2. Add the mirror: either `git remote add github https://github.com/blantz777/<name>.git` in the
   checkout and re-run `./forgejo-setup.py mirrors --apply` (with `GITHUB_TOKEN` set, and the
   repo added to that fine-grained token's repository access), or add it by hand in Forgejo →
   repo → Settings → Mirror settings → Push mirror, branch filter `master`.

### 7. Forgejo settings

| Where | Setting | Why |
|---|---|---|
| Site Administration → Configuration | check `DISABLE_REGISTRATION` and `REQUIRE_SIGNIN_VIEW` are on | the compose file sets both: only your accounts, nothing visible without login |
| Your settings → SSH keys | keys of every machine you push from | MIGRATION.md step 3 covered defiant |
| `docker-compose.yml` | `FORGEJO__repository__ENABLE_PUSH_CREATE_USER=true` | lets `git push` create a repo that doesn't exist yet, which `create_app`'s "push to a new remote" instructions rely on (otherwise create the repo in the web UI first) |
| Each repo → Settings → Units | turn off Wiki, Projects, Packages if unused | less clutter (or leave them) |
| Each repo → Settings → Branches | protect `master` only once CI exists (phase 3); done 2026-11-20 with `forgejo-setup.py protect` | |
| Organization settings | avatar and description per former GitBlit project | |
| Site Administration → Actions → Runners | nothing yet | phase 3 |

### 8. Check end to end

- `cd ~/git/ai/spock && git commit --allow-empty -m test && git push`: it lands in Forgejo, and
  `master` shows up on GitHub (push mirror). Reset afterwards if you like.
- Spock: open a project (repo list, a file), make an Apply to branch, see the
  `git-agent/apply/…` branch in Forgejo, then Discard it.
- git-agent `git_ls_tree` with no ref still lists its repos.
- The **git-agent branches** dialog in Spock lists branches from Forgejo.

### 9. Clean up

- `docker-compose.yml`: remove `FORGEJO__security__IMPORT_LOCAL_PATHS=true` and the `/gitblit`
  volume, then recreate the project.
- Forgejo → Settings → Applications: delete the `migration` token.
- **Backups:** add `/volume1/docker/forgejo` to Hyper Backup (stop the container for a consistent
  copy, or run `docker exec -u git forgejo forgejo dump -f /data/dump.zip` before the backup).
- After two to four weeks without needing it: export GitBlit's data folder to a backup and uninstall
  GitBlit. Optionally move Forgejo's SSH to 29418 then (`ports: "29418:22"`, `SSH_PORT=29418`)
  and re-run `rewrite-remotes.py` with the new port.
- **Done 2026-11-20** (cluster-build#4): every repo in `mapping.tsv` is on Forgejo and no clone
  points at GitBlit. GitBlit (a Container Manager container, not a package) was stopped; its `data`
  and `config` folders are archived in `/volume1/docker/gitblit/gitblit-retired-2026-11-20.tgz`
  (3.6 GB, 138 repositories, mode 600; its SSH host keys left out), the container deleted, and the
  `gitblit` alias dropped from `~/.ssh/config`. Forgejo's SSH stays on 2222: every remote, git-agent's
  `git-agent.repos.*`, CI and `create_app`'s template use it, and 29418 would gain nothing.

### Afterwards: the `ai` organization (2026-11-14)

The 15 cluster repos moved from `brian/` to a private organization `ai`
(`ssh://git@synology.blantz.net:2222/ai/<repo>.git`) through Forgejo's transfer API. A transfer keeps
history, push mirrors (still `master` → GitHub), Actions and statuses. Old web URLs redirect, but
**git over SSH does not**: `brian/<repo>` answers "Cannot find repository". So every clone was
repointed (`git remote set-url`): the `~/git/ai` checkouts, the CI copies in `~/ai-env/ci/ai`, and
git-agent's caches; git-agent's `git-agent.repos.*`, `ci-check.sh` and `mapping.tsv` (local) were
updated. A checkout on another machine needs
`git remote set-url origin ssh://git@synology.blantz.net:2222/ai/<repo>.git`. Your other repos and
create_app's new apps stay under `brian/`.

## Phase 3: what Forgejo enables (separate work)

Items 2 and 3 are planned in detail, with the 2026-11-15 decisions, in
[PULL_REQUESTS.md](PULL_REQUESTS.md).

Each of these is its own piece of work, not part of the move.

1. **CI (enhancement #6).** Built 2026-11-14: [`../ci/README.md`](../ci/README.md). A
   `forgejo-runner` launchd daemon on defiant (label `defiant:host`, one job at a time,
   registered with `http://synology.blantz.net:3000`), and every repo's
   `.forgejo/workflows/check.yml` runs `ci-check.sh`, which runs `check-all.sh <repo>` in a CI copy
   of the cluster (`~/ai-env/ci/ai`), never the live checkouts. Later: protect `master` to require
   the check (the pre-push hook was removed 2026-11-15).
2. **git-agent works from forks (part of #4). Done 2026-11-20** (PULL_REQUESTS.md phases A–E).
   Create a `git-agent` Forgejo user with its own
   SSH key and token, run `./forgejo-setup.py forks --apply` (read access plus a fork of each repo
   git-agent knows), then change git-agent to fetch from the upstream repo and push proposal
   branches to its fork. Proposal branches then never touch your repos (or their mirror). (The
   nightly prune, `git_for_each_ref` and `git_push_delete` were retired instead: the PR scanner
   deletes a fork branch once its pull request is merged or closed.)
3. **git-agent opens pull requests (#4). Done 2026-11-20.** After pushing to its fork, git-agent opens a PR into
   `ai/<repo>` through Forgejo's API, waits for the CI result, and on a failure feeds the
   output back to the coder and pushes again. Spock can then list git-agent's open PRs.
