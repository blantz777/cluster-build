#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Reads PIT's mutations.xml and lists the surviving mutants, ready to work through.

    survivors.py <mutations.xml> [--src <dir with the sources>] [--ledger <file.tsv>] [--check]

A survivor is a mutant no test detected: SURVIVED (tests ran the line and passed anyway) or
NO_COVERAGE (no test ran it). They are printed by class and line, with the source line (--src,
e.g. <repo>/src/main/java), what PIT changed, and the name of the rule in SKILL.md that says how
to kill it. A count per rule comes first.

--ledger keeps the explanations of the survivors left on purpose: one line per survivor,
"<key><TAB><reason>". The file is rewritten with today's survivors, keeping each reason already
given, so a killed mutant drops out and a new one appears with an empty reason. --check then exits
1 while any reason is empty: every remaining survivor has to be explained.
"""

import argparse
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

SURVIVED = {"SURVIVED", "NO_COVERAGE"}

# PIT mutator class name (without its package and any _SUFFIX) → the rule in SKILL.md.
RULES = {
    "ConditionalsBoundaryMutator": "boundary",
    "NegateConditionalsMutator": "condition",
    "RemoveConditionalMutator": "condition",
    "VoidMethodCallMutator": "void-call",
    "NonVoidMethodCallMutator": "void-call",
    "ConstructorCallMutator": "void-call",
    "MathMutator": "math",
    "IncrementsMutator": "math",
    "InvertNegsMutator": "math",
    "InlineConstantMutator": "math",
    "PrimitiveReturnsMutator": "return",
    "EmptyObjectReturnValsMutator": "return",
    "NullReturnValsMutator": "return",
    "BooleanTrueReturnValsMutator": "return",
    "BooleanFalseReturnValsMutator": "return",
    "ReturnValsMutator": "return",
    "RemoveSwitchMutator": "switch",
    "SwitchMutator": "switch",
}


def mutator_name(full):
    """…mutators.RemoveConditionalMutator_EQUAL_IF → RemoveConditionalMutator."""
    return full.rsplit(".", 1)[-1].split("_", 1)[0]


def rule_of(full):
    return RULES.get(mutator_name(full), "other")


def read(xml_path):
    """Every mutant in the report, as dicts."""
    out = []
    for m in ET.parse(xml_path).getroot().iter("mutation"):
        out.append({
            "status": m.get("status"),
            "class": m.findtext("mutatedClass", ""),
            "file": m.findtext("sourceFile", ""),
            "method": m.findtext("mutatedMethod", ""),
            "line": int(m.findtext("lineNumber", "0") or 0),
            "mutator": m.findtext("mutator", ""),
            "description": m.findtext("description", ""),
        })
    return out


def survivors_of(mutants):
    rows = [m for m in mutants if m["status"] in SURVIVED]
    return sorted(rows, key=lambda m: (m["class"], m["line"], m["mutator"], m["description"]))


def short(cls):
    return cls.rsplit(".", 1)[-1].replace("$", ".")


def keys(survivors):
    """A stable name per survivor: 'Class.method L<line> <Mutator>', numbered when several match."""
    seen = Counter()
    out = []
    for s in survivors:
        base = f"{short(s['class'])}.{s['method']} L{s['line']} {s['mutator'].rsplit('.', 1)[-1]}"
        seen[base] += 1
        out.append(base if seen[base] == 1 else f"{base} #{seen[base]}")
    return out


def source_line(src, survivor, cache):
    """The text of the mutated line, or '' when the source can't be found."""
    if not src:
        return ""
    package = survivor["class"].rsplit(".", 1)[0].replace(".", "/")
    path = Path(src) / package / survivor["file"]
    if path not in cache:
        cache[path] = path.read_text(errors="replace").splitlines() if path.is_file() else []
    lines = cache[path]
    n = survivor["line"]
    return lines[n - 1].strip() if 0 < n <= len(lines) else ""


def summary(mutants, survivors):
    total = len(mutants)
    score = (total - len(survivors)) / total if total else 1.0
    none = sum(s["status"] == "NO_COVERAGE" for s in survivors)
    return (f"score {score * 100:.1f}%: {total} mutants, {len(survivors)} survive "
            f"({len(survivors) - none} with tests running the line, {none} with none)")


def listing(mutants, src=None):
    """The lines to print: summary, counts per rule, then survivors by class and line."""
    survivors = survivors_of(mutants)
    lines = [summary(mutants, survivors)]
    if not survivors:
        return lines
    per_rule = Counter(rule_of(s["mutator"]) for s in survivors)
    lines.append("by rule: " + ", ".join(f"{r} {n}" for r, n in per_rule.most_common()))
    by_class = defaultdict(lambda: defaultdict(list))
    for s, key in zip(survivors, keys(survivors)):
        by_class[s["class"]][s["line"]].append((s, key))
    cache = {}
    for cls in sorted(by_class):
        lines += ["", f"{cls} ({sum(len(v) for v in by_class[cls].values())})"]
        for line in sorted(by_class[cls]):
            group = by_class[cls][line]
            text = source_line(src, group[0][0], cache)
            lines.append(f"  L{line} {group[0][0]['method']}()" + (f":  {text}" if text else ""))
            for s, key in group:
                note = "  [no test runs this line]" if s["status"] == "NO_COVERAGE" else ""
                lines.append(f"    [{rule_of(s['mutator'])}] {s['description']}{note}")
                lines.append(f"        key: {key}")
    return lines


def read_ledger(path):
    """{key: reason} from a ledger file; a missing file is empty."""
    reasons = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                key, _, reason = line.partition("\t")
                reasons[key.strip()] = reason.strip()
    return reasons


def update_ledger(path, survivors):
    """Rewrites the ledger for today's survivors, keeping reasons; returns the unexplained keys."""
    old = read_ledger(path)
    now = keys(survivors)
    text = ["# survivor<TAB>why it is left (equivalent: no test can tell; or the reason it stays)"]
    text += [f"{key}\t{old.get(key, '')}" for key in now]
    Path(path).write_text("\n".join(text) + "\n")
    return [key for key in now if not old.get(key)]


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("xml")
    parser.add_argument("--src")
    parser.add_argument("--ledger")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    mutants = read(args.xml)
    print("\n".join(listing(mutants, args.src)))
    if args.ledger:
        missing = update_ledger(args.ledger, survivors_of(mutants))
        print(f"\nledger {args.ledger}: {len(missing)} survivor(s) without a reason")
        for key in missing:
            print(f"  {key}")
        if args.check and missing:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
