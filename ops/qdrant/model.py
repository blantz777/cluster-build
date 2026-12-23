#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""The embedding model's name on every point (rag-common#3, payload key "embedding_model").

A vector does not say which model made it. ingest-watcher writes the name with every chunk since
2026-12-23 (rag-common RagContract.MODEL); the points written before then get it here, without
re-embedding: one pass over the collection, a page at a time, setting the key on the points that
lack it. Stopped and started again, it only does what is left.

    ops/qdrant/model.py status documents_v4                        # how many points name which model
    ops/qdrant/model.py backfill documents_v4 all-MiniLM-L6-v2      # name it on the points that don't

Name the collection itself, not the alias: the model belongs to a collection. Reads
cluster.qdrant.host from ~/ai-env/cluster/cluster.properties, the REST port 6333 and the API key
from ~/.config/qdrant/api-key (never printed).
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter

import alias

KEY = "embedding_model"
PAGE = 5000


def pages(collection: str):
    """Every point's id and model name, a page at a time."""
    offset = None
    while True:
        body = {"limit": PAGE, "with_payload": [KEY], "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        page = alias.call("POST", f"/collections/{collection}/points/scroll", body)
        yield [(p["id"], (p.get("payload") or {}).get(KEY) or "") for p in page["points"]]
        offset = page.get("next_page_offset")
        if offset is None:
            return


def status(collection: str) -> int:
    counts: Counter[str] = Counter()
    for page in pages(collection):
        counts.update(model for _id, model in page)
    total = sum(counts.values())
    print(f"{collection}: {total} points")
    for model, n in counts.most_common():
        print(f"  {model or '(no model named)'}: {n}")
    named = [m for m in counts if m]
    if len(named) > 1:
        print("  MORE THAN ONE MODEL in one collection: its searches compare unlike vectors")
        return 1
    return 0


def backfill(collection: str, model: str, pause: float, sleep=time.sleep) -> int:
    if collection in alias.aliases():
        print(f"{collection} is an alias; name the collection it points at", file=sys.stderr)
        return 1
    done = other = 0
    for page in pages(collection):
        other += sum(1 for _id, named in page if named and named != model)
        missing = [point for point, named in page if not named]
        if missing:
            alias.call("POST", f"/collections/{collection}/points/payload?wait=true",
                       {"payload": {KEY: model}, "points": missing})
            done += len(missing)
            print(f"  {done} named", flush=True)
            sleep(pause)  # leave the NAS room for its real work
    print(f"{collection}: named {model} on {done} points")
    if other:
        print(f"  {other} points already name ANOTHER model; they were left as they are")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("status").add_argument("collection")
    fill = sub.add_parser("backfill")
    fill.add_argument("collection")
    fill.add_argument("model")
    fill.add_argument("--pause", type=float, default=0.5, help="seconds between pages that changed")
    args = ap.parse_args(argv)
    if args.command == "status":
        return status(args.collection)
    return backfill(args.collection, args.model, args.pause)


if __name__ == "__main__":
    sys.exit(main())
