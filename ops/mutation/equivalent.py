# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""The ledger of surviving mutants accepted as equivalent (cluster-build#29).

An equivalent mutant changes the code without changing what it does (a float boundary nobody can
observe, a guard on an empty list), so no test can kill it. Left alone it comes up in every weekly
report and holds a score down. A repo's ledger, `equivalent/<repo>.tsv`, says which ones are
accepted and why; PIT's own exclusions would hide a whole method, which could hide a real survivor.

One tab-separated row per kind of survivor, '#' lines and blank lines ignored:

    Class.method <TAB> PIT's description of the change <TAB> how many <TAB> why it is equivalent

`Class` is the short class name as the reports print it (a nested class is Outer.Inner). There are
no line numbers, so a row survives edits to the file. `how many` is the number of survivors with
that description in that method that are accepted; a further one shows up as a survivor again. An
accepted survivor is removed from the run altogether, as if PIT had never made it, so the score
counts only mutants a test could have killed. A row that matches fewer survivors than it says is
stale: the report lists it so the ledger doesn't rot.

    equivalent.py <repo> <mutations.xml>     what the ledger matches in a report, and what is stale
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEDGERS = HERE / "equivalent"
FIELDS = 4


def load(repo, directory=None):
    """[(key, description, count, reason)] for a repo's ledger; no file, no rows. A bad row
    raises ValueError naming the line, so a typo can't quietly accept nothing or everything."""
    path = Path(directory or LEDGERS) / f"{repo}.tsv"
    if not path.is_file():
        return []
    rows = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != FIELDS or not all(p.strip() for p in parts):
            raise ValueError(f"{path.name}:{number}: want {FIELDS} tab-separated fields: "
                             "Class.method, description, how many, reason")
        try:
            count = int(parts[2])
        except ValueError:
            raise ValueError(f"{path.name}:{number}: 'how many' is not a number") from None
        if count < 1:
            raise ValueError(f"{path.name}:{number}: 'how many' must be at least 1")
        rows.append((parts[0].strip(), parts[1].strip(), count, parts[3].strip()))
    return rows


def apply(rows, mutants, short):
    """(mutants without the accepted survivors, accepted survivors, stale rows).

    `short` turns a class name into the name the ledger uses. A stale row is
    (key, description, how many it says, how many it matched, reason). The accepted survivors of a
    row are the ones nearest the top of the file, so the choice is the same on every run."""
    survived = {"SURVIVED", "NO_COVERAGE"}
    taken = set()
    accepted, stale = [], []
    for key, description, count, reason in rows:
        match = sorted(
            (i for i, m in enumerate(mutants)
             if i not in taken and m["status"] in survived and m["description"] == description
             and f"{short(m['class'])}.{m['method']}" == key),
            key=lambda i: (mutants[i]["line"], i))[:count]
        taken.update(match)
        accepted += [dict(mutants[i], reason=reason) for i in match]
        if len(match) < count:
            stale.append((key, description, count, len(match), reason))
    return [m for i, m in enumerate(mutants) if i not in taken], accepted, stale


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    sys.path.insert(0, str(HERE))
    import report
    mutants, survivors, accepted, stale = report.read_ledger(argv[2], argv[1])
    print(f"{argv[1]}: {len(accepted)} accepted as equivalent, {len(survivors)} survivors left, "
          f"{len(mutants)} mutants counted")
    for s in accepted:
        print(f"  accepted {report.short(s['class'])}.{s['method']} L{s['line']}: "
              f"{s['description']} ({s['reason']})")
    for key, description, count, got, _ in stale:
        print(f"  stale    {key}: {description} (says {count}, matched {got})")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
