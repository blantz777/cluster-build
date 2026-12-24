# Renovate (cluster-build#22)

Version-bump pull requests for the `ai` repos named in `config.js` (31 since 2026-12-24, when the
four MCP servers with builds of their own, forgejo-mcp, api-compat-mcp, pit-mcp and apache-mcp,
moved to `ai` and were added), gated by each repo's CI check.
Nothing merges itself and nothing deploys: you merge, and deploys stay by hand. The generated apps
in the `apps` org are left out.

- **Config:** `config.js`, the whole configuration (no `renovate.json` in the repos, no onboarding
  PRs). Account: `renovate` on Forgejo, token in `~/.config/renovate/token` (mode 600).
- **When:** Saturdays at 10:05, 11:05, 12:05 and 13:05 (login agent `net.blantz.renovate-weekly`),
  away from the night jobs and deploy windows, since every PR starts a check-all on CI's one
  runner. At most 3 Renovate PRs open across the org and 2 new an hour; a release waits 3 days.
- **Grouping:** one PR per family (Spring Boot, LangChain4j, test libraries, Gradle wrapper);
  other minor and patch bumps grouped per repo (npm and Python each on their own); majors one PR
  each.
- **Left alone (by hand):**
  - Jackson 2 (`com.fasterxml.jackson.*`): the libraries' `jacksonVersion` must equal Boot's
    managed `jackson-2-bom`, so it moves with a Spring Boot bump (the Boot PR says so).
  - `langchain4j-mcp` in mcpclient and mcpserver stays on its `-betaNN` line.
  - build-logic's pins with reasons (`ext['tomcat.version']`, Logback) are properties Renovate
    doesn't read, so it can't move or drop them; drop the Tomcat one once Boot manages a newer one.
  - git-agent's `src/main/resources/scaffolds/**`: what every generated app starts from; change it
    on purpose, with create_app runs (git-agent#24).
  - DJL in ingest-watcher, forced to 0.28.0: later releases have no `osx-x86_64` build (mini3).
- **Gradle wrapper** updates run the repo's own `gradlew` (`allowedUnsafeExecutions`).

First dry run (2026-11-24): 62 branches across the 16 repos, many of them npm majors in spock,
mealie-helper and cluster-build's docs, the Gradle 9.9.2 wrapper everywhere, dependency-check 12.2.2
/ 13.0.0 and JUnit 5.14 / 6.1 in the libraries. With 3 open at a time they come in over weeks.

```bash
~/git/ai/cluster-build/ops/renovate/install.sh               # install Renovate + the agent
~/git/ai/cluster-build/ops/renovate/install.sh --no-agent    # Renovate only
~/git/ai/cluster-build/ops/renovate/run.sh --dry-run ai/mcp-api   # what it would do, no writes
launchctl kickstart gui/$(id -u)/net.blantz.renovate-weekly   # run now
tail ~/ai-env/renovate/results.log                           # one line per run; logs/ has each run
```
