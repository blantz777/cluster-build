# Skills

Claude skills for this workspace, kept in git so every session can use them: each folder is one
skill, a `SKILL.md` (front matter with `name` and `description`, then the steps) and the scripts
it runs.

| Skill | What it does |
|---|---|
| [kill-mutants](kill-mutants/SKILL.md) | Runs PIT on the classes a change touched in a scratch copy, lists the surviving mutants with a rule for each, and keeps a ledger of the ones left on purpose (cluster-build#58) |

**Claude Code** loads skills from `~/.claude/skills`; link one in once per machine:

```bash
ln -s ~/git/ai/cluster-build/skills/kill-mutants ~/.claude/skills/kill-mutants
```

**The router and git-agent** bundle their skills in their own jars
(`Ai-router/src/main/resources/skills/<name>/SKILL.md`, and git-agent's copy; see "Agent Skills" in
the workspace `CLAUDE.md`). A skill here reaches them only when it is copied there; keep
`SKILL.md` under the router's 8,000 characters (`skills.inject.max-chars`) so it can be.

Each skill's scripts have tests beside them (`scripts/test_*.py`), run by `ops/lint/lint.sh`.
