#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Tests for upgrade.py: python3 test_upgrade.py (run by ops/lint/lint.sh)."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import upgrade

PATCH = """diff --git a/src/A.java b/src/A.java
index 1..2 100644
--- a/src/A.java
+++ b/src/A.java
@@ -1,5 +1,5 @@ org.x.RecipeOne, org.x.RecipeTwo
-old
+new
@@ -20,3 +20,3 @@
-old
+new
diff --git a/build.gradle b/build.gradle
--- a/build.gradle
+++ b/build.gradle
@@ -3,1 +3,1 @@ org.x.RecipeTwo
-a
+b
diff --git a/src/B.java b/src/B.java
@@ -1,1 +1,1 @@
-a
+b
"""


def test_patch_is_summarised_by_recipe():
    got = upgrade.summarise(PATCH)
    assert dict(got["org.x.RecipeOne"]) == {"src/A.java": 2}
    assert dict(got["org.x.RecipeTwo"]) == {"src/A.java": 2, "build.gradle": 1}
    assert dict(got["(unnamed)"]) == {"src/B.java": 1}
    assert upgrade.summarise("") == {}
    lines = upgrade.render(got)
    assert lines[0] == "  org.x.RecipeTwo: 2 file(s), 3 hunk(s)"  # most files first
    assert "      build.gradle" in lines
    assert upgrade.render({}) == ["  no changes"]
    many = upgrade.render({"r": {f"f{i}": 1 for i in range(9)}})
    assert many[-1] == "      ... and 3 more"


def test_moves_are_well_formed():
    assert list(upgrade.MOVES)[:3] == ["java-17", "java-21", "java-25"]
    for name, (what, recipes) in upgrade.MOVES.items():
        assert what and recipes, name
        assert all(r.startswith("org.openrewrite.") and " " not in r for r in recipes), name
    assert upgrade.MOVES["boot-4"][1][0].endswith("UpgradeSpringBoot_4_0")
    text = "\n".join(upgrade.show_moves())
    assert "junit-6: JUnit 5 to 6" in text and "    org.openrewrite.java.migrate.UpgradeToJava25" in text
    assert upgrade.REWRITE.name == "rewrite.sh"


def test_usage_and_dirty_tree():
    assert upgrade.main(["moves"]) == 0
    assert upgrade.main([]) == 2
    assert upgrade.main(["/no/such/dir", "boot-4"]) == 2
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        patch = repo / "x.patch"
        patch.write_text(PATCH)
        assert upgrade.main(["summary", str(patch)]) == 0
        (repo / "gradlew").write_text("#!/bin/sh\n")
        assert upgrade.main([tmp, "no-such-move"]) == 2
        subprocess.run(["git", "init", "-q", tmp], check=True)
        assert upgrade.changed(repo) == {"gradlew", "x.patch"}
        # Uncommitted work: --apply refuses before running anything.
        assert upgrade.main([tmp, "tidy", "--apply"]) == 2


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print(json.dumps({"passed": True}))
