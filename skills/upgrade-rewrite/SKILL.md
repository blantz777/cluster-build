---
name: upgrade-rewrite
description: Upgrade the JDK, Spring Boot, Jakarta EE, JUnit or Mockito in a Java repo by running the right OpenRewrite recipes in the right order for the mechanical part, then working the compile and test failures that remain from a table of known breakages per version, across a composite build (build-logic first, then each repo). Use when asked to move to a newer Java, Spring Boot, Jakarta or JUnit version, or to explain what an upgrade changed.
metadata:
  author: Brian A Lantz
  version: "1.0"
allowed-tools: Bash Read Edit Write
---

# Upgrade JDK, Spring Boot, Jakarta or JUnit with OpenRewrite

An upgrade is two jobs. The mechanical one (renamed packages, moved classes, renamed
properties, replaced annotations) a recipe does better than a person, the same way in every
repo. The other (changed defaults, removed features, tools that lag) no recipe does: that is the
breakage table below and the release notes. Do them in that order and keep
them apart in the diff, so every change can be explained as "recipe X" or "by hand, because Y".

The script is in `scripts/` beside this file (`~/git/ai/cluster-build/skills/upgrade-rewrite`).
It drives `cluster-build/ops/rewrite/rewrite.sh`, which adds OpenRewrite by an init script:
the plugin is never committed to a build.

## Rules

- One move at a time (Java, then Boot, then tests), each ending in a passing `check` before
  the next. Never skip a Boot major: 2.x goes to 3.5 before 4.
- Recipes and hand edits go in separate commits (when asked to commit), recipes first.
- Never make a failure go away by lowering a gate, deleting a test or pinning an old version
  "for now" without saying so. A pin is a finding to report.
- `--apply` only on a clean working tree; other sessions leave uncommitted work in
  `~/git/ai/<repo>`, so check `git status` first and use a scratch clone if it is not clean.
- Not while CI or another build runs. Don't commit, push or deploy unless asked.

## Steps

1. **Know where you are and where to.** Current versions: `build-logic`'s
   `net.blantz.app-conventions` for the apps, each library's own `build.gradle`, the JDK in
   `~/.sdkman/candidates/java/current`. Read the target's release notes and migration guide
   before anything else, and list what applies here.

2. **See what the recipes would do.**

   ```bash
   ~/git/ai/cluster-build/skills/upgrade-rewrite/scripts/upgrade.py moves
   ~/git/ai/cluster-build/skills/upgrade-rewrite/scripts/upgrade.py ~/git/ai/<repo> <move>
   ```

   A dry run of each recipe of the move, in order, with the files each would change and the
   patch kept as `build/reports/rewrite/rewrite-<n>.patch`. Read the patches. Run `tidy` first
   if the repo has never been through OpenRewrite, and deal with that separately: it is
   noise in an upgrade's diff.

3. **Order of work in the composite build.** `build-logic` first (the plugin and dependency
   versions every app takes: the Boot plugin, Spotless, PMD, JaCoCo, Error Prone, PIT), then
   the libraries from the bottom of the dependency graph up (mcp-api; mcpclient, mcpserver,
   rag-common, cloud-chat, app-commons, frontend-protocols), then the apps. A library keeps its
   own build file: bump it there. `./check-all.sh <repo>` checks a repo with everything that
   depends on it.

4. **Apply the recipes** to one repo: `upgrade.py ~/git/ai/<repo> <move> --apply`. It runs
   `spotlessApply` after each recipe and lists the files each one newly changed. Then set the
   versions the recipe cannot know here (build-logic's pins), and compile.

5. **Work the failures** in this order: build script and plugin errors, compile errors, test
   failures, the static gates (PMD, Error Prone, `buildHealth`, coverage), then the mutation
   gate. For each, look in the table below first, then the migration guide. Fix causes; note
   every hand edit with its reason as you go.

6. **Run it for real.** `./check-all.sh <repo>`, then start the app and call it once: changed
   defaults (JSON shapes, error responses, header handling, timeouts) show only at run time.

7. **Report**: versions before and after; changes by recipe (from the dry-run summary);
   hand edits, each with its reason; anything pinned or left, and why.

## The moves

| Move | Recipes, in order | What stays by hand |
|---|---|---|
| `java-17`, `java-21`, `java-25` | `UpgradeToJava<N>` (each includes the ones before) | the toolchain: Gradle, Spotless, PMD, Lombok, Error Prone must support the new JDK; `--add-opens` flags in `run.sh`; anything after 25 |
| `jakarta` | `JavaxMigrationToJakarta`, `JakartaEE10`, `JakartaEE11` | libraries with no Jakarta version; XML and `META-INF/services` names |
| `boot-3` | `UpgradeSpringBoot_3_5` | Boot 3's changed defaults (table) |
| `boot-4` | `UpgradeSpringBoot_4_0`, `SpringBootProperties_4_1` | Jackson, the split starters, test support (table); 4.2 |
| `junit-5`, `junit-6` | `JUnit4to5Migration` + best practices; `JUnit5to6Migration` + best practices | custom runners and rules; a pinned `junit-platform-launcher` |
| `mockito` | `Mockito1to5Migration`, `MockitoBestPractices` | final-class mocking setup, strictness failures |

## Known breakages

**JDK**
- 17: strong encapsulation: reflection into `java.*` fails without `--add-opens`; the Security
  Manager is deprecated. 21: virtual threads arrive (`spring.threads.virtual.enabled`).
  24 and later: `synchronized` no longer pins virtual threads; the Security Manager cannot be
  enabled.
- Tools lag the JDK. Java 27 here needed at least Gradle 9.8, Spotless 8.10
  (google-java-format 1.36), PMD 7.29 and Lombok 1.18.48. OpenRewrite itself has no Java 27
  parser yet: `rewrite.sh` runs recipes on JDK 25 (`REWRITE_JAVA_HOME`) against classes the
  normal JDK compiled.
- A new JDK on mini3 needs Full Disk Access granted to the new `java` (ingest-watcher's
  CLAUDE.md, "After a JDK change").

**Spring Boot 3** (from 2.7): Java 17 minimum; `javax.*` to `jakarta.*`; auto-configuration
listed in `META-INF/spring/…AutoConfiguration.imports`, not `spring.factories`; a trailing
slash no longer matches a mapping; Spring Security's `WebSecurityConfigurerAdapter` is gone
(a `SecurityFilterChain` bean); property renames (the recipe does them; check custom ones).

**Spring Boot 4** (what the apps met, 2026-11; build-logic README, "Spring Boot 4 and Jackson")
- Jackson 3 (`tools.jackson.*`) is the default. Code on Jackson 2 adds `spring-boot-jackson2`
  and sets `spring.http.converters.preferred-json-mapper=jackson2`. Never set
  `jackson-bom.version` (it is the Jackson 3 BOM); Jackson 2 is `jackson-2-bom.version`.
- Starters are split: `spring-boot-starter-web` becomes `spring-boot-starter-webmvc`; test
  slices and `@AutoConfigureMockMvc` need `spring-boot-starter-webmvc-test` (others:
  `spring-boot-starter-<module>-test`).
- `@MockBean`/`@SpyBean` become `@MockitoBean`/`@MockitoSpyBean`. `TestRestTemplate` is
  deprecated for removal: `RestTestClient` with `@AutoConfigureRestTestClient`.
- JUnit 6 (a pinned `junit-platform-launcher` must be 6.x); Logback 1.6 (keep logback-classic
  and logback-core in step); Tomcat 11 / Servlet 6.1; Spring's `SseEmitter` writes `data: `
  with a space.

**JUnit 6**: Java 17 minimum; one version number for Platform, Jupiter and Vintage; JUnit 4
tests need the Vintage engine or the `junit-5` move first.

The release notes decide; this is only what was met here.

## Here

- Recipe versions are pinned in `cluster-build/ops/rewrite/rewrite.gradle` (plugin 7.39.0,
  recipe BOM 3.37.0). A newer Boot or Java may need a newer BOM: bump it there first, and
  list what exists with `./gradlew -I …/rewrite.gradle rewriteDiscover` in a repo.
- Apps that create_app generated carry their own Boot version
  (`git-agent.create-app.spring-boot-version`); change that with the apps.
- The `update-spring-boot` skill in `~/.claude/skills` is the short form for a Boot bump with
  no recipes; this skill replaces it when a major version or the JDK moves.
