#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Makes an app that builds only inside this workspace build on its own, for publishing it.

    standalone.py <repo dir> [--apply] [--licence apache-2.0] [--java-release N]

An app here builds through `build-logic` (the `net.blantz.app-conventions` plugin) and takes our
libraries as snapshots from the composite or the private registry, so a stranger's clone does not
build. This rewrites the repo so that it needs nothing but Maven Central and the plugin portal:

  build.gradle      the convention plugin is replaced by the same settings written out: Spotless,
                    Error Prone + NullAway, PMD, JaCoCo with the 95% gate (the app's
                    coverageExcludes are kept), the Tomcat pin, LICENSE and NOTICE in the boot jar
  net.blantz:*      each -SNAPSHOT becomes the newest release on Maven Central
  settings.gradle   the included build `../build-logic` goes
  pmd-ruleset.xml   a copy of build-logic's ruleset
  archunit_store    removed with the shared ArchUnit rules that used it

--licence apache-2.0 also changes the licence: LICENSE, a NOTICE, the header of every Java file
and the SPDX line of the other tracked files, and the README's Licence section.

Without --apply nothing is written: the plan is printed. With it, read `git diff` afterwards, and
run `./gradlew check bootJar` in a copy of the repo that has no sibling folders. Exit 2: the repo
is not one this can convert, with the reason.

Left to a person, and listed at the end of every run: what build-logic gave that a lone build
does not have (the container image, mutation testing, the dependency scan, ArchUnit rules, build
info), the README's and CLAUDE.md's build instructions, CI, and this workspace's lists.
"""

import argparse
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
CENTRAL = "https://repo.maven.apache.org/maven2"
PLUGIN = re.compile(r"^\s*id 'net\.blantz\.app-conventions'.*\n", re.M)
SNAPSHOT = re.compile(r"'net\.blantz:([\w.-]+):([\w.-]+)-SNAPSHOT'")
GPL_HEADER = re.compile(r"\A/\*\n \* Copyright \(C\) (\d{4}) (.+?)\n.*?GNU General Public License.*?\*/\n", re.S)
SPDX = re.compile(r"SPDX-License-Identifier: GPL-3\.0-or-later")

HEADERS = {
    "gpl": """/*
 * Copyright (C) 2026 Brian Lantz
 *
 * This program is free software: you can redistribute it and/or modify it under
 * the terms of the GNU General Public License as published by the Free Software
 * Foundation, either version 3 of the License, or (at your option) any later
 * version.
 *
 * This program is distributed in the hope that it will be useful, but WITHOUT ANY
 * WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
 * PARTICULAR PURPOSE. See the GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License along with
 * this program. If not, see <https://www.gnu.org/licenses/>.
 */
""",
    "apache-2.0": """/*
 * Copyright 2026 Brian Lantz
 * SPDX-License-Identifier: Apache-2.0
 */
""",
}

PLUGINS = [
    ("java", "    id 'java'"),
    ("jacoco", "    id 'jacoco'"),
    ("pmd", "    id 'pmd'"),
    ("com.diffplug.spotless", "    id 'com.diffplug.spotless' version '8.10.4'"),
    ("net.ltgt.errorprone", "    id 'net.ltgt.errorprone' version '5.2.0'"),
]

DEPENDENCIES = [
    ("org.jspecify:jspecify", "    compileOnly 'org.jspecify:jspecify:1.0.1'"),
    ("testCompileOnly 'org.jspecify", "    testCompileOnly 'org.jspecify:jspecify:1.0.1'"),
    ("junit-platform-launcher", "    testRuntimeOnly 'org.junit.platform:junit-platform-launcher'"),
    ("error_prone_core", "    errorprone 'com.google.errorprone:error_prone_core:2.53.0'"),
    ("nullaway", "    errorprone 'com.uber.nullaway:nullaway:0.14.4'"),
]

# What net.blantz.app-conventions did, written out. {release}, {header}, {excludes} are filled in.
TAIL = """
// ── Written out from the workspace's build conventions by ops/standalone (cluster-build) ──

// Tomcat 11.0.29 instead of Spring Boot 4.2.0's managed 11.0.27, for the security fixes of
// 2026-11-13. Drop this once Boot manages 11.0.29 or later.
ext['tomcat.version'] = '11.0.29'

// The Java release the class files are for: no older than the release the net.blantz libraries
// were built for, since an application cannot run on an older Java than its libraries.
def javaRelease = {release}

tasks.withType(JavaCompile).configureEach {{
    options.release = javaRelease
    options.encoding = 'UTF-8'
    def test = name.toLowerCase().contains('test')
    options.errorprone {{
        disableWarningsInGeneratedCode = true
        disable('StringConcatToTextBlock')
        error('DefaultCharset', 'StringCaseLocaleUsage', 'JavaTimeDefaultTimeZone',
              'FutureReturnValueIgnored', 'EmptyCatch', 'UnusedVariable', 'DirectInvocationOnMock',
              'IdentityHashMapUsage')
        if (test) {{
            disable('NullAway')
        }} else {{
            error('NullAway')
            option('NullAway:AnnotatedPackages', 'net.blantz')
        }}
    }}
}}

spotless {{
    java {{
        removeUnusedImports()
        googleJavaFormat()
        licenseHeader '''{header}'''
    }}
}}
tasks.named('compileJava') {{ dependsOn 'spotlessApply' }}

pmd {{
    toolVersion   = '7.29.0'
    consoleOutput = true
    ruleSets      = []                             // must be cleared when using ruleSetFiles
    ruleSetFiles  = files('pmd-ruleset.xml')
}}
tasks.named('pmdTest') {{ enabled = false }}
tasks.named('pmdMain') {{ mustRunAfter 'test' }}

tasks.named('test') {{
    useJUnitPlatform()
    finalizedBy 'jacocoTestReport'
}}

// Coverage: 95% of lines and of branches, without the classes listed.
def covered = {{ task ->
    task.classDirectories.setFrom(files({{
        sourceSets.main.output.classesDirs.collect {{
            fileTree(dir: it, excludes: {excludes})
        }}
    }}))
}}
tasks.named('jacocoTestReport') {{
    dependsOn 'test'
    reports {{
        xml.required  = true
        html.required = true
    }}
    covered(it)
}}
tasks.named('jacocoTestCoverageVerification') {{
    covered(it)
    violationRules {{
        rule {{
            limit {{ counter = 'LINE';   value = 'COVEREDRATIO'; minimum = 0.95 }}
            limit {{ counter = 'BRANCH'; value = 'COVEREDRATIO'; minimum = 0.95 }}
        }}
    }}
}}
tasks.named('check') {{ dependsOn 'jacocoTestCoverageVerification' }}

// The runnable jar carries the licence it is distributed under.
tasks.named('bootJar') {{
    from('.') {{
        include 'LICENSE', 'NOTICE', 'COPYING'
        into 'META-INF'
    }}
}}
"""

LEFT = [
    "Gone with build-logic, add back only if wanted: the container image (Jib), mutation testing "
    "(pitest), the dependency scan (dependencyCheck), the ArchUnit rules, buildHealth, and the "
    "commit in /actuator/info (appInfo).",
    "README.md and CLAUDE.md: the build instructions still say to build through cluster-build; "
    "say `./gradlew check` and `./gradlew bootJar`, and the Java version needed.",
    "CI: the repo needs a workflow of its own (pit-mcp's ci/check.sh is the model); it must not "
    "be in cluster-build's settings.gradle, check-all.sh or CI lists as an included build.",
    "The workspace map (~/git/ai/CLAUDE.md and its copy): the project's row.",
    "Prove it: copy the repo to a folder with no siblings and run `./gradlew check bootJar` there.",
]


class Refused(Exception):
    """The repo is not one this script can convert."""


def block_end(text, start):
    """The index just past the `}` that closes the `{` at or after `start`."""
    depth = 0
    for i in range(text.index("{", start), len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    raise Refused("unbalanced braces in the build file")


def take_block(text, name):
    """(text without the top-level `name { ... }` block and its comment lines above, the block)."""
    m = re.search(rf"^{re.escape(name)}\s*\{{", text, re.M)
    if not m:
        return text, ""
    end = block_end(text, m.start())
    start = m.start()
    lines = text[:start].split("\n")
    # Comment lines directly above the block describe it and go with it.
    while (len(lines) > 1 and lines[-2].lstrip().startswith("//")
           and "SPDX-License-Identifier" not in lines[-2]):
        start -= len(lines[-2]) + 1
        del lines[-2]
    return text[:start] + text[end:].lstrip("\n"), text[m.start():end]


def add_lines(text, block, wanted):
    """Adds each (marker, line) whose marker is not yet in the named block, before its `}`."""
    m = re.search(rf"^{re.escape(block)}\s*\{{", text, re.M)
    if not m:
        raise Refused(f"no top-level `{block} {{` block in build.gradle")
    end = block_end(text, m.start())
    body = text[m.start():end]
    new = [line for marker, line in wanted if marker not in body]
    return text[:end - 1] + "".join(line + "\n" for line in new) + text[end - 1:]


def release_of(artifact, fetch):
    """The newest release of net.blantz:<artifact> on Maven Central."""
    xml = fetch(f"{CENTRAL}/net/blantz/{artifact}/maven-metadata.xml")
    m = re.search(r"<release>([^<]+)</release>", xml or "")
    if not m:
        raise Refused(f"net.blantz:{artifact} has no release on Maven Central: publish it first")
    return m.group(1)


def convert_build(text, licence, release, fetch):
    """build.gradle without the convention plugin. Returns (new text, notes)."""
    if not PLUGIN.search(text):
        raise Refused("build.gradle does not use net.blantz.app-conventions: nothing to convert")
    if "net.blantz.frontend-conventions" in text:
        raise Refused("the repo builds a frontend through build-logic: not handled")
    notes = []
    text = PLUGIN.sub("", text)
    text, conventions = take_block(text, "appConventions")
    excludes = re.search(r"coverageExcludes\s*=\s*(\[[^\]]*\])", conventions)
    for other in re.findall(r"^\s*(\w+)\s*=", conventions, re.M):
        if other != "coverageExcludes":
            notes.append(f"appConventions.{other} was set and is dropped: see what it did")

    def released(m):
        version = release_of(m.group(1), fetch)
        notes.append(f"net.blantz:{m.group(1)} {m.group(2)}-SNAPSHOT -> {version} (Maven Central)")
        return f"'net.blantz:{m.group(1)}:{version}'"

    text = SNAPSHOT.sub(released, text)
    text = add_lines(text, "plugins", PLUGINS)
    text = add_lines(text, "dependencies", DEPENDENCIES)
    tail = TAIL.format(release=release, header=HEADERS[licence or "gpl"],
                       excludes=excludes.group(1) if excludes else "[]")
    if "org.springframework.boot" not in text:
        tail = re.sub(r"\n// Tomcat.*?\n\n", "\n", tail, flags=re.S)
        tail = tail[:tail.index("\n// The runnable jar")]
        notes.append("not a Spring Boot app: no Tomcat pin, nothing added to a boot jar")
    text = re.sub(r"\s*//[^\n]*\(\.\./build-logic\)", "", text)
    if licence:
        text = SPDX.sub("SPDX-License-Identifier: " + spdx(licence), text)
    return text.rstrip("\n") + "\n" + tail, notes


def convert_settings(text):
    """settings.gradle without the included build ../build-logic."""
    new, block = take_block(text, "pluginManagement")
    if "build-logic" not in block:
        return text
    return new


def spdx(licence):
    return {"apache-2.0": "Apache-2.0"}[licence]


def relicense_java(text, licence):
    """A Java file with the GPL notice replaced by the new licence's header."""
    return GPL_HEADER.sub(lambda m: HEADERS[licence], text, count=1)


def relicense_readme(text, name):
    """The README with its Licence section saying Apache-2.0."""
    m = re.search(r"^## Licen[cs]e\s*$", text, re.M)
    section = ("## Licence\n\nApache License, Version 2.0: see [LICENSE](LICENSE) and "
               "[NOTICE](NOTICE). The libraries inside the\nrunnable jar keep their own licences; "
               "`mcpserver` and `mcp-api` are LGPL-3.0-or-later.\n")
    if not m:
        return text.rstrip("\n") + "\n\n" + section
    rest = re.search(r"^## ", text[m.end():], re.M)
    return text[:m.start()] + section + ("\n" + text[m.end() + rest.start():] if rest else "")


def project_name(repo):
    """rootProject.name from settings.gradle, else the folder's name."""
    settings = repo / "settings.gradle"
    m = re.search(r"rootProject\.name\s*=\s*['\"]([^'\"]+)['\"]",
                  settings.read_text() if settings.is_file() else "")
    return m.group(1) if m else repo.name


def notice(name):
    return (f"{name}\nCopyright 2026 Brian Lantz\n\n"
            "This product is licensed under the Apache License, Version 2.0 (see LICENSE).\n\n"
            "The runnable jar also contains the libraries it is built on, unchanged, each\n"
            "under its own licence: among them mcpserver and mcp-api (net.blantz, GNU Lesser\n"
            "General Public License, version 3 or later), the Spring Framework and Spring\n"
            "Boot (Apache License, Version 2.0), and the MCP Java SDK (MIT License).\n")


def tracked(repo):
    out = subprocess.run(["git", "-C", str(repo), "ls-files"], text=True, check=False,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return [repo / line for line in out.stdout.splitlines()] if out.returncode == 0 else []


def plan(repo, licence, release, fetch, ruleset):
    """{path: new text, or None to delete} and the notes for the person."""
    build = repo / "build.gradle"
    if not build.is_file():
        raise Refused(f"no build.gradle in {repo} (a Kotlin or Maven build is not handled)")
    changes = {}
    text, notes = convert_build(build.read_text(), licence, release, fetch)
    changes[build] = text
    settings = repo / "settings.gradle"
    if settings.is_file():
        new = convert_settings(settings.read_text())
        if licence:
            new = SPDX.sub("SPDX-License-Identifier: " + spdx(licence), new)
        changes[settings] = new
    rules = ruleset.read_text()
    changes[repo / "pmd-ruleset.xml"] = rules
    store = repo / "src/test/resources/archunit_store"
    if store.is_dir():
        for f in sorted(store.iterdir()):
            changes[f] = None
    if licence:
        files = tracked(repo)
        if not files:
            raise Refused("--licence needs a git repository with tracked files")
        for f in files:
            if f in changes or not f.is_file() or f.name in ("LICENSE", "COPYING", "gradlew.bat"):
                continue
            try:
                old = f.read_text()
            except UnicodeDecodeError:
                continue
            new = relicense_java(old, licence) if f.suffix == ".java" else SPDX.sub(
                "SPDX-License-Identifier: " + spdx(licence), old)
            if f.name == "README.md":
                new = relicense_readme(new, repo.name)
            if new != old:
                changes[f] = new
            elif f.suffix == ".java" and not old.startswith(HEADERS[licence]):
                notes.append(f"{f.relative_to(repo)}: no GPL notice found, header left as it is")
        changes[repo / "LICENSE"] = (HERE / "apache-2.0.txt").read_text()
        changes[repo / "NOTICE"] = notice(project_name(repo))
        notes.append("NOTICE names mcpserver, mcp-api, Spring and the MCP SDK: check it against "
                     "what the jar really bundles")
    return changes, notes


def fetch_url(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as answer:
            return answer.read().decode("utf-8", "replace")
    except OSError:
        return None


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("repo")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--licence", choices=["apache-2.0"])
    ap.add_argument("--java-release", type=int, default=27)
    args = ap.parse_args(argv)
    repo = Path(args.repo).expanduser().resolve()
    try:
        changes, notes = plan(repo, args.licence, args.java_release, fetch_url,
                              WORKSPACE / "build-logic/src/main/resources/blantz-pmd-ruleset.xml")
    except Refused as e:
        print(f"standalone: {e}", file=sys.stderr)
        return 2
    headers = 0
    for path, text in changes.items():
        rel = path.relative_to(repo)
        if text is None:
            print(f"  delete  {rel}")
            if args.apply:
                path.unlink()
                if not any(path.parent.iterdir()):
                    path.parent.rmdir()
        elif not path.exists():
            print(f"  create  {rel}")
        elif path.read_text() != text:
            if path.suffix == ".java":
                headers += 1
            else:
                print(f"  change  {rel}")
        if text is not None and args.apply:
            path.write_text(text)
    if headers:
        print(f"  change  the licence header of {headers} Java files")
    for note in notes:
        print(f"  note    {note}")
    print("\nLeft to you:")
    for item in LEFT:
        print(f"  - {item}")
    print("\nWritten." if args.apply else "\nNothing written: run again with --apply.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
