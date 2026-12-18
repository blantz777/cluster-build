#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Records one CI check or deploy for node exporter's textfile collector (Ai-router#1 phase E).

    textfile_event.py <metric> <label>=<value> <outcome> [<seconds>]

e.g. `textfile_event.py ci_check repo=Ai-router pass 312` or
`textfile_event.py deploy service=router rolled-back`. It rewrites
$TEXTFILE_DIR/<metric>-<value>.prom (default ~/ai-env/node-exporter/textfile, where
ops/monitoring/node/install.sh points node_exporter) with

    <metric>_last_timestamp_seconds{<label>, outcome}   when each outcome last happened
    <metric>_total{<label>, outcome}                    how many of each (a counter)
    <metric>_duration_seconds{<label>}                  the last one's duration, when given

keeping the other outcomes' lines from the file it replaces. No textfile directory (a host
without the node exporter): nothing is written. It never fails its caller: any error is printed
and the exit status is 0.
"""

import os
import re
import sys
import tempfile
import time
from pathlib import Path

LINE = re.compile(r'^([a-z_]+)\{([^}]*)\} (\S+)$')
NAME = re.compile(r'^[a-z_]+$')
VALUE = re.compile(r'^[A-Za-z0-9._-]+$')

HELP = {
    "last_timestamp_seconds": ("gauge", "When each outcome last happened (Unix time)"),
    "total": ("counter", "How many of each outcome"),
    "duration_seconds": ("gauge", "How long the last one took"),
}


def read(path):
    """{(name, labels): value} from an earlier file."""
    found = {}
    if path.exists():
        for line in path.read_text().splitlines():
            m = LINE.match(line)
            if m:
                found[(m.group(1), m.group(2))] = m.group(3)
    return found


def render(metric, lines):
    out = []
    for suffix, (kind, text) in HELP.items():
        name = f"{metric}_{suffix}"
        rows = sorted((labels, v) for (n, labels), v in lines.items() if n == name)
        if not rows:
            continue
        out += [f"# HELP {name} {text}", f"# TYPE {name} {kind}"]
        out += [f"{name}{{{labels}}} {v}" for labels, v in rows]
    return "\n".join(out) + "\n"


def record(argv, now=None, directory=None):
    if len(argv) not in (3, 4):
        raise ValueError("usage: textfile_event.py <metric> <label>=<value> <outcome> [<seconds>]")
    metric, label, outcome = argv[0], argv[1], argv[2]
    key, _, value = label.partition("=")
    if not (NAME.match(metric) and NAME.match(key) and VALUE.match(value) and VALUE.match(outcome)):
        raise ValueError(f"bad metric, label or outcome: {argv}")
    directory = Path(directory or os.environ.get(
        "TEXTFILE_DIR", Path.home() / "ai-env/node-exporter/textfile"))
    if not directory.is_dir():
        return None
    path = directory / f"{metric}-{value}.prom"
    lines = read(path)
    base = f'{key}="{value}"'
    with_outcome = f'{base},outcome="{outcome}"'
    lines[(f"{metric}_last_timestamp_seconds", with_outcome)] = str(int(now or time.time()))
    total = (f"{metric}_total", with_outcome)
    lines[total] = str(int(float(lines.get(total, "0"))) + 1)
    if len(argv) == 4:
        lines[(f"{metric}_duration_seconds", base)] = str(float(argv[3]))
    # Atomic: the collector never reads half a file.
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".prom")
    with os.fdopen(fd, "w") as f:
        f.write(render(metric, lines))
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)
    return path


def main(argv):
    try:
        record(argv)
    except Exception as e:  # noqa: BLE001 - never fail a CI check or a deploy over a metric
        print(f"textfile_event.py: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
