#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""The declared RAG collections (ingest-watcher#12), read from cluster.properties.

ingest-watcher writes some sources to collections declared in the cluster file
(cluster.rag.collections.<name>.version / .model / .dimension / .distance, and
cluster.rag.sources.<source>=<name>). The real collection is <name>_v<version>; the plain name is
the alias readers use. This module is how the ops scripts learn the same list: the nightly backup
(ops/qdrant-backup/backup.sh) backs up every declared collection, and alias.py knows each one's
alias and vector settings.

    ops/qdrant/declared.py collections   # real collection names, one per line (for backup.sh)
    ops/qdrant/declared.py list          # name, collection, model, dimension, distance, sources

Reads ~/ai-env/cluster/cluster.properties (the installed copy), or the file named by
CLUSTER_PROPERTIES. The default collection (documents, rag-common's RagContract) is not declared
there and is not listed here.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

COLLECTIONS = "cluster.rag.collections."
SOURCES = "cluster.rag.sources."
NAME = re.compile(r"[a-z][a-z0-9_]*")


def properties_file() -> Path:
    return Path(
        os.environ.get("CLUSTER_PROPERTIES")
        or Path.home() / "ai-env" / "cluster" / "cluster.properties"
    )


@dataclass
class Declared:
    name: str
    version: int
    model: str
    dimension: int
    distance: str = "Cosine"
    sources: list[str] = field(default_factory=list)

    @property
    def collection(self) -> str:
        return f"{self.name}_v{self.version}"


def parse(text: str) -> dict[str, Declared]:
    """The declarations in a properties text, by name. A declaration without a whole-number
    version and dimension or without a model is an error (SystemExit): the backup must not guess."""
    settings: dict[str, dict[str, str]] = {}
    sources: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#!" or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if key.startswith(COLLECTIONS):
            name, _, setting = key[len(COLLECTIONS):].partition(".")
            settings.setdefault(name, {})[setting] = value
        elif key.startswith(SOURCES):
            sources[key[len(SOURCES):]] = value
    declared: dict[str, Declared] = {}
    for name, s in sorted(settings.items()):
        if not NAME.fullmatch(name):
            raise SystemExit(f"{COLLECTIONS}{name}: not a collection name")
        try:
            one = Declared(name, int(s["version"]), s["model"], int(s["dimension"]))
        except (KeyError, ValueError) as e:
            raise SystemExit(f"{COLLECTIONS}{name}: version, model and dimension are needed ({e})") from None
        one.distance = s.get("distance", "Cosine").strip().capitalize()
        one.sources = sorted(src for src, to in sources.items() if to == name)
        declared[name] = one
    return declared


def load() -> dict[str, Declared]:
    path = properties_file()
    if not path.exists():
        raise SystemExit(f"no {path}")
    return parse(path.read_text())


def of_collection(collection: str, declared: dict[str, Declared]) -> Declared | None:
    """The declaration a real collection name belongs to: reference_v2 is a version of reference,
    whichever version the file declares now."""
    match = re.fullmatch(r"(.+)_v[0-9]+", collection)
    return declared.get(match.group(1)) if match else None


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["collections"]:
        for d in load().values():
            print(d.collection)
        return 0
    if args == ["list"]:
        for d in load().values():
            print(
                f"{d.name}: {d.collection}, {d.model}, {d.dimension} dims, {d.distance};"
                f" sources: {', '.join(d.sources) or '(none)'}"
            )
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
