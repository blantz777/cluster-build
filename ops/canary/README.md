# git-agent pull-request canary (git-agent#36)

git-agent's pull-request flow (a job issue, a pull request, CI repairs, revisions) is the part of
its work that most of November's fixes hardened, and a break in it would go unseen: the run records
showed no write-back run for three weeks. This weekly canary exercises all of it.

`canary.py` (a login agent, Sundays at 05:00; `install.sh`):

1. files a `document_file` job on `ai/mcpsample` (the smallest repo; `StdioConfig.java`), labelled for
   git-agent's queue;
2. waits up to 90 minutes for git-agent's pull request that closes it (**pr**);
3. waits up to an hour for the pull request's CI check to go green (**check**);
4. comments `/git-agent ...` and waits up to an hour for a new commit (**revision**);
5. closes the pull request (never merges it) and the issue, whatever happened.

The outcome, `pass`, `no-pr`, `check-failed`, `no-revision` or `error`, is written for node
exporter (`git_agent_canary_last_timestamp_seconds{repo,outcome}`, `git_agent_canary_total`,
`git_agent_canary_duration_seconds`). Grafana's "PR flow canary" alert (`ops/monitoring/grafana/
alerts.py`) mails when no run has passed for 8 days; git-agent diagnoses it like the others.

- Run now: `launchctl kickstart gui/$(id -u)/net.blantz.git-agent-canary`
  (or `python3 ops/canary/canary.py`; `--dry-run` prints the issue text only).
- A run takes 5 to 15 minutes when all is well. It uses the Forgejo issues token
  (`~/.config/forgejo/issues-token`).
- Tests: `python3 ops/canary/test_canary.py` (part of `ops/lint/lint.sh`'s ops tests).
- git-agent's own record of each pull request's end (merged, closed, revisions) is in its run
  records, and `history.jsonl` in `~/ai-env/git-agent/records` keeps one line per run past the 14
  days the folders are kept.

Why `StdioConfig.java`: CI's mutation gate checks every class a change touches, so a canary on a
class below the gate's 95% (`Utils.java` is at 93%) fails its check for a reason that has nothing
to do with git-agent. Pick a class that passes the gate on its own.
