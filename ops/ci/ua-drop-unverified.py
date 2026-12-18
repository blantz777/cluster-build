#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Drops the symbols an incremental .ua update couldn't verify from the published graph, so the
next attempt re-analyses them as new instead of blocking on them (Ai-router#30).

The plugin's symbol-loss gate (understand-anything 2.9.8) keys a symbol by (file, kind, owner,
name) and has no declaration-coverage adapter for Java, so a Java method that gains an overload or
is removed comes back "unknown" and blocks publication, however often it is retried. Removing
exactly those old nodes (and the edges touching them) from the baseline leaves nothing to
preserve; their files' fingerprints are still stale, so the retry analyses them again and adds the
current symbols. Only incoming edges from files the retry doesn't touch are lost.

  ua-drop-unverified.py <repo>/.ua <head commit>
The report must be this update's (its headCommit). Prints the number of nodes dropped; exit 1 when the report has nothing to drop.
"""
import json
import os
import sys

ua = sys.argv[1]
report_path = os.path.join(ua, "intermediate", "incremental-symbol-report.json")
graph_path = os.path.join(ua, "knowledge-graph.json")
try:
    report = json.load(open(report_path))
except (OSError, ValueError):
    sys.exit(1)
if report.get("ok") or report.get("errors") or report.get("headCommit") != sys.argv[2]:
    sys.exit(1)
drop = {
    m["id"]
    for f in report.get("files", [])
    for m in f.get("missing", [])
    if m.get("status") == "unknown" and m.get("id")
}
if not drop:
    sys.exit(1)

graph = json.load(open(graph_path))
before = len(graph.get("nodes", []))
graph["nodes"] = [n for n in graph.get("nodes", []) if n.get("id") not in drop]
graph["edges"] = [
    e for e in graph.get("edges", []) if e.get("source") not in drop and e.get("target") not in drop
]
for group in graph.get("layers", []) + graph.get("tour", []):
    if isinstance(group.get("nodeIds"), list):
        group["nodeIds"] = [i for i in group["nodeIds"] if i not in drop]
dropped = before - len(graph["nodes"])
if dropped == 0:
    sys.exit(1)
tmp = graph_path + ".tmp"
with open(tmp, "w") as out:
    json.dump(graph, out, indent=2)
os.replace(tmp, graph_path)
print(dropped)
