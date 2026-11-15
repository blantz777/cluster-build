# Enhancement #4: git-agent works through pull requests

Plan, 2026-11-15. Not started. This is phase 3 items 2 and 3 of [CUTOVER.md](CUTOVER.md), with the
decisions made on 2026-11-15.

## What changes for you

Today a write-back tool pushes a `git-agent/<tool>/<branch>/<run>` branch to `ai/<repo>` and you
merge or delete it by hand. Afterwards:

- Every write-back tool (`fix_issue`, `document_file`, `add_unit_tests`, `generate_with_plan`, and
  Spock's Apply, `git_apply_files`) pushes to **git-agent's own fork** and opens a **pull request**
  into `ai/<repo>`, against the branch it started from. Your repos never get proposal branches.
- The call **returns right away**. A model tool answers "job accepted" with a job number and does
  its work in the background; Spock's Apply (no model, seconds) answers with the PR's link. You
  follow along through Forgejo's PR emails and git-agent's status page.
- If git-agent is already running a job, the call is **refused at once** ("busy with job N"),
  instead of waiting. Read-only tools (reviews, Spock's file reads) are never refused.
- **CI runs on every PR** (the existing `check.yml` already triggers on `pull_request`). If it fails,
  git-agent repairs the PR itself in the background.
- To ask for changes, **review the PR in Forgejo**: submit a review with **Request changes**
  (inline comments plus an overall note), or write a comment starting with `/git-agent`. git-agent
  picks it up within a few minutes, pushes a new commit, and replies on the PR, comment by comment.
  The same "revise" is in Spock and available as an MCP tool.
- **You merge.** Never git-agent (no auto-merge). `master` requires the CI check for a PR merge;
  your own direct pushes to `master` keep working as now.
- Spock's "git-agent branches" dialog becomes a list of **git-agent's open PRs**.
- `create_app` and `enhance_app` don't change: their repos (under `brian/`) have no upstream yet.

## How it fits together

```
 you / Spock / Claude ──► git-agent tool ──► job (background, one at a time)
                                               │  clone ai/<repo> (read), change, build
                                               ▼
                                   push git-agent/<repo>:<branch>  (the fork)
                                               │
                                               ▼
                               PR  git-agent:<branch> → ai/<repo>:<base>
                                               │
              Forgejo Actions (defiant runner) runs check.yml → status on the PR
                                               │
     ┌──────────── scanner in git-agent, every 5 min, only when idle ───────────┐
     │ CI failed on the newest commit, not yet attempted → repair job           │
     │ new "Request changes" review or "/git-agent" comment → revise job        │
     │ PR merged or closed → delete the fork's branch                           │
     └───────────────────────────────────────────────────────────────────────────┘
                                               │
                                       you review, merge
```

There is no webhook: Forgejo never calls git-agent. The scanner reads everything it needs from the
PRs, so a restart, deploy or rollback of git-agent loses nothing and repeats nothing.

## Phase A: Forgejo setup (mostly you, with scripts)

1. **The `git-agent` user.** Site Administration → User accounts → Create: login `git-agent`, email
   `git-agent@blantz.net` (the commit email since 2026-11-15, so Forgejo links its commits to the
   account), a random password you keep, "must change password" off. It's an ordinary user, not an
   admin.
2. **Its SSH key.** On defiant: `ssh-keygen -t ed25519 -f ~/.ssh/id_git_agent -C git-agent@defiant
   -N ""`, then add the `.pub` to the git-agent account (sign in as it, or Site Administration →
   the user). git-agent's `git-agent.ssh-key` then points at it, so its pushes are its own, not yours.
3. **Read access to `ai`.** In the `ai` organization, a team `git-agent` with **Read** on all
   repositories ("all repositories" also covers repos added later) and the git-agent user in it.
   This replaces the per-repo collaborator step in `forgejo-setup.py forks`.
4. **Its API token.** Signed in as git-agent: Settings → Applications → token `git-agent` with
   scopes `write:repository` (forks, PRs, comments) and `read:organization`. Save it as
   `~/ai-env/git-agent/forgejo-token`, mode 600. Claude never prints it.
5. **Forks.** `./forgejo-setup.py forks --apply` (updated for the `ai` org and the team) forks each
   repo in `git-agent.repos.*` to `git-agent/<repo>`.
6. **CI on a fork's PR.** Open one test PR from a fork by hand and check that `check / check
   (pull_request)` runs and reports. Forgejo may hold Actions on PRs from forks until approved;
   if it does, either approve the git-agent user's runs once in the repo settings (if offered) or
   make the team **Write** instead of Read (git-agent still never pushes to `ai/`; it only needs the
   runs to start). Decide when we see it.
7. **Branch protection on `master`** (each of the 15 repos; a script does it through the API):
   require the status check `check / check (pull_request)` before merging a PR; pushes stay allowed
   for you (push whitelist: brian), so your direct pushes and the GitHub mirror are unaffected.
8. **Email.** Check Forgejo can send mail (Site Administration → Configuration → Mailer; a test
   mail), and in your settings → Notifications, email on "all". Then **Watch** the `ai` repos (or
   the org) so new PRs and comments on them email you.

## Phase B: git-agent opens PRs (background jobs)

New pieces in git-agent:

- **`ForgejoClient`**: the few API calls, with the token from `git-agent.forgejo.token-file`:
  create a PR (`POST /repos/ai/{repo}/pulls`, `head: "git-agent:<branch>"`), get a PR, list open
  PRs by git-agent, commit status of a SHA, reviews and their comments, issue comments, post a
  comment, close a PR, delete a fork branch.
- **Fork remotes.** `GitWorkspace` clones from `ai/<repo>` as now (read), and pushes the proposal
  branch to a second remote, `fork` = `git-agent/<repo>`. Branch names stay
  `git-agent/<tool>/<base>/<run>`.
- **`JobRunner`**: one background job at a time. A write-back tool call checks it's idle, starts the
  job, and returns `Job 12 accepted: fix_issue on spock:master. A PR will be opened when it's done;
  status at http://defiant.blantz.net:8082/`. When busy it returns an error naming the running job.
  The status page shows jobs (in flight and recent) the way it shows tool runs now, with the PR
  link once there is one.
- **The PR.** Title from the tool and target (`fix_issue: null department in EmployeeService`),
  description = today's report (plan, critics, build result, the `[does-not-compile]` /
  `[max-retries]` notes), plus a hidden marker `<!-- git-agent job=12 tool=fix_issue -->`.
  A build that failed locally still opens the PR (titled `[does-not-compile]`), so CI and the
  repair loop can work on it.
- `git_apply_files` (Spock's Apply) runs inline, since it takes seconds: it opens the PR and returns
  its link and number in its JSON.

## Phase C: the scanner, CI repair and revisions

- **`PullRequestScanner`** (`git-agent.pulls.scan-interval`, default 5 min; `git-agent.pulls.enabled`):
  if a job is running, it skips the scan. Otherwise it lists git-agent's open PRs in `ai/*` and starts
  at most **one** job, the one waiting longest:
  - **CI repair**: the PR's newest commit has a failed check and git-agent hasn't answered that
    SHA yet. The job takes the CI log's failure (from the commit status's target URL, or
    `~/ai-env/ci/results.log` and the runner's log), feeds it to the coder like a build failure
    (the same repair machinery as `create_app`: test-only repair, import fixer, undo a worse
    round), pushes a commit, and comments.
  - **Revise**: a submitted review with **Request changes**, or a comment starting with
    `/git-agent`, newer than git-agent's last reply.
  - **Merged or closed**: delete the fork's branch (this replaces the nightly prune of
    `git-agent/*` branches).
- **The revise job** gathers the PR's diff, the original task (from the description), your review
  and its inline comments (each with file and line), and earlier rounds' comments. It merges the
  base branch in first if it moved (a conflict it can't resolve becomes a comment, not a guess).
  The planner picks the files (normally ones already in the PR or named by a comment; a new file
  when asked), the coder rewrites them, the local build runs, and git-agent **adds a commit** (no
  force push, so you can review only what changed). Then it replies on the PR: what it did for each
  comment, or why not.
- **Markers instead of state.** Every git-agent reply carries a hidden marker naming what it
  answered (`<!-- git-agent answered=review:41 -->`, `…=comment:88`, `…=ci:<sha>`). The scanner
  compares those with the PR's reviews, comments and statuses; nothing is stored in git-agent.
- **Caps.** At most 5 git-agent rounds (repairs plus revisions) per PR, counted from its markers.
  At the cap it comments once that it's stopping and leaves the PR alone until a new `/git-agent`
  comment, which starts the count again.
- **`revise_pr(repo, pr, instructions)`** MCP tool: the same revise job, started from Claude or
  Spock, with the instructions standing in for a review. Refused when busy, like the others.

## Phase D: Spock

- The git-agent branches dialog becomes **git-agent's pull requests**: a new tool
  `git_list_pulls` (named like the other plumbing tools so chat keyword matching never picks it)
  returns open PRs with repo, number, title, base, CI state, review state, last update and link.
- Each PR row: open in Forgejo, **Revise** (a text box → `revise_pr`), **Close** (closes the PR
  and deletes the fork branch; `git_close_pull`, replacing Delete/`git_push_delete`).
- **Apply** opens a PR; the reply shows its link. The "branch only" option is not kept: everything
  goes through a PR (decided 2026-11-15).

## Phase E: cut over and clean up

- Existing `git-agent/*` branches on `ai/` repos: list them; merged ones are deleted, unmerged ones
  you decide on (Spock's current dialog still works until phase D lands).
- Retire `ProposalBranchPruner` and `git_push_delete`, or keep the pruner one more release for the
  old branches.
- Docs: git-agent's README, CLAUDE.md and design doc; the workspace CLAUDE.md (git server
  paragraph); `CUTOVER.md` phase 3; `ops/ci/README.md` (PR checks, branch protection); Spock's
  README.

## Configuration (new)

| Property | Default | |
|---|---|---|
| `git-agent.forgejo.url` | `http://synology.blantz.net:3000` | API base |
| `git-agent.forgejo.token-file` | `~/ai-env/git-agent/forgejo-token` | git-agent's token (600) |
| `git-agent.forgejo.org` / `.fork-owner` | `ai` / `git-agent` | upstream org, fork owner |
| `git-agent.ssh-key` | `~/.ssh/id_git_agent` | was blank (your default key) |
| `git-agent.pulls.enabled` | `true` | the scanner |
| `git-agent.pulls.scan-interval` | `PT5M` | |
| `git-agent.pulls.max-rounds` | `5` | repairs plus revisions per PR |
| `git-agent.pulls.trigger` | `/git-agent` | comment prefix that asks for a revision |

## Testing

- Unit tests as for every git-agent change: `ForgejoClient` against a stub HTTP server, the
  scanner's decisions from recorded PR JSON (which PR, which job, markers, caps, busy skip), the
  job runner's busy rule, the revise prompt's contents. The 95% coverage gate holds.
- End to end on a real repo after phase A: `fix_issue` on a small Spock file → job accepted → PR
  appears, email arrives, CI runs → a Request changes review → git-agent's commit and reply → a
  deliberately broken change → CI fails → repair commit → merge by you → fork branch deleted.

## Order and size

| Phase | Who | Rough size |
|---|---|---|
| A. Forgejo setup | you (steps 1–4, 6, 8), scripts (5, 7) | an hour |
| B. PRs from jobs | Claude | the biggest piece: client, fork push, job runner, five tools changed |
| C. Scanner, CI repair, revise | Claude | second biggest |
| D. Spock | Claude | small |
| E. Cut over, docs | Claude, you deciding on old branches | small |

A can start any time; B needs A's steps 1–5 done. C builds on B. D needs B (`git_list_pulls`) and C
(`revise_pr`).

## Still to decide

- Phase A step 6, if Forgejo holds fork PRs' Actions: approve git-agent or give it Write.
- Labels on git-agent's PRs (`git-agent`, `ci-failing`, `needs-you`) to make the PR list
  scannable: optional, cheap to add in C.
