#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""The documents alias (rag-common#1): which collection readers search, and moving it.

The router searches the alias "documents" (qdrant.collection); ingest-watcher writes the collection
it names (documents_v4). To change the embedding model: fill a new collection with it beside the
live one (documents_<model>_v<n>, rag-common CollectionAlias.collectionName), compare the two with
the retrieval golden set (evals/retrieval.py, against a router pointed at the new collection), and
when the new one wins, move the alias. Moving is one atomic change in Qdrant: no reader restarts,
and no moment without a collection. The router must then embed queries with the new model too.

    ops/qdrant/alias.py status                       # aliases, collections, sizes, vector settings
    ops/qdrant/alias.py point documents_<model>_v1   # move "documents" (checks the vectors first)
    ops/qdrant/alias.py point documents_v2 --dim 384 # back to the chunks-only vectors

Reads cluster.qdrant.host from ~/ai-env/cluster/cluster.properties, the REST port 6333 and the API
key from ~/.config/qdrant/api-key (never printed).
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ALIAS = "documents"
KEY_FILE = Path.home() / ".config" / "qdrant" / "api-key"
PROPERTIES = Path.home() / "ai-env" / "cluster" / "cluster.properties"


def host() -> str:
    for line in PROPERTIES.read_text().splitlines():
        if line.startswith("cluster.qdrant.host="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"no cluster.qdrant.host in {PROPERTIES}")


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
    for alias, collection in sorted(named.items()):
        print(f"alias {alias} -> {collection}")
    for c in sorted(x["name"] for x in call("GET", "/collections")["collections"]):
        v, points = vectors(c)
        live = " (live)" if named.get(ALIAS) == c else ""
        print(f"{c}{live}: {points} points, {v.get('size')} dims, {v.get('distance')}")
    return 0


def point(collection: str, dim: int | None) -> int:
    v, points = vectors(collection)
    if "size" not in v or v.get("distance") != "Cosine":
        print(f"{collection}: not one unnamed Cosine vector ({v}); not moving", file=sys.stderr)
        return 1
    if dim is not None and v["size"] != dim:
        print(f"{collection}: {v['size']} dims, expected {dim}; not moving", file=sys.stderr)
        return 1
    if points == 0:
        print(f"{collection} is empty; not moving", file=sys.stderr)
        return 1
    before = aliases().get(ALIAS)
    actions = ([{"delete_alias": {"alias_name": ALIAS}}] if before else []) + [
        {"create_alias": {"collection_name": collection, "alias_name": ALIAS}}
    ]
    call("POST", "/collections/aliases", {"actions": actions})
    print(f"alias {ALIAS}: {before or '(none)'} -> {collection} ({points} points, {v['size']} dims)")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    move = sub.add_parser("point")
    move.add_argument("collection")
    move.add_argument("--dim", type=int, help="the vector size the collection must have")
    args = p.parse_args(argv)
    return status() if args.command == "status" else point(args.collection, args.dim)


if __name__ == "__main__":
    sys.exit(main())
