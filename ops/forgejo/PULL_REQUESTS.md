# Enhancement #4: git-agent works through pull requests

Plan, 2026-11-15. Not started. This is phase 3 items 2 and 3 of [CUTOVER.md](CUTOVER.md), with the
decisions made on 2026-11-15 (revised the same day: a job queue instead of refusing when busy).

## What changes for you

Today a write-back tool pushes a `git-agent/<tool>/<branch>/<run>` branch to `ai/<repo>` and you
merge or delete it by hand. Afterwards:

- Every write-back tool (`fix_issue`, `document_file`, `add_unit_tests`, `generate_with_plan`, and
  Spock's Apply, `git_apply_files`) pushes to **git-agent's own fork** and opens a **pull request**
  into `ai/<repo>`, against the branch it started from. Your repos never get proposal branches.
- The call **returns right away** with a job number: the work goes into git-agent's **job queue**
  and runs in the background, one job at a time, in order. You can send several in a row; each
  answers "job 14 queued, 2 ahead of it". Your jobs run ahead of the ones the scanner queues. Spock's Apply (no model, seconds) still runs at once
  and answers with the PR's link. You follow along through Forgejo's PR emails and git-agent's
  status page.
- **The status page shows the queue**: the running job, then the waiting ones in order, each with
  its tool, repo and description. A waiting job's description can be **edited** (it's the task the
  coder gets) or the job **removed** from the queue. A running job can't be changed. Read-only
  tools (reviews, Spock's file reads) don't queue; they run as now.
- **CI runs on every PR** (`check.yml` triggers on `pull_request_target` since 2026-12-17, `pull_request` before; cluster-build#43). If it fails,
  git-agent repairs the PR itself in the background.
- To ask for changes, **review the PR in Forgejo**: submit a review with **Request changes**
  (inline comments plus an overall note), or write a comment starting with `/git-agent`. git-agent
  queues it within a few minutes; when it runs, it pushes a new commit and replies on the PR,
  comment by comment. The same "revise" is in Spock and available as an MCP tool.
- **You merge.** Never git-agent (no auto-merge). `master` requires the CI check for a PR merge;
  your own direct pushes to `master` keep working as now.
- Spock's "git-agent branches" dialog becomes a list of **git-agent's open PRs**.
- `create_app` and `enhance_app` don't change: their repos (under `brian/`) have no upstream yet.

## Status 2026-11-20

- **Decided:** the job queue is Forgejo issues (below), not `jobs.json`; `create_app` and
  `enhance_app` stay as they are for now (an `ai/app-requests` flow comes later).
- **Phase A:** the git-agent user, its SSH key (`~/.ssh/id_git_agent`) and token
  (`~/ai-env/git-agent/forgejo-token`), the `git-agent` team (Write on all repos) and the 15 forks
  are done. Labels (step 7) were created with `forgejo-setup.py labels`: `git-agent`,
  `in-progress`, `pr-open`, `ci-failing` (`needs-you` existed). `forgejo-setup.py protect` (step 8)
  protects `master`. `forks` now uses only git-agent's token (the team gives
  its access).
- **Step 6 done:** a PR from git-agent's fork (ai/mcp-api#1) got its `check / check
  (pull_request)` run, first **blocked, needing approval** (the team's Write access doesn't make a
  fork PR's poster trusted). After Brian approved it, the run for git-agent's next commit started
  without approval. Whether that trust holds for git-agent's first PR in each other repo is still to
  see on the first real PRs; if not, approve once per repo, or have git-agent push to `ai/<repo>`.
  Steps 8 (branch protection) and 9 (mail) done by Brian 2026-11-20.
- **Phase B, built (git-agent, off until `git-agent.pulls.enabled`):** `ForgejoClient`, fork
  pushes, `IssueForm` (`### Tool` / `### Ref` / `### Description`), `IssueQueue` (claim with
  `in-progress`, run, open the PR with `Closes #N`, `pr-open`; hand back with `needs-you`), and
  write-back tool calls filing an issue. Labels are the only state.
- **Phase C, built 2026-11-20:** one worker loop (an issue first, else a PR's task); `PullScanner`
  deletes closed PRs' fork branches, keeps `ci-failing` / `needs-you` in step, and answers a
  `/git-agent` comment, a Request changes review, or a failed check (from the output
  `ci-check.sh` now saves as `~/ai-env/ci/logs/<repo>-<commit>.log`) with one new commit from
  `PullReviser`; markers, the 5-round cap and `revise_pr` as planned. Brian is requested as
  reviewer on every PR (`git-agent.pulls.reviewers`).
- **Phase D, built 2026-11-20:** git-agent's `git_list_pulls` and `git_close_pull`; Spock's
  "git-agent branches" dialog became "git-agent pull requests" (Open, Revise through `revise_pr`,
  Close), and Apply opens a pull request (link and Close pull request in its result). The router
  lists new git-agent tools only after it restarts (it refreshes only when a server that was down
  at its start connects later).
- **Phase E, done 2026-11-20:** no `git-agent/*` branches were left on `ai/` and git-agent's forks
  held only `master`, so nothing needed deciding. Retired: the nightly `ProposalBranchPruner`,
  `git_for_each_ref`, `git_push_delete` (git-agent, 14 tools), and Spock's `/api/repo/branches`,
  `/api/repo/discard` and Discard branch. With the flow off, branches on origin are deleted by hand.
  Docs: git-agent's README, CLAUDE.md and TESTING.md; Spock's README, frontend README and TESTING.md;
  the workspace CLAUDE.md; CUTOVER.md phase 3; `ops/ci/README.md`.

## Proposed 2026-11-19: issues as the queue (decided 2026-11-20)

Agreed in direction with the user on 2026-11-19; the details below are a starting point, not
decisions. It replaces the `jobs.json` queue described under "What changes for you" and
`JobQueue` below, and brings `create_app` and `enhance_app` into the same flow.

- **A job is a Forgejo issue.** A tool call (from Claude Code, Spock or another MCP client) files
  an issue and answers with its link; you can also file one in Forgejo yourself. git-agent works
  the issue, and the end result is a **PR**, which the scanner keeps correcting (CI repairs,
  "Request changes" reviews, `/git-agent` comments) until you merge it. The merge closes the issue.
- **The label is the trigger** (user, 2026-11-19): you create an issue, refine it as long as you
  like, and add the `git-agent` label when it's ready. Until then git-agent ignores it. Once
  labelled, it joins the queue, and if nothing else is running git-agent picks it up within its poll
  interval, and the status page shows it as running.
- **The queue is the open issues marked for git-agent:** a `git-agent` label (or assigned to
  git-agent's user), so they stay apart from the issues that are the cluster's to-do list. Order:
  a priority label first (your jobs ahead of the scanner's), then issue number. Waiting jobs are
  edited by editing the issue and removed by closing it; Forgejo's own UI and emails do what the
  status page's edit/remove would have.
- **Claiming and restarts:** git-agent claims an issue by moving its label from `queued` to
  `in-progress` and commenting; after a restart it picks up an `in-progress` issue again from the
  start. No state is kept on git-agent's disk.
- **Where issues live:** a change to an existing repo (`fix_issue` and the other write-back tools)
  files the issue in that repo. A `create_app` request has no repo yet: it goes in a request repo
  (for example `ai/app-requests`); git-agent creates the `-api` / `-web` repos with a first commit,
  opens a PR into each, and links them from the issue.
- **Arguments:** an issue template with form fields (type, base name, port, description) so
  git-agent reads structured values, not free text.
- **Inside git-agent** the run queue's lanes (`git-agent.queue.lanes`, since 2026-11-19: at most
  one `create_app` / `enhance_app` run at a time, shown on the status page) stay as the limit under
  the issue queue: the issues decide what's next, the lane how many run at once.
- **Separate:** #9's per-node gates (Ai-router#2) still decide how many model calls reach each Mac.

## Done 2026-11-21: app requests (git-agent#8)

Decided with the user: generated apps go in a new **`apps`** organization (private, no GitHub
mirrors), and requests in a request repo, **`apps/app-requests`**, from its **New app** form
(`issue_template/new-app.yaml` here). git-agent's team in `apps` has write and may create repos;
its token has `write:organization` for that. For each request git-agent runs `create_app`, creates
the repos, pushes an empty `main` and the app on `create-app`, and opens a pull request into `main`
with you as reviewer (`AppRequests` in git-agent). Not yet: `enhance_app` as an issue on an app's
repo, and the scanner's revisions on the `apps` repos.

## How it fits together

```
 you / Spock / Claude ──► git-agent tool ──► job queue ◄── scanner (CI repairs, revisions)
                                               │  one job at a time, in order;
                                               │  edit or remove waiting jobs on the status page
                                               ▼
                                               │  clone ai/<repo> (read), change, build
                                               ▼
                                   push git-agent/<repo>:<branch>  (the fork)
                                               │
                                               ▼
                               PR  git-agent:<branch> → ai/<repo>:<base>
                                               │
              Forgejo Actions (defiant runner) runs check.yml → status on the PR
                                               │
     ┌──────────────────── scanner in git-agent, every 5 min ───────────────────┐
     │ CI failed on the newest commit, not yet attempted → queue a repair job   │
     │ new "Request changes" review or "/git-agent" comment → queue a revision  │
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
3. **Write access to `ai`.** In the `ai` organization, a team `git-agent` with **Write** on all
   repositories ("all repositories" also covers repos added later) and the git-agent user in it.
   This replaces the per-repo collaborator step in `forgejo-setup.py forks`. Write (decided
   2026-11-15) means Forgejo treats git-agent as a trusted contributor, so CI runs on its fork PRs
   without an approval, and it can set labels on its PRs. git-agent still pushes only to its fork,
   never to `ai/` (its code has no push to the upstream remote), and branch protection (step 8)
   keeps `master` merges behind the check.
4. **Its API token.** Signed in as git-agent: Settings → Applications → token `git-agent` with
   scopes `write:repository` (forks, PRs), `write:issue` (comments, labels) and
   `read:organization`. Save it as
   `~/ai-env/git-agent/forgejo-token`, mode 600. Claude never prints it.
5. **Forks.** `./forgejo-setup.py forks --apply` (updated for the `ai` org and the team) forks each
   repo in `git-agent.repos.*` on Forgejo, to the git-agent account: `ai/spock` →
   `git-agent/spock` is a Forgejo repo (owner `git-agent`), not a folder. Nothing is cloned into
   `~/git/ai`. git-agent keeps its own clones where it does now, in its workspace
   `~/ai-env/git-agent-workspace` (bare caches in `repos/`, per-job working copies in `work/`).
6. **CI on a fork's PR.** Open one test PR from a fork by hand and check that `check / check
   (pull_request)` runs and reports without waiting for an approval (the team's Write access,
   step 3, is what allows that).
7. **Labels.** In the `ai` organization's settings → Labels (organization labels are available in
   every repo): `git-agent` (every PR git-agent opens), `ci-failing` (the newest commit's check
   failed), `queued` (a git-agent job for it is waiting or running), `needs-you` (green and nothing
   queued, or at the round cap, or a conflict git-agent won't resolve). A script can create them
   through the API.
8. **Branch protection on `master`** (every repo of the `ai` organization; a script does it through
   the API): require the status check `check / check (pull_request_target)` (`check / check
   (pull_request)` until 2026-12-17, cluster-build#43) before merging a PR; pushes stay allowed
   for you (push whitelist: brian), so your direct pushes and the GitHub mirror are unaffected.
9. **Email.** Forgejo has no mailer yet: Site Administration → Configuration shows no Mailer section
   until one is configured. Configure it in `docker-compose.yml` (environment), with an SMTP
   account that may send for you, e.g. iCloud Mail with an app-specific password
   (appleid.apple.com → Sign-In and Security → App-Specific Passwords):

   ```yaml
   - FORGEJO__mailer__ENABLED=true
   - FORGEJO__mailer__PROTOCOL=smtp+starttls
   - FORGEJO__mailer__SMTP_ADDR=smtp.mail.me.com
   - FORGEJO__mailer__SMTP_PORT=587
   - FORGEJO__mailer__USER=<your iCloud mail address>
   - FORGEJO__mailer__PASSWD=<app-specific password>
   - FORGEJO__mailer__FROM=Forgejo <your iCloud mail address>
   - FORGEJO__service__ENABLE_NOTIFY_MAIL=true
   ```

   (Synology's own notification SMTP settings, Control Panel → Notification → Email, name a
   server you could use the same way.) Recreate the container, then Site Administration →
   Configuration shows the Mailer with **Send test email**. In your settings → Notifications, set
   email notifications to "all", and **Watch** the `ai` repos (or the org) so new PRs and
   comments on them email you. Without mail, Forgejo's notification bell and git-agent's status
   page still show everything.

## Phase B: git-agent opens PRs (background jobs)

New pieces in git-agent:

- **`ForgejoClient`**: the few API calls, with the token from `git-agent.forgejo.token-file`:
  create a PR (`POST /repos/ai/{repo}/pulls`, `head: "git-agent:<branch>"`), get a PR, list open
  PRs by git-agent, commit status of a SHA, reviews and their comments, issue comments, post a
  comment, close a PR, delete a fork branch.
- **Fork remotes.** `GitWorkspace` clones from `ai/<repo>` as now (read), and pushes the proposal
  branch to a second remote, `fork` = `git-agent/<repo>`. Branch names stay
  `git-agent/<tool>/<base>/<run>`.
- **`JobQueue`**: one worker, so jobs run one at a time. **Your jobs go first** (decided
  2026-11-15): jobs you queued (a tool call, Spock, `revise_pr`) run ahead of the scanner's CI
  repairs and revisions; within each group, first in, first out. A running scanner job is never
  interrupted.
  A write-back tool call adds a job and returns `Job 12 queued: fix_issue on spock:master (2 ahead
  of it). A PR will be opened when it's done; status at http://defiant.blantz.net:8082/`.
  - **What a job holds**: number, tool, repo and branch, the description (the task text the coder
    gets), who queued it (a tool call, Spock, or the scanner, with the PR), and when.
  - **Kept on disk** (`~/ai-env/git-agent/jobs.json`, rewritten on every change), so a restart,
    deploy or rollback keeps the waiting jobs. A job that was running when git-agent stopped goes
    back to the head of the queue.
  - **Status page**: the running job (elapsed time, step), then the waiting jobs in order, each
    with **Edit** (the description, in place) and **Remove**; finished jobs with outcome and PR
    link. Backed by `GET /api/jobs`, `PUT /api/jobs/{id}` (description) and `DELETE
    /api/jobs/{id}`; only a waiting job can be edited or removed (409 otherwise).
  - The deploy workflow's in-flight check (`ci-deploy.sh`) also looks at the running job, so a
    router or git-agent deploy waits for, or is forced past, a running job, not the queue.
- **The PR.** Title from the tool and target (`fix_issue: null department in EmployeeService`),
  description = today's report (plan, critics, build result, the `[does-not-compile]` /
  `[max-retries]` notes), plus a hidden marker `<!-- git-agent job=12 tool=fix_issue -->`.
  A build that failed locally still opens the PR (titled `[does-not-compile]`), so CI and the
  repair loop can work on it.
- `git_apply_files` (Spock's Apply) runs inline, since it takes seconds: it opens the PR and returns
  its link and number in its JSON.

## Phase C: the scanner, CI repair and revisions

- **`PullRequestScanner`** (`git-agent.pulls.scan-interval`, default 5 min; `git-agent.pulls.enabled`)
  lists git-agent's open PRs in `ai/*` and **queues** a job for each PR that needs one, unless that
  PR already has a job waiting or running (so a PR never has two). Scanner jobs appear on the
  status page like any other and can be edited or removed the same way; a removed one is queued
  again only by a new trigger (the markers below record it as declined). It queues:
  - **CI repair**: the PR's newest commit has a failed check and git-agent hasn't answered that
    SHA yet. The job takes the CI log's failure (from the commit status's target URL, or
    `~/ai-env/ci/results.log` and the runner's log), feeds it to the coder like a build failure
    (the same repair machinery as `create_app`: test-only repair, import fixer, undo a worse
    round), pushes a commit, and comments.
  - **Revise**: a submitted review with **Request changes**, or a comment starting with
    `/git-agent`, newer than git-agent's last reply.
  - **Merged or closed**: delete the fork's branch (this replaces the nightly prune of
    `git-agent/*` branches).
- **Labels**: on each scan the scanner sets each PR's labels to match its state (`ci-failing`,
  `queued`, `needs-you`; `git-agent` from the start), so Forgejo's PR list, filtered on
  `needs-you`, shows what waits on you. The job queue updates `queued` when a job starts or ends.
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
- **`revise_pr(repo, pr, instructions)`** MCP tool: the same revise job, queued from Claude or
  Spock, with the instructions standing in for a review.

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
| `git-agent.jobs.file` | `~/ai-env/git-agent/jobs.json` | the queue, kept across restarts |
| `git-agent.jobs.history` | `50` | finished jobs shown on the status page |

## Testing

- Unit tests as for every git-agent change: `ForgejoClient` against a stub HTTP server, the
  scanner's decisions from recorded PR JSON (which PR, which job, markers, caps, no second job for
  a PR), the queue (order, edit and remove of waiting jobs only, kept across a restart, a running
  job requeued), the revise prompt's contents. The 95% coverage gate holds.
- End to end on a real repo after phase A: `fix_issue` on a small Spock file → job accepted → PR
  appears, email arrives, CI runs → a Request changes review → git-agent's commit and reply → a
  deliberately broken change → CI fails → repair commit → merge by you → fork branch deleted.

## Order and size

| Phase | Who | Rough size |
|---|---|---|
| A. Forgejo setup | you (steps 1–4, 6, 9), scripts (5, 7, 8) | an hour |
| B. PRs from jobs | Claude | the biggest piece: client, fork push, job runner, five tools changed |
| C. Scanner, CI repair, revise | Claude | second biggest |
| D. Spock | Claude | small |
| E. Cut over, docs | Claude, you deciding on old branches | small |

A can start any time; B needs A's steps 1–5 done. C builds on B. D needs B (`git_list_pulls`) and C
(`revise_pr`).
