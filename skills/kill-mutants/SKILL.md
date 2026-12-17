---
name: kill-mutants
description: Run PIT mutation testing on the Java classes a change touched, read the surviving mutants, and write the test assertion that kills each one, or record why it is equivalent. Use when a mutation gate fails, a mutation score is below target, or tests should be checked for what they actually assert.
metadata:
  author: Brian A Lantz
  version: "1.0"
allowed-tools: Bash Read Edit Write
---

# Kill the surviving mutants on the changed classes

Coverage says a line ran. A mutant says whether a test would notice if the line were wrong: PIT
changes the code one small way at a time and reruns the tests. A mutant every test still passes
is a *survivor*. Each survivor gets one of two answers: a test that fails on it, or a reason it
can't be told apart (an *equivalent* mutant).

The scripts are in `scripts/` beside this file (`~/git/ai/cluster-build/skills/kill-mutants`).

## Rules

- PIT never runs in a live checkout (`~/git/ai/<repo>`), and neither does
  `cluster-build/ops/mutation/gate.py`: a mutant can make a test's commands act on the real repo.
  `run_pit.py` works in a scratch copy that can't push.
- Change tests, not the code under test, to kill a mutant. Change the code only to remove what
  the mutant showed is dead or redundant, and say so.
- A test must fail for the right reason: assert the value or effect the mutant changes. Never
  weaken an assertion, exclude a class from PIT, or lower a target to raise the score.
- Don't commit, push or deploy unless asked.

## Steps

1. **Run PIT on the change.** From anywhere:

   ```bash
   ~/git/ai/cluster-build/skills/kill-mutants/scripts/run_pit.py <repo>
   ```

   It mutates the main classes that differ from `origin/master` (uncommitted and new ones too).
   `--classes a.B,a.C` names them, `--all` takes the whole repo, `--base <ref>` compares with
   another commit, `--with <repo>` carries a second repo's uncommitted files along. It prints the
   score and every survivor by class and line with its source line, what PIT changed, a rule
   name in brackets and a `key`.

2. **Read each survivor with the code.** Open the line. Ask: what would a caller see differently
   if the code were changed this way? That difference is the assertion. `[no test runs this
   line]` means write the missing test first; anything else means a test runs the line but
   asserts too little.

3. **Write the assertion** by the survivor's rule (below), in the live checkout, in the class's
   existing test class when there is one. One test can kill several mutants on a line. Keep the
   repo's test style, and its coverage, format and PMD gates passing
   (`cd ~/git/ai/cluster-build && ./check-all.sh <repo>`).

4. **Run again** until the survivors are killed or explained. While iterating, `--near` runs only
   the tests named after the classes (`a.B*`), which is quick; the last run must be without it,
   since CI's gate runs every test.

5. **Explain what is left.** Keep a ledger and check it:

   ```bash
   scripts/survivors.py ~/ai-env/mutation/skill/reports/<repo>/mutations.xml \
       --src ~/git/ai/<repo>/src/main/java \
       --ledger ~/ai-env/mutation/skill/reports/<repo>-survivors.tsv --check
   ```

   The ledger gets one line per remaining survivor, `key<TAB>reason`; fill in each reason and
   run it again. It exits 1 while a reason is empty. A killed mutant drops out by itself. Start
   each reason with what it is: `equivalent:` (no test can tell), `left on purpose:` (a matter
   of looks or timing no test should pin), or `not equivalent, left:` (a test could kill it; say
   which, and add "worth a test" where the gap matters). Don't call the third kind equivalent.

6. **Report**: the score before and after, the tests added, and the ledger's lines (survivor and
   reason) word for word. The target is 95% for most repos (100% for mcp-api, mcpclient,
   mcpserver); the changed classes together must reach it, or score no lower than before.

## How to kill each kind

- **boundary** (`changed conditional boundary`: `<` became `<=`, `>=` became `>`). Test the
  value exactly at the edge: for `n > max`, assert both `max` (allowed) and `max + 1` (refused).
- **condition** (`negated conditional`, `removed conditional - replaced … with true/false`).
  For each part of the condition, one test where that part alone decides the result: with
  `a && b`, a case where `a` is true and `b` false, and the reverse. Assert the outcome of both
  branches, not only that the code ran. "Replaced with true" surviving often means no test takes
  the false side with a visible effect.
- **void-call** (`removed call to …`). Assert the call's effect: the file written, the list
  changed, the mock `verify`'d, the header set, the exception a validation throws. A removed
  `close()` or a removed log line usually has no effect a test should see (see equivalents).
- **return** (`replaced return value with "" / null / 0 / true / false / empty`). Assert the
  returned value itself, with a value that is none of those defaults: not `isNotNull()` but
  `isEqualTo("abc")`; for a boolean method, one case for each answer.
- **math** (`replaced + with -`, `changed increment`, `substituted 1 with 0`). Use inputs where
  the operators differ: not `0` or `1` operands, not equal operands; assert the exact number.
- **switch** (`removed switch case`, `changed default`). One test per case label with a result
  only that case gives, and one for the default.
- **other**: read PIT's description literally and find the observable difference the same way.

## When a mutant is equivalent

Call it equivalent only when no test through the public behaviour can tell, and say why in one
sentence. The usual true cases:

- The change only affects a log message, a metric label or a debug string nobody asserts on
  purpose. (If the log line *is* the behaviour, assert it with a log appender instead.)
- A boundary that can't be reached or gives the same answer either way: `i < n` against
  `i != n` in a counting loop; `size > 0` where size 0 does the same work as the other branch.
- A guard whose two branches end the same way: an early `return` before code that would do
  nothing for that input anyway; a null check before a call that accepts null.
- An optimisation: a cache lookup or a short cut whose removal changes only the time taken.
- A removed call that is cleanup with no visible state: `close()` on an in-memory stream,
  `Thread.currentThread().interrupt()` restoring a flag no test reads.
- A default set to the value the library would use anyway.

Not equivalent, though it is tempting: "the test would be hard to write", a timeout (PIT lists
those as killed already), an error message's wording when callers or users read it, and anything
a test could see by using a different input. If the code is redundant (the mutant shows a
condition can never be false), prefer deleting the redundancy to recording an equivalent.

## Here

- CI's gate on every push: `cluster-build/ops/mutation/gate.py changed` (in CI's own copy) holds
  the changed classes to the target; run this skill before pushing a change to main Java code.
- The weekly full run and its issues: `cluster-build/ops/mutation/README.md`; scores in
  cluster-build#35; each repo's `mutation-testing` issue lists its survivors by method.
- The scratch copy is `~/ai-env/mutation/skill` (`MUTATION_SCRATCH`); delete it freely.
