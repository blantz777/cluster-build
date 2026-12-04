# OpenRewrite, on demand

Automated refactoring recipes for any cluster repo, apps and libraries alike, without adding a
plugin to their builds. Never part of a build, `check` or CI: you run it, read the patch, and
commit what you want.

```bash
ops/rewrite/rewrite.sh ~/git/ai/<repo>                    # dry run, CommonStaticAnalysis
ops/rewrite/rewrite.sh ~/git/ai/<repo> <recipe>           # dry run, another recipe
ops/rewrite/rewrite.sh ~/git/ai/<repo> <recipe> --apply   # change the working tree, then spotlessApply
```

A dry run writes `<repo>/build/reports/rewrite/rewrite.patch`. Recipe modules (versions from
`rewrite-recipe-bom`): rewrite-static-analysis, rewrite-migrate-java, rewrite-spring,
rewrite-testing-frameworks. Useful recipes:

| Recipe | Does |
|---|---|
| `org.openrewrite.staticanalysis.CommonStaticAnalysis` (default) | A bundle of small clean-ups. Some clash with house style (it turns explicit static imports into `*`): take the parts you want |
| `org.openrewrite.java.testing.junit5.JUnit5BestPractices` | Test clean-ups (public modifiers, assertion forms) |
| `org.openrewrite.java.testing.assertj.Assertj` | JUnit assertions to AssertJ |
| `org.openrewrite.java.migrate.UpgradeToJava25` | Language features up to Java 25 (no Java 27 recipes yet) |
| `org.openrewrite.java.spring.boot4.UpgradeSpringBoot_4_0` | Spring Boot 4 migration steps (create_app's older apps) |

`rewriteDiscover` (with the same init script) lists every recipe.

**Why JDK 25.** OpenRewrite parses with the javac of the JVM that runs Gradle and has no Java 27
parser yet ("Unable to construct Java25Parser" on 27). `rewrite.sh` compiles with the normal JDK
first, then runs the recipe on JDK 25 (`REWRITE_JAVA_HOME`, default SDKMAN's `25-amzn`) without
recompiling. Plugin 7.39.0 with recipe BOM 3.37.0: plugin 7.40/7.41 and BOM 3.38 need
`rewrite-bom` 8.91.0, which wasn't on Maven Central on 2026-12-03; move up once it is.

Files: `rewrite.gradle` (the init script: plugin, recipe modules, recipe from `-Drewrite.recipe`;
main build only, not build-logic), `rewrite.sh` (the wrapper).
