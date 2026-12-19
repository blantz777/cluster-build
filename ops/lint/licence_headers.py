#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""SPDX licence headers on shell, Python, JavaScript and TypeScript files (cluster-build#55).

  licence_headers.py check <repo-dir>    exit 1 and list every tracked file without a header
  licence_headers.py apply <repo-dir>    add the header to those files

The header is two lines, after a `#!` line and a Python coding line if the file has them:

  # SPDX-License-Identifier: GPL-3.0-or-later      (// in JavaScript and TypeScript)
  # Copyright (C) 2026 Brian Lantz

A repo with COPYING.LESSER is a library (LGPL-3.0-or-later); one with LICENSE is GPL-3.0-or-later;
one with neither is left alone. Java is not handled here: Spotless adds its header (build-logic,
and each library's own build.gradle). Not touched: files git doesn't track, dependencies and build
output, test fixtures, and git-agent's scaffolds and templates, which become generated apps' code.
"""

import re
import subprocess
import sys
from pathlib import Path

HOLDER = "Copyright (C) 2026 Brian Lantz"
HASH = (".sh", ".py")
SLASH = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx")
SKIP = re.compile(
    r"(^|/)(node_modules|dist|build|vendor|\.venv|venv|site-packages|scaffolds|templates)/"
    r"|(^|/)(src/(main|test)/resources|fixtures?|golden)/"
)
CODING = re.compile(r"^#.*coding[:=]")


def licence_id(root):
    if (root / "COPYING.LESSER").exists():
        return "LGPL-3.0-or-later"
    if (root / "LICENSE").exists():
        return "GPL-3.0-or-later"
    return None


def files(root):
    out = subprocess.run(
        ["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    return [f for f in out if f.endswith(HASH + SLASH) and not SKIP.search(f)]


def has_header(text):
    return any("SPDX-License-Identifier:" in line for line in text.splitlines()[:6])


def with_header(text, name, ident):
    mark = "#" if name.endswith(HASH) else "//"
    header = [f"{mark} SPDX-License-Identifier: {ident}", f"{mark} {HOLDER}"]
    lines = text.split("\n")
    at = 0
    if lines and lines[0].startswith("#!"):
        at = 1
    if name.endswith(".py") and at < len(lines) and CODING.match(lines[at]):
        at += 1
    rest = lines[at:]
    gap = [] if (not rest or rest[0] == "") else [""]
    return "\n".join(lines[:at] + header + gap + rest)


def main(argv):
    if len(argv) != 3 or argv[1] not in ("check", "apply"):
        print(__doc__, file=sys.stderr)
        return 2
    root = Path(argv[2]).resolve()
    ident = licence_id(root)
    if ident is None:
        print(f"licence headers {root.name}: no licence file, skipped")
        return 0
    missing = []
    for name in files(root):
        path = root / name
        text = path.read_text()
        if has_header(text):
            continue
        missing.append(name)
        if argv[1] == "apply":
            path.write_text(with_header(text, name, ident))
    if argv[1] == "check":
        for name in missing:
            print(f"licence: {name} has no SPDX header (python3 ops/lint/licence_headers.py apply .)")
        print(f"licence headers {root.name}: {'FAILED, ' + str(len(missing)) + ' missing' if missing else 'clean'}")
        return 1 if missing else 0
    print(f"licence headers {root.name}: added to {len(missing)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
