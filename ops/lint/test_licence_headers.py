#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz
"""Tests for licence_headers.py: python3 ops/lint/test_licence_headers.py"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import licence_headers as lh  # noqa: E402


def repo(files, licence="LICENSE"):
    d = Path(tempfile.mkdtemp())
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    if licence:
        (d / licence).write_text("x")
    for name, text in files.items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=d, check=True)
    return d


def run(mode, d):
    return subprocess.run(
        [sys.executable, str(HERE / "licence_headers.py"), mode, str(d)], capture_output=True, text=True
    )


class Headers(unittest.TestCase):
    def test_header_goes_after_the_shebang_and_a_coding_line(self):
        self.assertEqual(
            lh.with_header("#!/bin/bash\n# does x\necho hi\n", "a.sh", "GPL-3.0-or-later"),
            "#!/bin/bash\n# SPDX-License-Identifier: GPL-3.0-or-later\n# Copyright (C) 2026 Brian Lantz\n\n# does x\necho hi\n",
        )
        out = lh.with_header("#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\nx = 1\n", "a.py", "GPL-3.0-or-later")
        self.assertEqual(out.splitlines()[:3], [
            "#!/usr/bin/env python3", "# -*- coding: utf-8 -*-", "# SPDX-License-Identifier: GPL-3.0-or-later"])

    def test_javascript_uses_slashes_and_a_file_without_shebang_starts_with_the_header(self):
        out = lh.with_header("import x from 'y'\n", "a.js", "LGPL-3.0-or-later")
        self.assertEqual(out.splitlines()[0], "// SPDX-License-Identifier: LGPL-3.0-or-later")
        self.assertEqual(out.splitlines()[1], "// Copyright (C) 2026 Brian Lantz")
        self.assertEqual(out.splitlines()[3], "import x from 'y'")

    def test_check_fails_then_apply_fixes_it_and_a_second_apply_changes_nothing(self):
        d = repo({"run.sh": "#!/bin/bash\necho\n", "src/app.js": "const a = 1\n", "x.py": "print()\n"})
        bad = run("check", d)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("run.sh has no SPDX header", bad.stdout)
        self.assertEqual(run("apply", d).returncode, 0)
        self.assertEqual(run("check", d).returncode, 0)
        before = (d / "run.sh").read_text()
        run("apply", d)
        self.assertEqual((d / "run.sh").read_text(), before)

    def test_scaffolds_fixtures_dependencies_and_untracked_files_are_left_alone(self):
        d = repo({
            "src/main/resources/scaffolds/a.ts": "x\n",
            "src/main/resources/templates/b.js": "x\n",
            "src/test/resources/f/run.sh": "x\n",
            "frontend/node_modules/p/i.js": "x\n",
            "README.md": "x\n",
        })
        (d / "loose.sh").write_text("untracked\n")
        self.assertEqual(run("check", d).returncode, 0)

    def test_a_library_gets_the_lgpl_id_and_a_repo_without_a_licence_is_skipped(self):
        d = repo({"a.sh": "echo\n"}, licence="COPYING.LESSER")
        run("apply", d)
        self.assertIn("LGPL-3.0-or-later", (d / "a.sh").read_text())
        none = repo({"a.sh": "echo\n"}, licence=None)
        self.assertEqual(run("check", none).returncode, 0)
        self.assertNotIn("SPDX", (none / "a.sh").read_text())


if __name__ == "__main__":
    unittest.main()
