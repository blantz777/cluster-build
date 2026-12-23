---
name: gradle-doctor
description: Measure a Gradle build and find why it is slow - tasks that run again when nothing changed, with Gradle's own reason for each, time spent in configuration, tasks created eagerly, configuration-cache problems, build-cache misses, and idle daemons holding memory - then fix the usual causes. Use when a build is slow, a task is never UP-TO-DATE, the configuration cache or build cache does not work, or Gradle daemons use too much memory.
metadata:
  author: Brian A Lantz
  version: "1.0"
allowed-tools: Bash Read Edit
---

# Gradle build doctor

Most slow builds are slow for one of four reasons: tasks run again though nothing changed,
configuration does work it need not, caches miss because inputs are not stable, or daemons
pile up. Each has a measurement. Measure first; a build "feels slow" is not a finding.

The scripts are in `scripts/` beside this file (`~/git/ai/cluster-build/skills/gradle-doctor`).

## Rules

- Measure, change one thing, measure again. Report times from the same machine, daemon warm.
- Never fix an up-to-date problem with `outputs.upToDateWhen { true }` on a task that really
  has inputs, or by dropping a task from `check`. Declare the inputs and outputs.
- The apps' build rules are in `build-logic` (`net.blantz.app-conventions`,
  `net.blantz.frontend-conventions`): fix a shared cause there, once. The libraries keep their own
  build files on purpose. A build-logic change rebuilds everything: check with
  `./check-all.sh build-logic` before saying it is done.
- Not while CI or another build runs (the script refuses): the frontend apps share one Node
  install. Don't commit, push or deploy unless asked.

## Steps

1. **Measure.**

   ```bash
   ~/git/ai/cluster-build/skills/gradle-doctor/scripts/doctor.py <repo> [--task check]
   ```

   Four parts (`--only rerun,config,cc,daemons` picks some):
   - **rerun**: builds the task, then again with nothing changed, and lists every task that
     ran the second time with its time, Gradle's reason and the usual fix. The goal is none.
   - **config**: the time of configuration alone, and per project how many tasks were created
     though only `help` was asked for.
   - **cc**: stores the configuration cache in a dry run and lists the problems. Nothing is
     switched on.
   - **daemons**: every Gradle daemon alive on the machine and the memory it holds.

2. **Work the rerun list from the slowest down.** For each task, read the reason and the code
   that registers the task (`grep -rn "<task name>" ~/git/ai/build-logic ~/git/ai/<repo>/build.gradle`).

   | Gradle's reason | Cause | Fix |
   |---|---|---|
   | `has not declared any outputs` | an `Exec`, npm or script task with no outputs | declare its `inputs.files(...)` and an output: a report it writes, or a stamp file it touches at the end (`outputs.file(layout.buildDirectory.file("x.stamp"))`) |
   | `Input property 'x' has changed` | a value that differs every build: `new Date()`, a build number, an absolute path, `System.getenv` | take it out of the inputs, make it stable, or pass it by a provider declared `@Internal` |
   | `Input … file … has changed` | an earlier task regenerates the file with new content each time | make the generator stable: write only when the content differs, no timestamps, sorted order |
   | `Output … file … has changed / been removed` | two tasks write the same folder, or something deletes the output | give each task its own output folder |
   | `upToDateWhen is false` | someone forced it | remove it and declare real inputs |
   | `Task is untracked because` | the plugin marks it so (it always prints) | accept if cheap; otherwise keep it out of the everyday path |
   | `Class path of task … has changed` | build-logic's jar differs from build to build | reproducible archives in build-logic: `preserveFileTimestamps = false`, `reproducibleFileOrder = true` |

3. **Configuration.** Under a second for this composite is fine. If it is slow, or a project
   creates many tasks for `help`: replace `tasks.create` with `tasks.register`,
   `tasks.withType(X) { }` and `tasks.all { }` with `configureEach`, `tasks.getByName` with
   `tasks.named`; move work out of the configuration phase (no file reads, `git` calls or
   network at the top level of a build script: wrap them in a provider or a task);
   `afterEvaluate` is the usual sign that something is wired too early.

4. **Configuration cache.** With no problems, it can be turned on
   (`org.gradle.configuration-cache=true` in `cluster-build/gradle.properties`): a decision for
   the owner, since every repo and CI get it. With problems, each line names a task and a call:
   `Task.project` at execution time (capture what is needed in a property before `doLast`),
   reading `System.getenv` in an action (use `providers.environmentVariable`), a task holding a
   `Configuration` (pass `configuration.incoming.files` or a `FileCollection`).

5. **Build cache misses** (only if the build cache is on: `org.gradle.caching=true`). Compare
   two clean checkouts of the same commit in different folders:

   ```bash
   ./gradlew :<repo>:<task> --build-cache -Dorg.gradle.caching.debug=true > a.log   # folder A
   ./gradlew :<repo>:<task> --build-cache -Dorg.gradle.caching.debug=true > b.log   # folder B
   ```

   Each task prints its build cache key and one hash per input property; `diff` the two logs:
   the first property whose hash differs is the cause. It is nearly always an absolute path
   (annotate the input `@PathSensitive(RELATIVE)` or `NAME_ONLY`), a timestamp or user name in
   a generated file, line endings, or a different JDK.

6. **Daemons.** One daemon per combination of Gradle version, Java home and JVM arguments.
   Several alive means the repos disagree on `org.gradle.jvmargs` or builds ran under different
   JDKs. Align the settings; `./gradlew --stop` stops the idle ones of that Gradle version;
   `org.gradle.daemon.idletimeout=600000` (10 minutes, in `~/.gradle/gradle.properties`) stops
   them holding memory for three hours.

7. **Measure again and report**: the second build's task count and time before and after,
   what was changed and where, and what was left with the reason (a task untracked by its
   plugin, a problem in a third-party plugin).

## Here

- Everything builds through the composite in `cluster-build` (`includeBuild` of each repo), so
  a task is `:<repo>:<task>` and one daemon serves all repos (`org.gradle.jvmargs=-Xmx3g
  -Xss4m` in `cluster-build/gradle.properties`). CI builds its own copy (`~/ai-env/ci/ai`) in a
  single-use daemon that stops when the check ends.
- Idle daemons held about 7 GB on defiant (cluster-build#47); defiant also runs the models, so
  memory a daemon keeps is memory a model cannot use.
- `doctor.gradle` is an init script: it times tasks through Gradle's build events and counts
  the tasks each project configures. It is never added to a build file.
- Scans are off: nothing is published to scans.gradle.com. `--profile` writes an HTML report
  under `cluster-build/build/reports/profile` if a picture helps.
