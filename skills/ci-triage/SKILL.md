---
name: ci-triage
description: Read a failed CI run's log, sort the failure into infrastructure, secrets, lint, code, test or mutation gate, tell a new break from a recurring one or a flake using the run history, and name the commit that caused it. Use when a CI check failed, a push came back red, or someone asks why a build broke.
metadata:
  author: Brian A Lantz
  version: "1.0"
allowed-tools: Bash Read
---

# Triage a failed CI run

A CI log is long and the real error is rarely its last line. The job here is three answers:
**what kind** of failure it is, **the line** that shows it, and **which commit** brought it.

CI is `cluster-build/ops/ci/ci-check.sh`, run by Forgejo Actions on defiant in its own copy of the
repos (`~/ai-env/ci/ai`). Its stages run in order and each only if the one before passed: secrets
scan, script lint, `check-all.sh` (Gradle, npm, pytest), mutation gate. So the *first* failing
stage is the failure; nothing after it ran.

The script is in `scripts/` beside this file (`~/git/ai/cluster-build/skills/ci-triage`).

## Rules

- Read only. Don't rerun CI, push, or repair the machine unless asked; say what to do instead.
- Never edit `cluster-build/ops/ci` or `ops/lint` in the live checkout to try something: CI runs
  those scripts for every repo.
- Quote the evidence line with its line number. A class without a line is a guess.

## Steps

1. **Classify the run.**

   ```bash
   ~/git/ai/cluster-build/skills/ci-triage/scripts/triage.py <repo> [<commit>]
   ```

   Without a commit it takes the repo's last failure. `--recent 20` lists the last failures of
   every repo, one line each; `--log <file>` reads any saved log. It prints the class, the cause,
   the evidence line, more lines of the same kind (failed tests, survivors, failed tasks), what
   the history says, and the commits in the push.

2. **Check the class against the log.** Open the log at the evidence line and read 30 lines
   either side. The script matches signs; you confirm the sign is the cause and not a symptom.
   Gradle prints `* What went wrong:` once per failed task near the end: read every one.
   With parallel builds the lines of several projects are interleaved, so follow one project's
   task names.

3. **Read the history line.**
   - `new`: the run before passed. The push did it: go to step 4.
   - `recurring`: runs before it failed too. Find the first failure of the streak
     (`triage.py --recent`, or `grep <repo> ~/ai-env/ci/results.log`) and triage that one; the
     later pushes only inherited it.
   - `passed on a rerun`: the same commit failed and passed. That is a flake (class `test`:
     use the flaky-test skill) or an infrastructure fault since fixed. The saved log is the
     latest run's, so a passing rerun has overwritten the failure; the job's page in Forgejo
     (`https://synology.blantz.net:3443/ai/<repo>/actions`) still has it.
   - `no history`: a pull request or a branch; go by the log alone.

4. **Name the commit.** The script lists the commits between the last pass and the failed one.
   With one commit, that is it. With several, it marks those touching a file named in the
   evidence; confirm with `git -C ~/git/ai/<repo> show --stat <sha>`. If the failing project is
   not the pushed repo (a library push runs its dependents), the cause is still the library's
   commit: say which caller broke and why.

5. **Report**: class, evidence line (number and text), commit, and the next action from the
   table below. If the class is `unknown`, say so and give the last task that ran.

## The classes and what to do

| Class | Signs | Next action |
|---|---|---|
| infrastructure | Node install missing, disk full, registry or git server unreachable, a CI script erroring, a lock or port clash, out of memory | Fix the machine, then rerun; the push is not at fault |
| secrets | `leaks found: N` from gitleaks | Remove the secret, rotate it, rewrite the commit before it is mirrored |
| lint | `lint: FAILED`, ShellCheck or ruff findings, an ops test | `cluster-build/ops/lint/lint.sh <repo-dir>` locally |
| code | compile error, Spotless, PMD, `buildHealth`, coverage under 95%, ArchUnit | `./check-all.sh <repo>` locally; `spotlessApply` for format |
| test | `Test > method() FAILED`, `N tests completed, M failed`, pytest or vitest failures | Run that test; if it passes alone, treat as flaky |
| mutation | `mutation gate <repo>: ...: FAIL` with survivors listed | The kill-mutants skill on the classes listed |
| unknown | none of the above | Read the end of the log and every `What went wrong` |

## Infrastructure signs seen here

- **Shared Node install** (`Cannot find module …/.gradle/nodejs/…/bin/npm`, or `A problem
  occurred starting process …/.gradle/nodejs/…/bin/node`, several `npmInstall FAILED` at once):
  two builds unpacked Node into `~/.gradle/nodejs` together, usually a local frontend build
  during CI. Wait until no build runs, remove the half-written folder so the next build unpacks
  it again, rerun. If a build-logic commit follows that changes how Node is installed, the push
  may have caused it after all: read that commit.
- **CI scripts changed under it**: CI's copy of cluster-build is `~/ai-env/ci/ai/cluster-build`,
  but the runner starts `ci-check.sh` from the live checkout, so an uncommitted or half-finished
  edit in `~/git/ai/cluster-build/ops/ci` fails every repo at once. Several repos failing within
  minutes with shell errors is this.
- **A repo CI does not know**: `'<repo>' is not a cluster repo`. Add it to the lists in
  `ci-check.sh` only after it exists on Forgejo.
- **Registry or git server away** (the NAS): `Could not GET … synology …:3000`, `Could not read
  from remote repository`. Check the NAS before anything else.
- **Not failures of the check**: `.ua FAILED`, `.ua waiting (usage limit)`, `.ua needs
  /understand --full` in `results.log` are the knowledge-graph refresh after a green check;
  `PUBLISH FAILED` and `deploy FAILED` are their own steps. Report them as such.

## Reading results.log

`~/ai-env/ci/results.log`, tab separated: time, repo, short commit, result, seconds. Results:
`pass`, `pass (no build change)` (docs only, nothing built), `FAIL rc=N`, then for the same
commit possibly `published`, `.ua …`, `image pushed`, `deploy ok`. A library's dependents are
checked in the library's run, under the library's name.

The Forgejo Actions API has each run's status and page
(`/api/v1/repos/ai/<repo>/actions/tasks`, token in `~/.config/forgejo/read-token`, never
printed); the results log is enough for everything above.
