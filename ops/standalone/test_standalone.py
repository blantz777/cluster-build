#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for standalone.py: python3 test_standalone.py (run by ops/lint/lint.sh)."""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import standalone

BUILD = """// SPDX-License-Identifier: GPL-3.0-or-later
plugins {
    id 'org.springframework.boot' version '4.2.0'
    id 'net.blantz.app-conventions'    // Java 27, Spotless, PMD, JaCoCo (../build-logic)
}

// Coverage gate is on; only the main class is excluded.
appConventions {
    coverageExcludes = ['**/DemoApplication.class']
    mutationExcludes = ['net.blantz.demo.X']
}

group = 'net.blantz'

dependencies {
    implementation 'net.blantz:mcpserver:2.1.2-SNAPSHOT'
    testImplementation 'org.springframework.boot:spring-boot-starter-test'
}

bootJar { enabled = true }
"""
SETTINGS = """// SPDX-License-Identifier: GPL-3.0-or-later
pluginManagement {
    includeBuild '../build-logic'    // net.blantz.app-conventions
    repositories { gradlePluginPortal() }
}
rootProject.name = 'demo-mcp'
"""
JAVA = standalone.HEADERS["gpl"] + "package net.blantz.demo;\n\nclass A {}\n"
METADATA = "<metadata><versioning><release>2.1.1</release></versioning></metadata>"


def fetch(url):
    assert url == standalone.CENTRAL + "/net/blantz/mcpserver/maven-metadata.xml", url
    return METADATA


def check(condition, what):
    if not condition:
        raise AssertionError(what)


def test_build():
    text, notes = standalone.convert_build(BUILD, None, 27, fetch)
    check("app-conventions" not in text and "appConventions" not in text, "the plugin is gone")
    check("build-logic" not in text and "Coverage gate is on" not in text, "its comments too")
    check("'net.blantz:mcpserver:2.1.1'" in text and "SNAPSHOT" not in text, "the release")
    check("    id 'com.diffplug.spotless' version '8.10.4'\n" in text, "plugins added")
    check("    id 'net.ltgt.errorprone' version '5.2.0'\n}" in text, "inside the plugins block")
    check("    errorprone 'com.uber.nullaway:nullaway:0.14.4'\n}" in text, "dependencies added")
    check("excludes: ['**/DemoApplication.class'])" in text, "the coverage excludes are kept")
    check("def javaRelease = 27\n" in text, "the release")
    check("GNU General Public License" in text, "the GPL header stays without --licence")
    check("ext['tomcat.version']" in text and "tasks.named('bootJar')" in text, "Boot parts")
    check(text.count("{") == text.count("}"), "balanced braces")
    check(any("mutationExcludes" in n for n in notes), "a dropped setting is noted")
    check(any("2.1.2-SNAPSHOT -> 2.1.1" in n for n in notes), "the version change is noted")
    again, _ = standalone.convert_build(
        text.replace("id 'java'", "id 'java'\n    id 'net.blantz.app-conventions'"), None, 27, fetch)
    check(again.count("id 'jacoco'") == 1, "nothing is added twice")


def test_build_licence_and_plain_java():
    text, _ = standalone.convert_build(BUILD, "apache-2.0", 24, fetch)
    check(text.startswith("// SPDX-License-Identifier: Apache-2.0\n"), "the SPDX line")
    check("SPDX-License-Identifier: Apache-2.0\n */\n'''" in text, "the Apache header")
    check("def javaRelease = 24\n" in text, "the release asked for")
    plain, notes = standalone.convert_build(
        BUILD.replace("    id 'org.springframework.boot' version '4.2.0'\n", "")
        .replace("    testImplementation 'org.springframework.boot:spring-boot-starter-test'\n", "")
        .replace("bootJar { enabled = true }\n", ""), None, 27, fetch)
    check("tomcat" not in plain and "bootJar" not in plain, "no Boot parts without Boot")
    check(any("not a Spring Boot app" in n for n in notes), "and it says so")


def test_refusals():
    for text, why in ((BUILD.replace("net.blantz.app-conventions", "java"), "nothing to convert"),
                      (BUILD + "id 'net.blantz.frontend-conventions'", "frontend"),
                      (BUILD.replace("dependencies {", "deps {"), "dependencies")):
        try:
            standalone.convert_build(text, None, 27, fetch)
        except standalone.Refused as e:
            check(why in str(e), f"{why} in {e}")
        else:
            raise AssertionError(f"not refused: {why}")
    try:
        standalone.convert_build(BUILD, None, 27, lambda url: "<metadata/>")
    except standalone.Refused as e:
        check("publish it first" in str(e), str(e))
    else:
        raise AssertionError("an unpublished library is refused")


def test_settings():
    check(standalone.convert_settings(SETTINGS)
          == "// SPDX-License-Identifier: GPL-3.0-or-later\nrootProject.name = 'demo-mcp'\n",
          "the included build goes, the SPDX line stays")
    other = "pluginManagement {\n    repositories { gradlePluginPortal() }\n}\n"
    check(standalone.convert_settings(other) == other, "another pluginManagement block stays")


def test_relicense():
    new = standalone.relicense_java(JAVA, "apache-2.0")
    check(new == standalone.HEADERS["apache-2.0"] + "package net.blantz.demo;\n\nclass A {}\n", new)
    check(standalone.relicense_java(new, "apache-2.0") == new, "a second run changes nothing")
    readme = "# demo\n\n## Licence\n\nGPL-3.0-or-later; see `LICENSE`.\n\n## After\n\nx\n"
    out = standalone.relicense_readme(readme, "demo")
    check("GPL" not in out.split("LGPL")[0] and "## After\n\nx\n" in out, out)
    check(out.count("## Licence") == 1 and "Apache License, Version 2.0" in out, out)
    check("## Licence" in standalone.relicense_readme("# demo\n", "demo"), "added when missing")


def test_plan_on_a_repo():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "checkout"
        (repo / "src/main/java").mkdir(parents=True)
        (repo / "src/test/resources/archunit_store").mkdir(parents=True)
        (repo / "build.gradle").write_text(BUILD)
        (repo / "settings.gradle").write_text(SETTINGS)
        (repo / "src/main/java/A.java").write_text(JAVA)
        (repo / "src/test/resources/archunit_store/stored.rules").write_text("x")
        (repo / "README.md").write_text("# demo\n")
        (repo / "LICENSE").write_text("GPL text")
        ruleset = Path(tmp) / "ruleset.xml"
        ruleset.write_text("<ruleset/>")
        for cmd in (["init", "-q"], ["add", "."]):
            subprocess.run(["git", "-C", str(repo), *cmd], check=True)
        changes, notes = standalone.plan(repo, "apache-2.0", 27, fetch, ruleset)
        check(changes[repo / "pmd-ruleset.xml"] == "<ruleset/>", "the ruleset is copied")
        check(changes[repo / "src/test/resources/archunit_store/stored.rules"] is None, "store")
        check(changes[repo / "src/main/java/A.java"].startswith("/*\n * Copyright 2026"), "java")
        check(changes[repo / "LICENSE"].lstrip().startswith("Apache License"), "LICENSE")
        check(changes[repo / "NOTICE"].startswith("demo-mcp\n"), "NOTICE is named by the project")
        check("Apache-2.0" in changes[repo / "settings.gradle"], "settings' SPDX line")
        check("Apache License" in changes[repo / "README.md"], "README")
        check(any("NOTICE" in n for n in notes), "the NOTICE is flagged for a look")
        plain, _ = standalone.plan(repo, None, 27, fetch, ruleset)
        check(repo / "LICENSE" not in plain and repo / "src/main/java/A.java" not in plain,
              "without --licence the licence is not touched")
        (repo / "build.gradle").unlink()
        try:
            standalone.plan(repo, None, 27, fetch, ruleset)
        except standalone.Refused as e:
            check("no build.gradle" in str(e), str(e))
        else:
            raise AssertionError("a repo without build.gradle is refused")


if __name__ == "__main__":
    for name, test in sorted(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
