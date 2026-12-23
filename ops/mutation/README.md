# Weekly mutation testing (cluster-build#29)

The coverage gates say the tests ran the code; mutation testing says whether a test would fail if
the code were wrong. PIT changes the code one small way at a time (a flipped condition, a
`return null`, a removed call) and reruns the tests. A mutant no test detects is a *survivor*.

- `weekly.sh [repo ...]`: launchd runs it on Saturdays at 22:00
  (`net.blantz.mutation-weekly`; install or update with `install.sh`; run now with
  `launchctl kickstart gui/$(id -u)/net.blantz.mutation-weekly`). It covers the 12 JVM repos, one
  at a time, small ones first. A whole pass is about 2 h, mostly git-agent (~1 h) and Ai-router
  (~20 min).
- PIT runs only in this job's clones, `~/ai-env/mutation/src/<repo>` on `origin/master`, never in
  `~/git/ai`. In the first pass a git-agent mutant sent a test's git commands to the real repo
  and switched its branch. The clones can't push (push URL `no-push`), and each is reset and
  cleaned before its run. build-logic is cloned beside the apps, which build it from source.
- Each repo has a time limit (`MUTATION_LIMIT`, default 5400 s). Its PIT report is kept in
  `~/ai-env/mutation/runs/<run>/<repo>/` (`index.html`, `mutations.xml`; newest 4 runs). There is
  one line per repo in `~/ai-env/mutation/results.log`.
- `report.py` reports each repo:
  - **Metrics** for node exporter's textfile collector: `mutation_score`, `mutation_mutants`,
    `mutation_survivors` and `mutation_last_timestamp_seconds{repo, outcome}` (CI dashboard,
    "Mutation testing" row).
  - **An issue** in the repo, labelled `mutation-testing` and titled "Surviving mutants (weekly
    mutation testing)". It has one checkbox per method, most survivors first, with the lines and
    what PIT changed. Each run replaces the body, ticks the methods killed since the last run, and
    comments on what changed. The issue closes when nothing survives.
  - At the end of a run, `progress.py` updates one issue in cluster-build, labelled `auto` and
    titled "Mutation scores: keep every repo at its target": a row per repo with this run's
    score, the last run's, the change, mutants and survivors, and whether it meets the target.
    The target is the issue's "**Target:** N%" line (edit it to change it; a new issue starts at
    `MUTATION_TARGET`, default 95). The "**Higher targets:**" line holds some repos to more
    (mcp-api, mcpclient and mcpserver at 100% since 2026-12-02, `HIGHER`). Each run replaces the body and comments on what moved; a repo
    that failed or timed out keeps its last score, marked. The issue stays open (every repo
    reached its target on 2026-12-03; since then it's about keeping them there): its body has a
    "**Below target:**" line, and the comment flags a repo that fell below its target. Its history (newest 12 runs per repo) is a marker at the end of the body.
  - `MUTATION_NO_ISSUES=1` skips the issues, and `report.py ... --dry-run` prints them instead.
- **Equivalent mutants** (`equivalent.py`, the ledger): a survivor no test can kill because the
  change doesn't alter what the code does (a float boundary, a guard on an empty list) is accepted
  in `equivalent/<repo>.tsv`, one tab-separated row per kind: `Class.method`, PIT's description of
  the change, how many, why it is equivalent. No line numbers, so edits to the file don't break a
  row. An accepted survivor is taken out of the run altogether, so the score counts only mutants a
  test could have killed, and the weekly issue, the CI gate, the deploy gate and the scores table
  all use that (`report.read(xml, repo)`). A row that matches fewer survivors than it says is
  *stale* and is listed in the repo's issue, so the ledger doesn't rot; a further survivor of the
  same kind beyond `how many` shows up as a survivor again; a malformed row stops the report and
  fails the gate with its line number. `python3 ops/mutation/equivalent.py <repo> <mutations.xml>`
  prints what a ledger matches and what is stale. Add a row only after reading the survivor: the
  reason is what a reviewer checks.
- How PIT is set up: the apps use build-logic's `net.blantz.app-conventions` (`./gradlew pitest`,
  `appConventions { mutationExcludes, ... }`); the libraries have a `pitest` block in their own
  `build.gradle`. It is never part of `check`. Every run is a full one: PIT 1.30 moved
  incremental history to the commercial ArcMutate.
- **Gates** (`gate.py`, since 2026-12-03), so every repo stays at its target between weekly runs:
  - **CI** (`gate.py changed`, from `../ci/ci-check.sh`): after a passing check, PIT mutates only
    the main classes the push changed (`gate.gradle` narrows `pitest` to `-PgateClasses`; the whole
    test set still runs). Their score must reach the repo's target, or be no lower than those
    classes scored in the latest full run, so a class already below the target can be changed
    without getting worse. New classes must reach the target. A failure fails the check and lists
    the survivors. A file that was only moved, or differs only in its package line, imports,
    comments and blank lines, is left out: it has no new code to mutate (a rename of every
    package, cluster-build#87, had sent every class through PIT). The PIT run is stopped
    after `MUTATION_GATE_LIMIT` seconds (default 4500; CI's job ends at 90 minutes). In a VM check (`../ci/ci-vm.sh`) the targets are handed in as
    `MUTATION_TARGETS`, the JSON `gate.py targets` prints on defiant.
  - **Deploy** (`gate.py deploy`, from `../activate.sh` before anything changes): the repo's score
    in its latest full run must reach its target. `SKIP_MUTATION=1` deploys anyway; with no full
    run yet it warns and deploys. Rollbacks aren't checked.
  - "Latest full run" is the newest `~/ai-env/mutation/runs/<run>/` whose `summary.tsv` says the
    repo finished. `20261203-170000-manual` holds the 2026-12-03 reports (Ai-router, git-agent,
    ingest-watcher, mealie-helper, spock, cloud-chat) until weekly runs replace it.
  - The targets come from the tracking issue (`progress.py`), read with the issues token; when it
    can't be read, `MUTATION_TARGET` (95) and `HIGHER`.

Tests: `python3 ops/mutation/test_report.py`, `test_progress.py`, `test_gate.py` and
`test_equivalent.py`.
