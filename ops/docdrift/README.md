# Weekly doc drift check (cluster-build#15)

Every Monday at 06:00 the login agent `com.lantz.docdrift-weekly` runs `weekly.sh`:

1. Clones of the ai repos are brought up to `origin/master` in `~/ai-env/docdrift/src` (never
   `~/git/ai`, so uncommitted work isn't checked).
2. `check.py` reads each repo's `CLAUDE.md`, `README.md` and `frontend/README.md` and checks every
   name written in `backticks` against all the repos. A name is **drift** when it used to exist and
   no longer does:
   - a path (with an extension) some repo deleted or renamed, that no tracked file ends with now;
   - a type (CamelCase) whose source file some repo deleted or renamed, declared nowhere now;
   - `Type.member` when the type exists, its file no longer names the member, and its history did;
   - a property key (dotted, three parts or more) some `.properties` file once set, mentioned
     nowhere now.

   Names that never existed in a repo (library classes, runtime folders, JSON-RPC methods,
   generated apps' files) can't be told from typos without a classpath, so they're left alone: the
   check reports only what it can prove, with no model. Fenced code, and lines with past-tense
   prose around them ("retired", "renamed", "was", "before", …, two lines either side), are
   skipped. `<!-- docdrift: ignore NAME -->` in a doc allows a name.
3. `drift_issues.py` keeps one `bug` issue per repo with findings, "Docs name things the code no
   longer has (weekly drift check)": opened, updated with a comment naming what's new and fixed,
   closed once the repo is clean. It reuses the dependency scan's Forgejo client and the issues
   token.

Runs are kept in `~/ai-env/docdrift/runs/<run>/` (`findings.json`, `findings.txt`, `weekly.log`;
newest 8), one line each in `~/ai-env/docdrift/results.log`.

```bash
~/git/ai/cluster-build/ops/docdrift/install.sh                    # install or update the agent
launchctl kickstart gui/$(id -u)/com.lantz.docdrift-weekly        # run it now
python3 ~/git/ai/cluster-build/ops/docdrift/check.py ~/git/ai --text   # check the working tree
python3 ops/docdrift/test_docdrift.py                             # tests (throwaway repos, fake Forgejo)
```

First run, 2026-11-22: two findings, both real: `ClusterMcpTools.findMcpTool()` in the router's
CLAUDE.md (it moved to mcpserver's `McpToolProvider`), fixed the same day.
