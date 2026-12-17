---
name: flaky-test
description: Rerun a suspect Java test many times under shuffled order, other time zones and locales, parallel execution and a starved CPU, find the condition that makes it fail, classify the cause (order dependence, shared state, time, locale, timing race, port or file clash) and fix it, with the failure rate before and after. Use when a test fails sometimes, passes on a rerun, or fails only in CI.
metadata:
  author: Brian A Lantz
  version: "1.0"
allowed-tools: Bash Read Edit Write
---

# Hunt a flaky test down to its cause

A flaky test that is only ever rerun stays flaky. The work is to make it fail on demand: find
the one condition under which it fails often, read what that condition says about the cause,
fix the cause, and show the rate fell to zero.

The scripts are in `scripts/` beside this file (`~/git/ai/cluster-build/skills/flaky-test`).

## Rules

- Fix the cause, not the symptom. Never add a retry, a longer sleep, `@Disabled`, or a wider
  tolerance to make it pass; a longer *limit* on a wait for a real event is fine.
- The fix may be in the test or in the code under test. A race the test exposed in real code is
  a bug: fix the code and keep the test.
- A hunt runs Gradle through the composite build: not while CI or another build is running
  (`pgrep -f ci-check.sh`), since the frontend apps share one Node install.
- Don't commit, push or deploy unless asked.

## Steps

1. **Measure it as it is.**

   ```bash
   ~/git/ai/cluster-build/skills/flaky-test/scripts/hunt.py <repo> <test filter> --label before
   ```

   The filter is Gradle's (`a.b.FooTest`, `a.b.FooTest.method`, `*FooTest`). By default it runs
   20 times under each of six conditions, every run in a fresh test JVM: `plain`, `order`
   (random method and class order, a new seed each run), `zone` (a far-east and a far-west time
   zone), `locale` (Turkish, German, Arabic), `parallel` (JUnit's concurrent mode) and `starved`
   (a build of its own while busy processes compete for every core). `--runs N` and
   `--conditions a,b` change that. It prints a table for all tests together and one per failing
   test, with the failures and a reading.

2. **If nothing fails**, the test needs company or more tries. Add `--with a.b.FooTest` (the
   rest of its class) or `--with '*'` (the whole suite) so other tests run before it, and raise
   `--runs`. A test that fails only on CI and never here, even starved with the whole suite,
   depends on CI's machine: look for a fixed port, a path under `$HOME`, or another build
   running at the same time.

3. **Read the pattern** (the script's reading says the same):

   | It fails | Cause | Usual fix |
   |---|---|---|
   | in the usual order, less when shuffled | an earlier test leaves state behind | reset the state in `@BeforeEach`; stop sharing it |
   | only when shuffled | it relies on an earlier test's leftovers, or on its own methods' order | make each test set up what it needs |
   | only in another zone | default time zone, or today's date | inject a `Clock` and a `ZoneId`; build expected values from the same clock |
   | only in another locale | default locale in format, parse, `toUpperCase` | pass `Locale.ROOT` or the locale meant |
   | only in parallel | a static, a fixed port, a shared file or folder | `@TempDir`, port 0, per-test instances; `@Execution(SAME_THREAD)` only if it must own something global |
   | only starved | sleep-then-assert, a short timeout, "the thread has run by now" | wait for the event (latch, future, Awaitility) with a generous limit |
   | at some rate everywhere | a race in the code or the test, or something outside the JVM | read the failure; find the async work asserted before it finished |
   | every time everywhere | not flaky | fix it as a failing test |

4. **Reproduce it exactly.** For order dependence, replay one failing seed:

   ```bash
   scripts/hunt.py <repo> <filter> --with '*' --conditions order --seed <seed> --runs 1
   ```

   Then halve the company (`--with` a package, then a class) until one other test is left: that
   is the polluter. Read both tests and name the shared thing: a `static` field, a system
   property, a file in a fixed place, a singleton, a mock never reset, a thread still running.

5. **Fix the cause**, in the live checkout, in the repo's own style. Typical changes: a
   `Clock` passed in (most classes here already take one), `@TempDir` in place of a fixed path,
   a field that was `static` made per-instance, an executor stopped and awaited in
   `@AfterEach`, an `await().untilAsserted(...)` in place of `Thread.sleep`.

6. **Measure again** with the same filter and conditions and `--label after`; the script sets
   the two side by side. Zero failures in at least 50 runs of the condition that failed, and no
   new failures in the others. Then the repo's whole check
   (`cd ~/git/ai/cluster-build && ./check-all.sh <repo>`).

7. **Report**: the condition that failed and its rate before and after, the cause in one
   sentence (which shared thing, which assumption), and the change made.

## What the conditions cannot show

- **A fixed versus a moving clock.** Nothing outside the JVM can stop its clock. If the reading
  says time and the zone runs pass, look for `now()` called twice with a boundary between
  (midnight, the end of a second, a month's last day) and test that boundary with a fixed
  `Clock`.
- **Other machines.** A test that depends on the network, a model, Qdrant or another service is
  not a unit test; here those are `*LiveTest` classes kept out of `check`.
- **CI's own load.** CI builds every dependent repo in one Gradle run; the starved condition is
  the nearest thing to it.

## Here

- Summaries are kept in `~/ai-env/flaky/<repo>/<filter>.<label>.json` (`FLAKY_HOME`); runs are
  written to `<repo>/build/flaky/runs.tsv`.
- The harness is an init script (`scripts/flaky.gradle`): it adds `flakyRun<N>` tasks beside the
  repo's `test` task and changes nothing in the build. Coverage is not measured in these runs.
- A flake first shows in CI as a commit that failed and then passed without a change: the
  ci-triage skill reports those as "passed on a rerun".
