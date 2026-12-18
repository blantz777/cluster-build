#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Runs the OpenRewrite recipes for one upgrade move on a repo, in order, and says what each did.

    upgrade.py moves                              the moves and their recipes
    upgrade.py <repo dir> <move> [--apply]        run the move's recipes, one after another
    upgrade.py summary <rewrite.patch>            what a dry run's patch would change, by recipe

A move is a named, ordered list of recipes (MOVES below; every name was checked against
`rewriteDiscover` with the recipe BOM in cluster-build/ops/rewrite/rewrite.gradle). Each recipe
runs through cluster-build/ops/rewrite/rewrite.sh, which adds OpenRewrite by an init script and
never touches the build.

Without --apply every recipe is a dry run: its patch (build/reports/rewrite/rewrite.patch) is
read and summarised by the recipe that made each change, and kept as rewrite-<n>.patch beside
it. Dry runs of later recipes see the code as it is, not as earlier recipes would leave it.

With --apply each recipe changes the working tree (then spotlessApply), and the files it touched
are listed, so the changes can be explained recipe by recipe. --apply needs a clean working tree
(commit or stash first): the diff is the record of what the recipes did.

Exit 0: ran; 1: a recipe failed; 2: usage, or a dirty tree with --apply.
"""

import re
import shutil
import subprocess
import sys
from collections import OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REWRITE = HERE.parents[2] / "ops" / "rewrite" / "rewrite.sh"

MOVES = OrderedDict([
    ("java-17", ("Java 8 or 11 to 17", ["org.openrewrite.java.migrate.UpgradeToJava17"])),
    ("java-21", ("to Java 21 (includes 17)", ["org.openrewrite.java.migrate.UpgradeToJava21"])),
    ("java-25", ("to Java 25 (includes 21); the newest the recipes know. 26 and 27 are by hand",
                 ["org.openrewrite.java.migrate.UpgradeToJava25"])),
    ("jakarta", ("javax.* to jakarta.* (EE 9), then the EE 10 and 11 API changes",
                 ["org.openrewrite.java.migrate.jakarta.JavaxMigrationToJakarta",
                  "org.openrewrite.java.migrate.jakarta.JakartaEE10",
                  "org.openrewrite.java.migrate.jakarta.JakartaEE11"])),
    ("boot-3", ("Spring Boot 2.x to 3.5 (brings Framework 6.2, jakarta, the property renames)",
                ["org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_5"])),
    ("boot-4", ("Spring Boot 3.5 to 4.0, then the 4.1 property renames; 4.2 is by hand",
                ["org.openrewrite.java.spring.boot4.UpgradeSpringBoot_4_0",
                 "org.openrewrite.java.spring.boot4.SpringBootProperties_4_1"])),
    ("junit-5", ("JUnit 4 to 5", ["org.openrewrite.java.testing.junit5.JUnit4to5Migration",
                                  "org.openrewrite.java.testing.junit5.JUnit5BestPractices"])),
    ("junit-6", ("JUnit 5 to 6", ["org.openrewrite.java.testing.junit6.JUnit5to6Migration",
                                  "org.openrewrite.java.testing.junit.JUnit6BestPractices"])),
    ("mockito", ("Mockito 1 to 5", ["org.openrewrite.java.testing.mockito.Mockito1to5Migration",
                                    "org.openrewrite.java.testing.mockito.MockitoBestPractices"])),
    ("tidy", ("no version change: common static-analysis fixes, to separate noise from an "
              "upgrade's own diff (run it first, commit, then the move)",
              ["org.openrewrite.staticanalysis.CommonStaticAnalysis"])),
])

FILE = re.compile(r"^diff --git a/(\S+) b/")
HUNK = re.compile(r"^@@ [^@]+ @@ ?(.*)$")


def summarise(patch_text):
    """A rewrite.patch → {recipe: {file: hunks}}. OpenRewrite writes the recipes that made a
    change after the first @@ header of each file, commas between."""
    out = OrderedDict()
    current = None
    last = ["(unnamed)"]
    for line in patch_text.splitlines():
        m = FILE.match(line)
        if m:
            current = m.group(1)
            last = ["(unnamed)"]
            continue
        m = HUNK.match(line)
        if m and current:
            # Only a file's first hunk carries the names; the rest of its hunks are theirs too.
            names = [n.strip() for n in m.group(1).split(",") if n.strip()] or last
            last = names
            for name in names:
                files = out.setdefault(name, OrderedDict())
                files[current] = files.get(current, 0) + 1
    return out


def render(summary):
    if not summary:
        return ["  no changes"]
    lines = []
    for recipe, files in sorted(summary.items(), key=lambda kv: -len(kv[1])):
        hunks = sum(files.values())
        lines.append(f"  {recipe}: {len(files)} file(s), {hunks} hunk(s)")
        lines += [f"      {f}" for f in list(files)[:6]]
        if len(files) > 6:
            lines.append(f"      ... and {len(files) - 6} more")
    return lines


def changed(repo):
    """The files that differ from HEAD (tracked changes and new files), as a set."""
    done = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                          capture_output=True, text=True, check=False)
    return {line[3:].split(" -> ")[-1] for line in done.stdout.splitlines() if line.strip()}


def show_moves():
    lines = []
    for name, (what, recipes) in MOVES.items():
        lines.append(f"{name}: {what}")
        lines += [f"    {r}" for r in recipes]
    return lines


def main(argv):
    if argv[:1] == ["moves"]:
        print("\n".join(show_moves()))
        return 0
    if argv[:1] == ["summary"] and len(argv) == 2 and Path(argv[1]).is_file():
        print("\n".join(render(summarise(Path(argv[1]).read_text(errors="replace")))))
        return 0
    apply = "--apply" in argv
    args = [a for a in argv if a != "--apply"]
    if len(args) != 2 or args[1] not in MOVES or not (Path(args[0]) / "gradlew").exists():
        print("usage: upgrade.py moves | <repo dir> <move> [--apply] | summary <patch>\n"
              f"moves: {', '.join(MOVES)}", file=sys.stderr)
        return 2
    repo = Path(args[0]).resolve()
    what, recipes = MOVES[args[1]]
    if apply and changed(repo):
        print(f"upgrade: {repo} has uncommitted changes; commit or stash them first, so the "
              "diff shows only what the recipes did", file=sys.stderr)
        return 2
    print(f"{repo.name}: {args[1]} ({what}); {'applying' if apply else 'dry run'}")
    before = changed(repo)
    for n, recipe in enumerate(recipes, 1):
        print(f"[{n}/{len(recipes)}] {recipe}")
        cmd = [str(REWRITE), str(repo), recipe] + (["--apply"] if apply else [])
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if done.returncode != 0:
            print((done.stdout + done.stderr)[-3000:])
            print(f"upgrade: {recipe} failed; fix that (or the build) before going on",
                  file=sys.stderr)
            return 1
        if apply:
            now = changed(repo)
            new = sorted(now - before)
            print(f"  {len(new)} file(s) newly changed" + (":" if new else ""))
            print("\n".join(f"      {f}" for f in new[:12]))
            before = now
        else:
            patch = repo / "build" / "reports" / "rewrite" / "rewrite.patch"
            text = patch.read_text(errors="replace") if patch.exists() else ""
            print("\n".join(render(summarise(text))))
            if text:
                shutil.copy(patch, patch.with_name(f"rewrite-{n}.patch"))
                print(f"  patch: {patch.with_name(f'rewrite-{n}.patch')}")
                patch.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
