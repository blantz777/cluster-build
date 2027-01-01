# Skills

Claude skills for this workspace, kept in git so every session can use them: each folder is one
skill, a `SKILL.md` (front matter with `name` and `description`, then the steps) and the scripts
it runs.

| Skill | What it does |
|---|---|
| [kill-mutants](kill-mutants/SKILL.md) | Runs PIT on the classes a change touched in a scratch copy, lists the surviving mutants with a rule for each, keeps a work-sheet ledger of the ones left on purpose, and says how to add the truly equivalent ones to the repo's ledger in `ops/mutation/equivalent/` (cluster-build#58, #29) |
| [ci-triage](ci-triage/SKILL.md) | Reads a failed CI run's log, classes the failure (infrastructure, secrets, lint, code, test, mutation), says whether it is new or recurring, and names the commits since the last pass (cluster-build#65) |
| [flaky-test](flaky-test/SKILL.md) | Runs a test many times under changed order, time zone, locale, parallelism and a starved CPU, and reads from which runs fail what makes it flaky (cluster-build#59) |
| [api-compat](api-compat/SKILL.md) | Compares a library's public API with a base commit (binary break, source break, behaviour risk, safe) and lists the call sites in the repos that depend on it (cluster-build#64) |
| [gradle-doctor](gradle-doctor/SKILL.md) | Finds why a Gradle build is slow: tasks that run again with nothing changed, tasks created at configuration, configuration-cache problems, idle daemons (cluster-build#62) |
| [cve-reachability](cve-reachability/SKILL.md) | For each finding of the nightly dependency scan, says whether our code can reach the vulnerable jar, class or method (jdeps, javap) (cluster-build#61) |
| [concurrency-review](concurrency-review/SKILL.md) | Lists where two threads can meet in Java code, with the question that decides each, and proves a finding with a stress test that fails before the fix (cluster-build#63) |
| [upgrade-rewrite](upgrade-rewrite/SKILL.md) | Upgrades the JDK, Spring Boot, Jakarta, JUnit or Mockito: OpenRewrite recipes in order, summarised by recipe, then the known breakages by hand (cluster-build#60) |
| [file-issue](file-issue/SKILL.md) | Files an issue on Forgejo: picks the repo, looks for one already filed, chooses the labels, writes it in the house style, and names what to add to the project board; its script refuses unknown repos and labels, a title already open, and the labels that start git-agent or a router job unless asked |
| [make-release](make-release/SKILL.md) | Releases a program with its own build (the MCP servers): version, checks, the jar run alone on its oldest Java, checksums, notes, tag, and the GitHub and Forgejo release pages, each step that leaves the machine on the user's word; points at `ops/release` for the Maven Central libraries |

**Claude Code** loads skills from `~/.claude/skills`; link one in once per machine
(`<name>` is the folder's name):

```bash
ln -s ~/git/ai/cluster-build/skills/<name> ~/.claude/skills/<name>
```

**The router and git-agent** bundle their skills in their own jars
(`Ai-router/src/main/resources/skills/<name>/SKILL.md`, and git-agent's copy; see "Agent Skills" in
the workspace `CLAUDE.md`). A skill here reaches them only when it is copied there; keep
`SKILL.md` under the router's 8,000 characters (`skills.inject.max-chars`) so it can be.

Each skill's scripts have tests beside them (`scripts/test_*.py`), run by `ops/lint/lint.sh`.
