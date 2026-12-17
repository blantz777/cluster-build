---
name: concurrency-review
description: Review Java code for concurrency bugs - check-then-act on shared collections, fields of singletons written without a lock, unsafe publication, lost updates on volatile fields, lazy initialisation races, @Scheduled jobs overlapping with requests, ThreadLocal leaks, executors never shut down, virtual-thread pinning - and prove each finding with a stress test that fails before the fix and passes after, or drop it. Use when reviewing code that runs on more than one thread (Spring beans, job queues, limiters, caches, scheduled jobs), or when a failure appears only under load.
metadata:
  author: Brian A Lantz
  version: "1.0"
allowed-tools: Bash Read Edit Write
---

# Concurrency review for Java, with a test that proves each finding

Concurrency bugs pass every ordinary test and most reviews, because one thread at a time the
code is right. The review has two halves: find the places where two threads can meet, then
*prove* each suspicion with a test that makes them meet. A finding without a failing test is
an opinion; drop it or say plainly that it is unproven.

Scripts and templates are beside this file (`~/git/ai/cluster-build/skills/concurrency-review`).

## Rules

- Every finding ends one of three ways: a stress test that fails on the code as it is and
  passes after the fix; a reasoned "safe, because …" naming the lock or the confinement; or
  "unproven" with what was tried. Never report a pattern match as a bug.
- Fix with the smallest correct tool: confinement (don't share it) before immutability before
  an atomic or concurrent type before a lock. Never `synchronized` on everything "to be safe".
- The stress test stays as the regression test. Keep it under a few seconds.
- `scripts/pinned.sh` records a *running* JVM: ask before pointing it at a deployed service.
  Don't commit, push or deploy unless asked.

## Steps

1. **List the candidates.**

   ```bash
   ~/git/ai/cluster-build/skills/concurrency-review/scripts/scan.py <repo> [--only pattern,…]
   ```

   It reads the main Java sources and prints, per pattern, each place with the question that
   decides it. These are places to read, not findings.

2. **Find the threads.** For the class in question, name every thread that can run its code:
   request threads (every `@RestController`, filter and `@Service` method, many at once),
   `@Scheduled` (one scheduler thread unless configured), executors and job queues the app
   starts, `CompletableFuture` callbacks, a WebSocket's own threads, startup. A Spring bean is
   a singleton: one instance, all those threads. If only one thread can ever reach a field,
   it is confined: say so and move on.

3. **For each candidate, find the interleaving.** Write it down as two columns, thread A and
   thread B, line by line, ending in a state that breaks something a caller can see: a count
   that is wrong, a limit exceeded, a thing made twice, an exception
   (`ConcurrentModificationException`, a null where none is possible), a value seen half set.
   If no such ordering exists, it is safe: write the reason.

4. **Prove it.** Copy `templates/Stress.java.txt` into the repo's test sources (set its
   package) and write the test on the model of `templates/ExampleStressTest.java.txt`:
   `Stress.race(threads, rounds, before, action, after)` releases the threads at the same
   instant, `rounds` times, and `after` asserts the invariant. Run it
   (`./gradlew :<repo>:test --tests '*StressTest'` in cluster-build). It must **fail** on the
   code as it is. If it passes 20,000 rounds, widen the window honestly (more work between
   the check and the act through a slow collaborator you inject, more threads) but never by
   editing the code under test; if it still passes, the finding is unproven.

5. **Fix, and watch the same test pass.** Then the repo's whole check
   (`./check-all.sh <repo>`), and the mutation gate if main code changed (kill-mutants skill).

6. **Report** per finding: the interleaving in two sentences, the test's name and its failure
   message before the fix, the fix, and the list of candidates judged safe with the reason.

## The patterns

| Pattern | What goes wrong | Fix |
|---|---|---|
| check-then-act | two threads pass `containsKey`/`get == null`/a size check, both write: duplicates, a limit overrun | one atomic call: `computeIfAbsent`, `putIfAbsent`, `compute`, `merge`; or one lock around both |
| shared-field | a singleton's field written by requests: lost writes, stale reads (no happens-before) | make it `final`; else `volatile` for a single write, an atomic for read-modify-write, or one lock for every access |
| unsafe-collection | `HashMap`/`ArrayList` changed while read: lost entries, `ConcurrentModificationException`, a spinning resize | a concurrent type, or an immutable copy swapped through a `volatile` field |
| static-mutable | shared by every instance and every test | `final`, or an instance field |
| compound-volatile | `count++` on a `volatile`: two threads read the same value | `AtomicInteger`, `LongAdder`, or a lock |
| lazy-init | both see `null`, both create; or a reader sees a half-built object | build it in the constructor; a holder class; `volatile` plus double-checked locking |
| scheduled | the job and a request change the same state; a run outlasts its period | the same lock or an atomic hand-over; `fixedDelay` not `fixedRate`; no I/O under the lock |
| threadlocal | set and never removed: the next request on that pooled thread inherits it | `try { … } finally { tl.remove(); }`; better a parameter, or `ScopedValue` |
| executor | never shut down (threads leak on redeploy and in tests); blocking work on the common pool | own it in a bean with a destroy method; pass an executor to `runAsync` |
| sleep-wait | a sleep in place of a signal: slow when it works, wrong when it doesn't | a latch, future or condition with a limit |
| synchronized | state guarded on some paths only; slow I/O under the lock | one lock for all access to that state; copy under the lock, work outside it |

Also read by hand, since no pattern finds them: **unsafe publication** (`this` passed to
another thread or registered as a listener inside a constructor; a non-final field read by
another thread right after construction), **lock ordering** (two locks taken in different
orders: deadlock), **compound actions across two atomics** (each safe, together not), and
**files** (two threads writing one path: write to a temporary name and move it).

## Virtual threads

On this JDK (27) a `synchronized` block no longer pins a virtual thread to its carrier (that
ended in JDK 24), and `-Djdk.tracePinnedThreads` prints nothing. What still pins: a native
frame on the stack, and a class initializer. To look at a running JVM:

```bash
scripts/pinned.sh <pid> [seconds]     # jcmd JFR.start, then jfr print of the events
```

It prints `jdk.VirtualThreadPinned` with stacks, and `jdk.JavaMonitorEnter` (a `synchronized`
waited for longer than the recorder's threshold: contention, for platform threads too). A
virtual thread per task makes `ThreadLocal` caches pointless and pool-sized limits meaningless:
limit with a `Semaphore`.

## Here

- Where the threads meet in this cluster: app-commons' `AddressLimiter`, `DailyBudget`,
  `ProofOfWork` and `Makers` (every request thread); the makers' job queues (`SongJobs`,
  `ShowJobs`, `CoverJobs`: a queue thread and request threads); Spock's `ConversationStore`
  and `DictationRelay`; the router's node gates, streaming paths and scheduled jobs.
- The scanner skips test sources (`--tests` includes them) and `@ConfigurationProperties`
  classes (bound once at start). A bean's constructor-set field that only lacks `final` shows
  as shared-field: the fix is the word `final`.
- jcstress would explore interleavings more thoroughly than `Stress.race`; it is not set up
  here (it needs its own Gradle plugin and a download). `Stress.race` needs only the JDK.
