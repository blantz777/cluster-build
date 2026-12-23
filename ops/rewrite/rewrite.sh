#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# OpenRewrite on demand (cluster-build#35 follow-up, 2026-12-03): runs a recipe on one repo.
#   ops/rewrite/rewrite.sh <repo-dir> [recipe] [--apply]
# Without --apply: a dry run; the changes it would make are in <repo>/build/reports/rewrite/rewrite.patch.
# With --apply: makes them in the working tree, then spotlessApply. Review and commit them yourself.
# Default recipe: org.openrewrite.staticanalysis.CommonStaticAnalysis. Others, for example
#   org.openrewrite.java.testing.junit5.JUnit5BestPractices
#   org.openrewrite.java.migrate.UpgradeToJava25   (language features up to 25)
#   org.openrewrite.java.spring.boot4.UpgradeSpringBoot_4_0
# (the modules are in rewrite.gradle; `rewriteDiscover` lists every recipe).
#
# OpenRewrite parses with the javac of the JVM running Gradle and has no Java 27 parser yet, so the
# recipe runs on JDK 25 (REWRITE_JAVA_HOME) against the classes the normal JDK just compiled.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
dir=${1:?usage: rewrite.sh <repo-dir> [recipe] [--apply]}
shift
recipe=org.openrewrite.staticanalysis.CommonStaticAnalysis
task=rewriteDryRun
for a in "$@"; do
    case $a in
        --apply) task=rewriteRun ;;
        *) recipe=$a ;;
    esac
done
jdk=${REWRITE_JAVA_HOME:-$HOME/.sdkman/candidates/java/25-amzn}
[[ -x $jdk/bin/java ]] || { echo "rewrite: no JDK at $jdk (set REWRITE_JAVA_HOME)" >&2; exit 2; }
cd "$dir"
skip=(-x compileJava -x compileTestJava)
# A library with test fixtures (app-commons) has a third compile task the recipe JDK can't run.
[[ ! -d src/testFixtures ]] || skip+=(-x compileTestFixturesJava)
if grep -q "net.blantz.frontend-conventions" build.gradle 2>/dev/null; then
    skip+=(-x npmSetup -x npmInstall -x npmBuild)
fi
echo "rewrite: compiling $(basename "$PWD")"
./gradlew --no-daemon -q classes testClasses
echo "rewrite: $task $recipe (JDK $("$jdk/bin/java" -version 2>&1 | head -1))"
JAVA_HOME=$jdk ./gradlew --no-daemon -q -I "$here/rewrite.gradle" "-Drewrite.recipe=$recipe" \
    "$task" "${skip[@]}"
if [[ $task == rewriteRun ]]; then
    ./gradlew --no-daemon -q spotlessApply
    git status --short
else
    patch=build/reports/rewrite/rewrite.patch
    if [[ -s $patch ]]; then
        echo "rewrite: $(grep -c '^diff --git' "$patch") file(s) would change: $PWD/$patch"
    else
        echo "rewrite: no changes"
    fi
fi
