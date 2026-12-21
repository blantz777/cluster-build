#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Writes dashboards 2-6 of the observability plan (Ai-router#1 phase F) as <uid>-dashboard.json.

    ops/monitoring/grafana/gen-dashboards.py [--check]

Chat, Nodes, RAG, git-agent, and CI / deploys / cloud. The panels are listed below; edit them
here and rerun, then `install.sh` uploads every *-dashboard.json (cluster-dashboard.json, the
first, is kept by hand). --check fails when a written file differs from what this would write.
Metric names: Ai-router's documentation/reference/observability.md ("Metrics"), git-agent's
documentation/reference/runs-and-alerts.md, ops/monitoring/README.md.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DS = {"type": "prometheus", "uid": "${DS_PROMETHEUS}"}
WIDTH = 24


def target(expr, legend="", ref="A", instant=False):
    t = {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": ref}
    if instant:
        t.update({"instant": True, "format": "table"})
    return t


def series(title, exprs, unit=None, w=12, h=8, stack=False, desc=None, minimum=None):
    """A time series panel; exprs is [(expr, legend), ...]."""
    defaults = {}
    if unit:
        defaults["unit"] = unit
    if minimum is not None:
        defaults["min"] = minimum
    if stack:
        defaults["custom"] = {"stacking": {"mode": "normal"}, "fillOpacity": 30}
    p = {
        "type": "timeseries",
        "title": title,
        "targets": [target(e, l, chr(65 + i)) for i, (e, l) in enumerate(exprs)],
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "_size": (w, h),
    }
    if desc:
        p["description"] = desc
    return p


def bars(title, expr, legend, unit=None, w=12, h=8, desc=None):
    """A horizontal bar gauge of instant values (totals over a range)."""
    p = {
        "type": "bargauge",
        "title": title,
        "targets": [dict(target(expr, legend), instant=True)],
        "options": {"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True},
        "fieldConfig": {"defaults": {"unit": unit or "short", "min": 0}, "overrides": []},
        "_size": (w, h),
    }
    if desc:
        p["description"] = desc
    return p


def stat(title, exprs, unit=None, w=6, h=4, mappings=None, thresholds=None, desc=None):
    defaults = {"unit": unit or "short"}
    if mappings:
        defaults["mappings"] = mappings
    if thresholds:
        defaults["thresholds"] = {"mode": "absolute", "steps": thresholds}
        defaults["color"] = {"mode": "thresholds"}
    p = {
        "type": "stat",
        "title": title,
        "targets": [dict(target(e, l, chr(65 + i)), instant=True) for i, (e, l) in enumerate(exprs)],
        "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "background"},
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "_size": (w, h),
    }
    if desc:
        p["description"] = desc
    return p


def table(title, expr, columns, w=24, h=8, time_columns=(), desc=None):
    """An instant table; columns is {label: header} in order, Value renamed to columns['Value']."""
    order = {k: i for i, k in enumerate(columns)}
    overrides = [
        {
            "matcher": {"id": "byName", "options": columns[c]},
            "properties": [{"id": "unit", "value": "dateTimeFromNow"}],
        }
        for c in time_columns
    ]
    p = {
        "type": "table",
        "title": title,
        "targets": [target(expr, ref="A", instant=True)],
        "transformations": [
            {
                "id": "organize",
                "options": {
                    "excludeByName": {"Time": True, "__name__": True, "job": True,
                                      "instance": True, "application": True},
                    "indexByName": order,
                    "renameByName": columns,
                },
            },
            {"id": "filterFieldsByName", "options": {"include": {"names": list(columns.values())}}},
        ],
        "fieldConfig": {"defaults": {}, "overrides": overrides},
        "options": {"showHeader": True},
        "_size": (w, h),
    }
    if desc:
        p["description"] = desc
    return p


def row(title):
    return {"type": "row", "title": title, "collapsed": False, "panels": [], "_size": (WIDTH, 1)}


def rate(metric, by, window="5m", per="1m"):
    scale = {"1m": "* 60", "1h": "* 3600", "1s": ""}[per]
    return f"sum by ({by}) (rate({metric}[{window}])) {scale}".strip()


def avg(metric, by, window="15m"):
    return (f"sum by ({by}) (rate({metric}_sum[{window}])) / "
            f"sum by ({by}) (rate({metric}_count[{window}]))")


def quantile(q, metric, by, window="5m"):
    return f"histogram_quantile({q}, sum by (le, {by}) (rate({metric}_bucket[{window}])))"


def lay_out(panels):
    """Gives each panel an id and a gridPos, filling rows left to right."""
    x = y = row_h = 0
    out = []
    for i, p in enumerate(panels, start=1):
        w, h = p.pop("_size")
        if x + w > WIDTH:
            x, y, row_h = 0, y + row_h, 0
        p["id"] = i
        if p["type"] != "row":
            p["datasource"] = DS
        p["gridPos"] = {"h": h, "w": w, "x": x, "y": y}
        x += w
        row_h = max(row_h, h)
        if p["type"] == "row":
            x, y, row_h = 0, y + h, 0
        out.append(p)
    return out


def dashboard(uid, title, description, panels, time="now-24h"):
    return {
        "uid": uid,
        "title": title,
        "tags": ["private-ai"],
        "timezone": "browser",
        "refresh": "1m",
        "time": {"from": time, "to": "now"},
        "schemaVersion": 39,
        "version": 1,
        "description": description + " Generated by ops/monitoring/grafana/gen-dashboards.py.",
        "templating": {"list": []},
        "panels": lay_out(panels),
    }


UP_DOWN = [{"type": "value", "options": {"0": {"text": "down", "color": "red"},
                                          "1": {"text": "up", "color": "green"}}}]


def chat():
    r = "router_chat_requests_total"
    return dashboard("chat", "Chat", "Plan group 2: how is chat? Router (Ai-router#1 phase D).", [
        row("Requests"),
        series("Requests per minute, by route", [(rate(r, "route"), "{{route}}")], "short",
               stack=True, minimum=0),
        series("Not ok, per minute, by outcome", [(rate(r + '{outcome!="ok"}', "outcome"),
                                                   "{{outcome}}")], "short", minimum=0,
               desc="error, cancelled (the client left), refused (the cloud gate)."),
        bars("Requests by client (24 h)", f"sum by (client) (increase({r}[24h]))", "{{client}}",
             w=8),
        bars("Requests by protocol (24 h)", f"sum by (protocol) (increase({r}[24h]))",
             "{{protocol}}", w=8),
        bars("Requests by model (24 h)", f"sum by (model) (increase({r}[24h]))", "{{model}}", w=8),
        row("Speed"),
        series("Answer time p50 / p95, by route",
               [(quantile(0.5, "router_chat_duration_seconds", "route"), "p50 {{route}}"),
                (quantile(0.95, "router_chat_duration_seconds", "route"), "p95 {{route}}")], "s"),
        series("Time to first token p95, by model",
               [(quantile(0.95, "router_chat_ttft_seconds", "model"), "{{model}}")], "s"),
        series("Tokens per second, by model", [(avg("router_chat_tokens_per_second", "model"),
                                                "{{model}}")], "short", minimum=0),
        series("Tokens per minute, by model",
               [(rate("router_chat_tokens_in_total", "model"), "in {{model}}"),
                (rate("router_chat_tokens_out_total", "model"), "out {{model}}")], "short",
               minimum=0),
        row("Load and tools"),
        series("In flight and waiting, by node",
               [("router_chat_in_flight", "in flight {{node}}"),
                ("sum by (node) (router_gate_waiting)", "waiting {{node}}")], "short", minimum=0),
        series("Longest wait in a gate, by node",
               [("max by (node) (router_gate_oldest_wait_seconds)", "{{node}}")], "s", minimum=0),
        bars("Tool calls (24 h), by tool and outcome",
             "sum by (tool, outcome) (increase(router_tool_calls_total[24h]))",
             "{{tool}} {{outcome}}"),
        bars("Skills put into prompts (24 h)",
             "sum by (skill) (increase(router_skills_injected_total[24h]))", "{{skill}}"),
    ])


def nodes():
    return dashboard("nodes", "Nodes", "Plan group 3: are the model nodes healthy?", [
        row("Ollama"),
        stat("Ollama up", [("ollama_up", "{{node}}")], w=12, mappings=UP_DOWN),
        stat("fm serve up", [("fm_serve_up", "{{host}}")], w=12, mappings=UP_DOWN),
        table("Loaded models", "ollama_model_loaded_bytes",
              {"node": "Node", "model": "Model", "num_ctx": "num_ctx", "Value": "In memory"},
              w=14, h=8),
        series("Model loads and reloads per hour",
               [("sum by (node, model) (increase(ollama_model_loads_total[1h]))",
                 "{{node}} {{model}}")], "short", w=10, minimum=0,
               desc="A model appearing, or its num_ctx changing (two clients asking for different "
                    "context sizes make Ollama reload)."),
        row("Hosts"),
        series("Memory pressure (1 normal, 2 warning, 4 critical)",
               [("macos_memory_pressure_level", "{{host}}")], w=8, minimum=0),
        series("Memory free", [("macos_memory_free_percent", "{{host}}")], "percent", w=8,
               minimum=0),
        series("Swap used", [("node_memory_swap_used_bytes", "{{host}}")], "bytes", w=8,
               minimum=0),
        series("CPU busy",
               [('1 - avg by (host) (rate(node_cpu_seconds_total{mode="idle"}[5m]))',
                 "{{host}}")], "percentunit", minimum=0),
        series("Paged in per second",
               [("rate(node_memory_swapped_in_bytes_total[5m])", "{{host}}")], "Bps", minimum=0,
               desc="Every page read back into memory, files as well as swap (on macOS the "
                    "metric counts both), so a model loading shows here too."),
    ])


def rag():
    return dashboard("rag", "RAG", "Plan group 4: retrieval, reranking, code search, ingest.", [
        row("Retrieval"),
        series("Retrieval time p50 / p95",
               [(quantile(0.5, "router_rag_retrieval_duration_seconds", "collection"),
                 "p50 {{collection}}"),
                (quantile(0.95, "router_rag_retrieval_duration_seconds", "collection"),
                 "p95 {{collection}}")], "s", w=8),
        series("Rerank time p95", [(quantile(0.95, "router_rag_rerank_duration_seconds",
                                             "collection"), "{{collection}}")], "s", w=8),
        series("Chunks kept per retrieval", [(avg("router_rag_chunks", "collection", "1h"),
                                              "{{collection}}")], "short", w=8, minimum=0),
        series("Empty retrievals and reranker failures per hour",
               [("sum by (collection) (increase(router_rag_empty_total[1h]))",
                 "empty {{collection}}"),
                ("sum (increase(airouter_reranker_failures_total[1h]))", "reranker failed")],
               "short", minimum=0,
               desc="Empty: past the relevance gate, but nothing survived the reranker."),
        bars("Code-search reindexes (24 h)",
             "sum by (repo, outcome) (increase(router_codesearch_reindex_total[24h]))",
             "{{repo}} {{outcome}}"),
        row("Qdrant and ingest"),
        table("Collections", "collection_points",
              {"collection": "Collection", "Value": "Points"}, w=8),
        series("Ingested per hour",
               [("sum (increase(ingest_files_ingested_total[1h]))", "files"),
                ("sum (increase(ingest_segments_upserted_total[1h]))", "segments"),
                ("sum (increase(ingest_errors_total[1h]))", "errors")], "short", w=8, minimum=0),
        series("Embedding time p95",
               [(quantile(0.95, "ingest_embedding_duration_seconds", "application"), "p95")],
               "s", w=8),
    ])


def git_agent():
    return dashboard("git-agent", "git-agent", "Plan group 6: git-agent's runs, queue and PRs.", [
        row("Runs"),
        bars("Runs (7 d), by tool and outcome",
             "sum by (tool, outcome) (increase(gitagent_runs_total[7d]))", "{{tool}} {{outcome}}"),
        series("Average run time, by tool", [(avg("gitagent_run_seconds", "tool", "1d"),
                                              "{{tool}}")], "s", minimum=0),
        stat("Waiting for a lane", [("gitagent_lane_waiting", "{{lane}}")], w=8),
        stat("Issues queued", [("gitagent_issues_queued", "{{queue}}")], w=8),
        stat("Open pull requests", [("gitagent_pulls_open", "{{state}}")], w=8),
        row("Pull requests"),
        bars("Answers on pull requests (7 d)",
             "sum by (repos, kind, outcome) (increase(gitagent_pulls_answers_total[7d]))",
             "{{repos}} {{kind}} {{outcome}}"),
        series("Merged share, by tool (30 d)",
               [('sum by (tool) (increase(gitagent_pulls_total{outcome="merged"}[30d])) / '
                 "sum by (tool) (increase(gitagent_pulls_total[30d]))", "{{tool}}")],
               "percentunit", minimum=0, desc="merged / (merged + closed)."),
        row("create_app and enhance_app"),
        series("Repair rounds per app build", [(avg("gitagent_app_build_rounds", "type", "7d"),
                                                "{{type}}")], "short", w=8, minimum=0),
        series("Build and repair time per app", [(avg("gitagent_app_build_duration_seconds",
                                                      "type", "7d"), "{{type}}")], "s", w=8),
        bars("App builds (30 d), by outcome",
             "sum by (type, outcome) (increase(gitagent_app_build_rounds_count[30d]))",
             "{{type}} {{outcome}}", w=8),
        row("Models"),
        bars("Model calls (24 h), by role and outcome",
             "sum by (role, outcome) (increase(gitagent_model_calls_total[24h]))",
             "{{role}} {{outcome}}"),
        series("Average model call, by role", [(avg("gitagent_model_duration_seconds", "role",
                                                    "1h"), "{{role}}")], "s", minimum=0),
        series("Tokens per hour, by model",
               [("sum by (model, kind) (increase(gitagent_tokens_total[1h]))",
                 "{{model}} {{kind}}")], "short", w=24, minimum=0),
    ], time="now-7d")


def ci():
    return dashboard("ci", "CI, deploys and cloud",
                     "Plan groups 5 and 7: CI checks and deploys (textfile metrics on defiant), "
                     "and cloud spend.", [
        row("CI"),
        table("Last check per repo and outcome", "ci_check_last_timestamp_seconds * 1000",
              {"repo": "Repo", "outcome": "Outcome", "Value": "When"}, w=12, h=10,
              time_columns=("Value",)),
        bars("Checks (7 d), by outcome", "sum by (outcome) (increase(ci_check_total[7d]))",
             "{{outcome}}", w=6, h=10),
        bars("Last check's duration", "ci_check_duration_seconds", "{{repo}}", "s", w=6, h=10),
        row("Deploys"),
        table("Last deploy per service and outcome", "deploy_last_timestamp_seconds * 1000",
              {"service": "Service", "outcome": "Outcome", "Value": "When"}, w=12, h=8,
              time_columns=("Value",)),
        bars("Deploys (30 d), by service and outcome",
             "sum by (service, outcome) (increase(deploy_total[30d]))", "{{service}} {{outcome}}",
             w=12, h=8),
        table("Running builds", "app_build_info",
              {"application": "App", "host": "Host", "commit": "Commit", "dirty": "Dirty",
               "built": "Built"}, w=24, h=7),
        row("Mutation testing"),
        bars("Mutation score (last weekly run)", "mutation_score", "{{repo}}", "percentunit",
             w=8, h=8, desc="Share of PIT's mutants the tests detected (cluster-build#29); the "
             "survivors are listed in each repo's 'Surviving mutants' issue."),
        bars("Surviving mutants (last weekly run)", "mutation_survivors", "{{repo}}", w=8, h=8),
        table("Last mutation run per repo and outcome",
              "mutation_last_timestamp_seconds * 1000",
              {"repo": "Repo", "outcome": "Outcome", "Value": "When"}, w=8, h=8,
              time_columns=("Value",)),
        row("Cloud"),
        stat("Today's budget left", [("router_cloud_budget_remaining_usd", "")], "currencyUSD",
             w=6),
        series("Cloud spend per day", [("sum by (provider) "
                                        "(increase(router_cloud_cost_usd_total[1d]))",
                                        "{{provider}}")], "currencyUSD", w=9, minimum=0),
        bars("Cloud calls (7 d), by provider and outcome",
             "sum by (provider, outcome) (increase(router_cloud_calls_total[7d]))",
             "{{provider}} {{outcome}}", w=9),
    ], time="now-7d")


DASHBOARDS = [chat, nodes, rag, git_agent, ci]


def main(argv):
    check = "--check" in argv
    stale = []
    for make in DASHBOARDS:
        d = make()
        path = HERE / f"{d['uid']}-dashboard.json"
        text = json.dumps(d, indent=2) + "\n"
        if check:
            if not path.exists() or path.read_text() != text:
                stale.append(path.name)
        else:
            path.write_text(text)
            print("wrote", path.name)
    if stale:
        print("out of date (run gen-dashboards.py):", ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
