#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2027 Brian Lantz
"""Draws the banner every repo shows under its README title: docs/banner.svg.

    banner.py list                      the repos that have a spec, and whether their files are there
    banner.py write <repo> [...]        write <workspace>/<repo>/docs/banner.svg (all: --all)
    banner.py readme <repo> [...]       put the image line under the README's first heading, once
    banner.py check                     every spec fits its boxes; every written banner is current

One look for all of them: a dark card, a coloured bar, a small label, the name, two lines that
say what it is, and on the right a figure of one of three kinds (chips, a card of fixed-width
lines, or a flow of boxes). The words come from banners.json beside this file; the colour comes
from the repo's family. A spec marked "by_hand" has a banner drawn by hand in the same look:
it is never overwritten, only checked to exist.

The workspace is the folder that holds the repos (default: two levels above cluster-build's
ops folder, or BANNER_WORKSPACE).
"""

import json
import os
import sys
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
SPECS = HERE / "banners.json"
WORKSPACE = Path(os.environ.get("BANNER_WORKSPACE", HERE.parents[2]))

ACCENTS = {  # one colour per family of repo
    "library": "#a78bfa",
    "cluster": "#38bdf8",
    "mcp": "#2dd4bf",
    "app": "#fb923c",
    "skills": "#f59e0b",
}
LICENCES = {  # the SPDX line of the repo the banner lives in
    "library": "LGPL-3.0-or-later",
    "cluster": "GPL-3.0-or-later",
    "app": "GPL-3.0-or-later",
    "mcp": "Apache-2.0",
    "skills": "Apache-2.0",
}
SANS = "ui-sans-serif, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
LEFT, RIGHT_FROM, RIGHT_TO = 92, 660, 1216  # the text's left edge; the figure's span
TEXT_ROOM = RIGHT_FROM - LEFT - 36  # the widest a line of the left text may be


def width(text, size, mono=False, bold=False):
    """A cautious estimate of a text's width in pixels, for fitting and for the check."""
    per = 0.61 if mono else (0.60 if bold else 0.53)
    return len(text) * size * per


def load():
    return json.loads(SPECS.read_text(encoding="utf-8"))


def problems(repo, spec):
    """What would not fit or is missing in one spec; an empty list when it is sound."""
    out = []
    for key in ("family", "label", "title", "lines", "alt", "figure"):
        if key not in spec:
            out.append(f"{repo}: no '{key}'")
    if out or spec.get("by_hand"):
        return out
    if spec["family"] not in ACCENTS:
        out.append(f"{repo}: unknown family '{spec['family']}'")
    if width(spec["label"].upper(), 18, bold=True) + len(spec["label"]) * 3 > TEXT_ROOM:
        out.append(f"{repo}: the label is too long")
    if len(spec["lines"]) != 2:
        out.append(f"{repo}: two lines of text, not {len(spec['lines'])}")
    for line in spec["lines"]:
        if width(line, 23) > TEXT_ROOM:
            out.append(f"{repo}: too long a line: {line!r}")
    figure = spec["figure"]
    kind = figure.get("kind")
    if kind == "chips":
        if not 2 <= len(figure["chips"]) <= 8:
            out.append(f"{repo}: 2 to 8 chips, not {len(figure['chips'])}")
        out += [f"{repo}: too long a chip: {c!r}" for c in figure["chips"] if width(c, 18, mono=True) > 200]
    elif kind == "card":
        if not 2 <= len(figure["rows"]) <= 6:
            out.append(f"{repo}: 2 to 6 rows on a card, not {len(figure['rows'])}")
        for row in figure["rows"]:
            text = " ".join(part for part in row if part)
            if width(text, 16, mono=True) + 24 > RIGHT_TO - RIGHT_FROM - 48:
                out.append(f"{repo}: too long a row: {text!r}")
    elif kind == "flow":
        steps = figure["steps"]
        if not 3 <= len(steps) <= 4:
            out.append(f"{repo}: 3 or 4 steps in a flow, not {len(steps)}")
        else:
            room = (RIGHT_TO - RIGHT_FROM - (len(steps) - 1) * 34) / len(steps) - 16
            out += [f"{repo}: too long a step: {s!r}" for s in steps if width(s, 17, bold=True) > room]
        if width(figure.get("note", ""), 16) > RIGHT_TO - RIGHT_FROM:
            out.append(f"{repo}: too long a note")
    else:
        out.append(f"{repo}: unknown kind of figure '{kind}'")
    return out


def chips(figure, accent):
    words = figure["chips"]
    rows = (len(words) + 1) // 2
    top = 180 - (rows * 50 + (rows - 1) * 14) / 2
    out = [f'<g font-family="{MONO}" font-size="18" fill="#e2e8f0">']
    for i, word in enumerate(words):
        x = 680 + (i % 2) * 276
        y = top + (i // 2) * 64
        out.append(
            f'<rect x="{x}" y="{y:g}" width="252" height="50" rx="10" fill="#1e293b" stroke="#475569"/>'
            f'<circle cx="{x + 24}" cy="{y + 25:g}" r="5" fill="{accent}"/>'
            f'<text x="{x + 42}" y="{y + 31:g}">{escape(word)}</text>'
        )
    return "\n".join(out + ["</g>"])


def card(figure, accent):
    rows = figure["rows"]
    height = 44 + len(rows) * 30
    top = 180 - height / 2
    out = [
        f'<rect x="{RIGHT_FROM}" y="{top:g}" width="{RIGHT_TO - RIGHT_FROM}" height="{height}" rx="12" '
        'fill="#020617" stroke="#334155"/>',
        f'<g font-family="{MONO}" font-size="16">',
    ]
    lead = max((len(row[0]) for row in rows if len(row) > 1), default=0)
    for i, row in enumerate(rows):
        y = top + 46 + i * 30
        if len(row) == 1:  # a plain line, quieter
            out.append(f'<text x="{RIGHT_FROM + 24}" y="{y:g}" fill="#94a3b8">{escape(row[0])}</text>')
        else:  # a coloured word, then what it stands for
            rest = RIGHT_FROM + 24 + (lead + 2) * 16 * 0.61
            out.append(
                f'<text x="{RIGHT_FROM + 24}" y="{y:g}" fill="{accent}">{escape(row[0])}</text>'
                f'<text x="{rest:g}" y="{y:g}" fill="#e2e8f0">{escape(row[1])}</text>'
            )
    return "\n".join(out + ["</g>"])


def flow(figure, accent):
    steps = figure["steps"]
    gap = 34
    box = (RIGHT_TO - RIGHT_FROM - (len(steps) - 1) * gap) / len(steps)
    note = figure.get("note")
    y = 138 if note else 152
    out = [f'<g font-family="{SANS}" font-size="17" font-weight="600" text-anchor="middle">']
    for i, step in enumerate(steps):
        x = RIGHT_FROM + i * (box + gap)
        last = i == len(steps) - 1
        out.append(
            f'<rect x="{x:g}" y="{y}" width="{box:g}" height="56" rx="10" fill="#1e293b" '
            f'stroke="{accent if last else "#475569"}"/>'
            f'<text x="{x + box / 2:g}" y="{y + 34}" fill="{"#f8fafc" if last else "#e2e8f0"}">{escape(step)}</text>'
        )
        if not last:
            ax = x + box + 6
            out.append(
                f'<path d="M{ax:g} {y + 28}h{gap - 14}m-7 -6l7 6l-7 6" fill="none" stroke="{accent}" '
                'stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>'
            )
    out.append("</g>")
    if note:
        out.append(
            f'<text x="{(RIGHT_FROM + RIGHT_TO) / 2:g}" y="{y + 100}" font-family="{SANS}" font-size="16" '
            f'text-anchor="middle" fill="#94a3b8">{escape(note)}</text>'
        )
    return "\n".join(out)


FIGURES = {"chips": chips, "card": card, "flow": flow}


def draw(repo, spec):
    """The banner of one repo, as SVG text."""
    accent = ACCENTS[spec["family"]]
    title = spec["title"]
    size = 58
    while width(title, size, bold=True) > TEXT_ROOM and size > 34:
        size -= 2
    label = spec["label"].upper()
    owner = "Brian A Lantz" if spec["family"] == "skills" else "Brian Lantz"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- SPDX-License-Identifier: {LICENCES[spec["family"]]} -->
<!-- Copyright (C) 2027 {owner} -->
<!-- Drawn by cluster-build/ops/banner/banner.py from banners.json ({repo}): change it there. -->
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 360" width="1280" height="360" role="img" aria-labelledby="t d">
<title id="t">{escape(title)}</title>
<desc id="d">{escape(spec["alt"])}</desc>
<defs>
<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0f172a"/><stop offset="1" stop-color="#1e293b"/></linearGradient>
<pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" fill="none" stroke="#ffffff" stroke-opacity="0.04" stroke-width="1"/></pattern>
</defs>
<rect width="1280" height="360" rx="20" fill="url(#bg)"/>
<rect width="1280" height="360" rx="20" fill="url(#grid)"/>
<rect x="64" y="70" width="6" height="150" rx="3" fill="{accent}"/>
<g font-family="{SANS}">
<text x="{LEFT}" y="96" font-size="18" font-weight="600" letter-spacing="3" fill="{accent}">{escape(label)}</text>
<text x="{LEFT}" y="160" font-size="{size}" font-weight="700" fill="#f8fafc">{escape(title)}</text>
<text x="{LEFT}" y="204" font-size="23" fill="#cbd5e1">{escape(spec["lines"][0])}</text>
<text x="{LEFT}" y="236" font-size="23" fill="#cbd5e1">{escape(spec["lines"][1])}</text>
</g>
{FIGURES[spec["figure"]["kind"]](spec["figure"], accent)}
</svg>
"""


def target(repo):
    return WORKSPACE / repo / "docs" / "banner.svg"


def image_line(spec):
    return f"![{spec['alt']}](docs/banner.svg)"


def add_to_readme(repo, spec):
    """Puts the image line under the README's first heading. Returns what it did."""
    readme = WORKSPACE / repo / "README.md"
    if not readme.is_file():
        return "no README.md"
    text = readme.read_text(encoding="utf-8")
    if "docs/banner.svg" in text:
        return "already there"
    lines = text.split("\n")
    at = next((i for i, line in enumerate(lines) if line.startswith("# ")), None)
    if at is None:
        return "no heading to put it under"
    lines[at + 1 : at + 1] = ["", image_line(spec)]
    if lines[at + 3 : at + 4] != [""]:
        lines.insert(at + 3, "")
    readme.write_text("\n".join(lines), encoding="utf-8")
    return "added"


def check(specs):
    """Every spec is sound, and every banner on disk is the one its spec draws."""
    found = []
    for repo, spec in specs.items():
        found += problems(repo, spec)
        if found and found[-1].startswith(repo + ":"):
            continue
        file = target(repo)
        if not (WORKSPACE / repo).is_dir():
            continue  # a repo that is not checked out here
        if not file.is_file():
            found.append(f"{repo}: no docs/banner.svg")
        elif not spec.get("by_hand") and file.read_text(encoding="utf-8") != draw(repo, spec):
            found.append(f"{repo}: docs/banner.svg is not what banners.json draws (banner.py write {repo})")
    return found


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    specs = load()
    command, names = argv[0], argv[1:]
    if names == ["--all"]:
        names = [repo for repo in specs if (WORKSPACE / repo).is_dir()]
    unknown = [name for name in names if name not in specs]
    if unknown:
        print("no spec in banners.json for: " + ", ".join(unknown), file=sys.stderr)
        return 2
    if command == "list":
        for repo, spec in specs.items():
            state = "by hand" if spec.get("by_hand") else spec["figure"]["kind"]
            there = "written" if target(repo).is_file() else "not written"
            print(f"{repo}\t{spec['family']}\t{state}\t{there}")
        return 0
    if command == "check":
        found = check(specs)
        print("\n".join(found) if found else f"banners: {len(specs)} specs, all sound and current")
        return 1 if found else 0
    if command == "write":
        for repo in names:
            spec = specs[repo]
            found = problems(repo, spec)
            if found:
                print("\n".join(found), file=sys.stderr)
                return 1
            if spec.get("by_hand"):
                print(f"{repo}: drawn by hand, left alone")
                continue
            target(repo).parent.mkdir(parents=True, exist_ok=True)
            target(repo).write_text(draw(repo, spec), encoding="utf-8")
            print(f"{repo}: written")
        return 0
    if command == "readme":
        for repo in names:
            print(f"{repo}: {add_to_readme(repo, specs[repo])}")
        return 0
    print(f"unknown command '{command}'", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
