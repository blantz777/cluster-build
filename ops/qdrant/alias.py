#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""The collection aliases (rag-common#1, ingest-watcher#12): which collection readers search under
each plain name, and moving one.

The router searches the alias "documents" (qdrant.collection); ingest-watcher writes the collection
it names (documents_v4). To change the embedding model: fill a new collection with it beside the
live one (documents_<model>_v<n>, rag-common CollectionAlias.collectionName), compare the two with
the retrieval golden set (evals/retrieval.py, against a router pointed at the new collection), and
when the new one wins, move the alias. Moving is one atomic change in Qdrant: no reader restarts,
and no moment without a collection. The router must then embed queries with the new model too.

    ops/qdrant/alias.py status                       # aliases, collections, sizes, vector settings
    ops/qdrant/alias.py point documents_<model>_v1   # move "documents" (checks the vectors first)
    ops/qdrant/alias.py point documents_v2 --dim 384 # back to the chunks-only vectors
    ops/qdrant/alias.py point reference_v2           # move "reference" to its next version

Declared collections (cluster.rag.collections.<name>.* in cluster.properties, declared.py): the
real collection is <name>_v<n> and its alias is <name>; ingest-watcher creates both, and never
moves an alias. "point reference_v2" moves the alias "reference", because reference_v2 is a version
of a declared collection, after checking the vectors against the declaration (its dimension and
distance). Any other collection moves "documents", as before; --alias names another alias outright.
status marks each alias's collection and says what is declared but missing.

Reads cluster.qdrant.host and the declarations from ~/ai-env/cluster/cluster.properties, the REST
port 6333 and the API key from ~/.config/qdrant/api-key (never printed).
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import declared

ALIAS = "documents"
KEY_FILE = Path.home() / ".config" / "qdrant" / "api-key"


def host() -> str:
    properties = declared.properties_file()
    for line in properties.read_text().splitlines():
        if line.startswith("cluster.qdrant.host="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"no cluster.qdrant.host in {properties}")


def call(method: str, path: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(
        f"http://{host()}:6333{path}",
        json.dumps(body).encode() if body is not None else None,
        {"api-key": KEY_FILE.read_text().strip(), "Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())["result"]


def aliases() -> dict[str, str]:
    return {a["alias_name"]: a["collection_name"] for a in call("GET", "/aliases")["aliases"]}


def vectors(collection: str) -> tuple[dict, int]:
    info = call("GET", f"/collections/{collection}")
    return info["config"]["params"]["vectors"], info.get("points_count", 0)


def status() -> int:
    named = aliases()
    live = {collection: alias for alias, collection in named.items()}
    for alias, collection in sorted(named.items()):
        print(f"alias {alias} -> {collection}")
    existing = sorted(x["name"] for x in call("GET", "/collections")["collections"])
    for c in existing:
        v, points = vectors(c)
        mark = " (live)" if c in live else ""
        print(f"{c}{mark}: {points} points, {v.get('size')} dims, {v.get('distance')}")
    rc = 0
    for d in declared.load().values():
        target = named.get(d.name)
        if d.collection not in existing:
            print(f"declared {d.name}: {d.collection} does NOT EXIST (ingest-watcher creates it at its next start)")
            rc = 1
            continue
        v, _ = vectors(d.collection)
        problem = mismatch(v, d.dimension, d.distance)
        if problem:
            print(f"declared {d.name}: {d.collection} DOES NOT MATCH its declaration ({problem})")
            rc = 1
        elif target is None:
            print(f"declared {d.name}: {d.collection} has NO ALIAS; readers cannot find it by name")
            rc = 1
        elif target != d.collection:
            print(f"declared {d.name}: the writer fills {d.collection}, readers still see {target}")
        else:
            print(f"declared {d.name}: {d.collection}, {d.model}, as declared")
    return rc


def mismatch(v: dict, dim: int | None, distance: str) -> str | None:
    """How a collection's vectors differ from what is wanted, or None."""
    if "size" not in v:
        return f"not one unnamed vector ({v})"
    if v.get("distance") != distance:
        return f"distance {v.get('distance')}, expected {distance}"
    if dim is not None and v["size"] != dim:
        return f"{v['size']} dims, expected {dim}"
    return None


def point(collection: str, dim: int | None, alias: str | None = None) -> int:
    d = declared.of_collection(collection, declared.load()) if alias is None else None
    if d is not None:
        # A version of a declared collection: its own alias, checked against its declaration.
        alias, distance = d.name, d.distance
        dim = d.dimension if dim is None else dim
    else:
        alias, distance = alias or ALIAS, "Cosine"
    v, points = vectors(collection)
    problem = mismatch(v, dim, distance)
    if problem:
        print(f"{collection}: {problem}; not moving {alias}", file=sys.stderr)
        return 1
    if points == 0:
        print(f"{collection} is empty; not moving {alias}", file=sys.stderr)
        return 1
    before = aliases().get(alias)
    actions = ([{"delete_alias": {"alias_name": alias}}] if before else []) + [
        {"create_alias": {"collection_name": collection, "alias_name": alias}}
    ]
    call("POST", "/collections/aliases", {"actions": actions})
    print(f"alias {alias}: {before or '(none)'} -> {collection} ({points} points, {v['size']} dims)")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    move = sub.add_parser("point")
    move.add_argument("collection")
    move.add_argument("--dim", type=int, help="the vector size the collection must have")
    move.add_argument("--alias", help="the alias to move (default: the declared collection's own, else documents)")
    args = p.parse_args(argv)
    return status() if args.command == "status" else point(args.collection, args.dim, args.alias)


if __name__ == "__main__":
    sys.exit(main())
