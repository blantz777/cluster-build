# Weekly doc drift check (cluster-build#15)

Every Monday at 06:00 the login agent `net.blantz.docdrift-weekly` runs `weekly.sh`:

1. Clones of the ai repos are brought up to `origin/master` in `~/ai-env/docdrift/src` (never
   `~/git/ai`, so uncommitted work isn't checked).
2. `check.py` reads each repo's `CLAUDE.md`, `README.md`, `frontend/README.md`,
   `ops/*/README.md`, the topic files in `documentation/reference/*.md` (what a long `CLAUDE.md` was
   split into, Ai-router#46; other files under `documentation/` are design notes and aren't read) and cluster-build's `workspace-CLAUDE.md` (the copy of `~/git/ai/CLAUDE.md`) and checks every
   name written in `backticks` against all the repos. A name is **drift** when it used to exist and
   no longer does:
   - a path (with an extension) some repo deleted or renamed, that no tracked file ends with now;
   - a type (CamelCase) whose source file some repo deleted or renamed, declared nowhere now;
   - `Type.member` when the type exists, its file no longer names the member, and its history did;
   - a property key (dotted, three parts or more) some `.properties` file once set, mentioned
     nowhere now.

   The same goes for **values** the docs repeat (cluster-build#46), wherever they stand in a
   line, backticks or not. A value is drift when the files that set it once did and none does now:
   - a version of LangChain4j, Spring Boot, Tomcat, Gradle or PMD written after its name
     ("LangChain4j `1.23.0`"), against the build files and the Gradle wrapper;
   - a collection name (`<name>_v<n>`), against every `collection=` line of the `.properties`
     files;
   - a model in backticks, against the `cluster.model.*` values of `cluster.properties`.

   Another version, tool or setting: add a line to `FACTS` in `check.py`.
   <!-- docdrift: ignore 1.23.0 -->

   Names that never existed in a repo (library classes, runtime folders, JSON-RPC methods,
   generated apps' files) can't be told from typos without a classpath, so they're left alone: the
   check reports only what it can prove, with no model. Fenced code, and lines with past-tense
   prose around them ("retired", "renamed", "was", "before", …, two lines either side), are
   skipped. A value is judged by its own line only, and a line with a date, "since", "from",
   "earlier", "rollback" or an arrow (`3.5.16 → 4.2.0`) is about the past too. `<!-- docdrift: ignore NAME -->` in a doc allows a name.
3. `drift_issues.py` keeps one `bug` issue per repo with findings, "Docs name things the code no
   longer has (weekly drift check)": opened, updated with a comment naming what's new and fixed,
   closed once the repo is clean. It reuses the dependency scan's Forgejo client and the issues
   token.

Runs are kept in `~/ai-env/docdrift/runs/<run>/` (`findings.json`, `findings.txt`, `weekly.log`;
newest 8), one line each in `~/ai-env/docdrift/results.log`.

```bash
~/git/ai/cluster-build/ops/docdrift/install.sh                    # install or update the agent
launchctl kickstart gui/$(id -u)/net.blantz.docdrift-weekly        # run it now
python3 ~/git/ai/cluster-build/ops/docdrift/check.py ~/git/ai --text   # check the working tree
python3 ops/docdrift/test_docdrift.py                             # tests (throwaway repos, fake Forgejo)
```

<!-- docdrift: ignore ClusterMcpTools.findMcpTool() -->
First run, 2026-11-22: two findings, both real: `ClusterMcpTools.findMcpTool()` in the router's
CLAUDE.md (it moved to mcpserver's `McpToolProvider`), fixed the same day.

2026-12-15 (cluster-build#46): the value checks' first run over the working tree found 25 stale
values in nine repos (an old LangChain4j version 9 times, a collection no longer written 15
times), all corrected the same day.
