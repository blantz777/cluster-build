# Enhancement #8: a coding eval suite

Plan, 2026-11-15. Started 2026-11-21 (decisions below).

## What it's for

Today the only way to tell whether a model swap, a new `num_ctx`, a prompt change or a git-agent
change made coding better is a long hand-run test (the ten `create_app` runs of 2026-11-12…15) and
judgement. The suite answers that with numbers: a fixed set of about 30 coding tasks taken from
these repos, run on a schedule against each model in its role, scored automatically, and compared
with earlier runs. A drop shows up the morning after the change that caused it.

## Tasks

About 30, in five kinds, each a small TOML file in `evals/tasks/<kind>/<id>.toml`:

| Kind | How many | Role (model) | The model gets | Graded by |
|---|---|---|---|---|
| **fix** | 12 | coder | a repo at the commit before a real bug fix, the bug described in a sentence or two, the file(s) to change | the fix commit's own tests (added after the model's change), then the repo's test task for those classes: pass/fail |
| **feature** | 5 | coder | a repo before a small real feature, its description | that commit's tests, as above |
| **tests** | 5 | coder | a class with no or thin tests | its new tests compile and pass, and line + branch coverage of the class (JaCoCo) reaches 80%; score = coverage reached, capped |
| **review** | 5 | critic | a file with one or two known bugs put back in (reverted fixes) | the review names each planted bug (its line ± 3 or the identifier it involves); an LLM judge settles near-misses; score = bugs found / planted, minus 0.25 per clearly false claim (judge) |
| **plan** | 3 | planner | a real change request from the history (e.g. "move Spock out of the router") and the repo's knowledge graph summary | an LLM judge against a short rubric written with the task (names the right modules, ordering, risks); score 0–1 |

**Where tasks come from.** These repos' own history, which no model was trained on: Ai-router has
58 commits mentioning a fix and 88 that touch tests, frontend-protocols 23, mcpserver 12. A small
script (`evals/tools/candidates.py`) lists commits that change at most three source files plus a
test, with the test failing before the fix and passing after (checked by building both). From that
list I propose 30 tasks, a mix across repos and difficulty; you approve or swap them before the
first run. Each task records its repo, base commit, fix commit, instruction, the files the model may
change and the grading command, so it reruns identically forever.

**Hidden tests.** A fix task's tests come from the fix commit and are added only after the model's
change, so the model never sees them.

## Running a task

A Python runner (`evals/run.py`), standard library plus the repos' own Gradle:

1. **Workspace:** a scratch clone of the repo at the base commit (from git-agent's bare caches,
   `~/ai-env/git-agent-workspace/repos`, so no network), under `~/ai-env/evals/work/`. The cluster's
   libraries come from the Forgejo Maven registry, as for any standalone build.
2. **Prompt:** the same shape git-agent uses for its coder (instruction, the files' current text,
   declarations of related files, the repo's tech notes), so the eval measures what git-agent's
   tools will actually get. The prompt template is versioned with the suite.
3. **Model call:** Ollama `/api/chat` with the role's model and `num_ctx` from `cluster.properties`,
   `temperature` 0 and a fixed `seed`. Once #9 lands it goes through the router's pass-through at
   `background` priority, so a nightly run never delays a chat.
4. **Apply:** whole-file answers written back, cleaned the way git-agent cleans them
   (`singleFile`'s rules, ported), so formatting debris doesn't count against a model.
5. **Grade:** the task's command (e.g. `./gradlew test --tests 'net.blantz…FooTest' -q`), with a
   time limit. Review and plan tasks call the judge.
6. **Record:** one JSON line per task: run id, task id, model, role, score, pass, seconds, prompt
   and output tokens (`prompt_eval_count`, `eval_count`), the grader's last lines, and the model's
   answer saved beside it for reading later.

**The judge** (review and plan only): the strong model (`gpt-oss:120b`) with the task's rubric and a
fixed prompt; it returns a score and one line of reasons. Because a local judge can drift with its
own model, each judged task also has a hand-written expected answer to compare against, and a judge
change is treated like a model change (rerun the baseline).

## Schedule and scope

- **Nightly** (02:00, when nothing else runs): every task once against the models in their current
  roles (coder, critic, planner): about 30 model calls plus builds. Expected 1½–3 hours, mostly the
  27B coder on 22 tasks.
- **On demand** for a candidate: `evals/run.py --model qwen3.9:32b --role coder` runs that role's
  tasks against another model (pulled on its node first) and compares it with the current one.
- **Weekly, later:** the same tasks through git-agent's own tools (`fix_issue`, `add_unit_tests`,
  `review_file`) end to end, which measures the pipeline (repair rounds, critics) rather than the
  bare model. This needs git-agent to work on local scratch repos rather than pushing proposal
  branches to Forgejo; it fits once #4's forks exist, so it's phase 3 here.

**Where it runs (as built, 2026-11-21):** a login agent on defiant, `net.blantz.evals-nightly`, at
02:00 (`evals/ops/`). The Forgejo runner stops a job after 2 hours and runs one at a time, so a
scheduled workflow would cut a full run off and hold up CI meanwhile. **Planned:** a Forgejo scheduled workflow on the defiant runner (`on: schedule`, cron
`0 2 * * *`), in a new `ai/evals` repo, so each night's run has a log page. The runner takes one job
at a time, so a push at 2 a.m. waits for the run; that's acceptable at night. A launchd timer is
the fallback if the scheduled workflow proves awkward.

## Results

- `~/ai-env/evals/results/<date>/` per run: the JSON lines, the answers, a `summary.json`.
- **A report page** in the repo's output, `report.html`: per role, score now vs the last run vs a
  rolling 7-night average vs the baseline, per task pass/fail history as a strip, slowest tasks,
  tokens per task. Served by the router at `/evals/` (static files from `~/ai-env/evals/report`) and
  linked from the dashboard's header.
- **A note when something drops:** a role's score below its 7-night average by more than two tasks,
  or a task that passed five nights running and now fails, marks the run "regressed" on the report
  and in `~/ai-env/evals/results.log` (same style as CI's), naming the tasks.
- **Baselines:** a run can be saved as the baseline for its role (`--baseline`), e.g. right before
  swapping a model; the report compares every later run with it.

Expect noise: even at temperature 0, Ollama answers vary a little between runs. The report shows the
7-night average, and a single task's flip is only flagged when it breaks a five-night streak.

## Steps

1. **Repo and runner skeleton:** `ai/evals` (README, `tasks/`, `run.py`, `report.py`, tests for the
   runner itself with a stub model), with CI like every repo.
2. **Candidate finder** and **the first 30 tasks**: I propose, you approve; each task checked by
   running it with the fix applied (must pass) and without (must fail).
3. **Model calls, apply, grade, record** for fix/feature/tests; then the judge for review/plan.
4. **Report page** and the router route `/evals/`.
5. **Scheduled workflow** (nightly) and the on-demand candidate command.
6. **Baseline run** of the current models; from then on, nightly.
7. Later: pipeline evals through git-agent's tools (after #4's forks).

## Decisions (user, 2026-11-21)

- **Nightly** at 02:00.
- **Candidates on demand only** (`run.py --model X --role coder`); the nightly run is the current
  models alone.
- **The report at the router's `/evals/`**, linked from the dashboard.
- Since this plan: #9's node gates landed, so model calls go through the router's pass-through
  (`/ollama/<node>/api/chat`, `X-Cluster-Priority: background`); and #4's forks exist, so step 7
  isn't blocked any more. Tasks are TOML (`tomllib`), so the runner needs only the standard library.

## Size

Medium-large. Steps 1–3 are the core (the runner and the 30 tasks, which take the most care to
pick and verify); 4–6 are smaller. No change to the existing services until #9, except the router's
`/evals/` route.
