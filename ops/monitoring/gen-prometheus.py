#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Writes ops/monitoring/prometheus.yml from config/cluster.properties and targets.properties.

Usage: ops/monitoring/gen-prometheus.py [--check]
  --check  exit 1 if prometheus.yml isn't what this would write (for CI and before an install)

Prometheus runs on mini3 and probes every service through the blackbox exporter next to it
(group 1 of docs/Observability_Plan.md), and scrapes the services that have metrics. A host that
moves is one edit in cluster.properties, then run this and install.sh.
"""

import sys
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
CLUSTER = HERE.parent.parent / "config" / "cluster.properties"
TARGETS = HERE / "targets.properties"
OUT = HERE / "prometheus.yml"

# install.sh puts Ai-router's Qdrant API key here in the copy it sends to mini3.
QDRANT_KEY = "__QDRANT_API_KEY__"

# Services whose URL is `cluster.<key>.url`, and the path that says they're healthy.
SERVICES = [
    ("router", "router", "/actuator/health"),
    ("git-agent", "git-agent", "/actuator/health"),
    ("spock", "spock", "/actuator/health"),
    ("mealie-helper", "mealie-helper", "/actuator/health"),
    ("music-maker", "music-maker", "/actuator/health"),
    ("poster-maker", "poster-maker", "/actuator/health"),
    ("word-search", "word-search", "/actuator/health"),
    ("maze-maker", "maze-maker", "/actuator/health"),
    ("bible", "bible", "/actuator/health"),
    ("spot-the-difference", "spot-the-difference", "/actuator/health"),
    ("trivia-quiz", "trivia-quiz", "/actuator/health"),
    ("resume-tailor", "resume-tailor", "/actuator/health"),
    ("java-tips", "java-tips", "/actuator/health"),
    ("who-am-i", "who-am-i", "/actuator/health"),
    ("job-finder", "job-finder", "/actuator/health"),
    ("code-quiz", "code-quiz", "/actuator/health"),
    ("ingest-watcher", "ingest", "/actuator/health"),
    ("reranker", "reranker", "/health"),
    ("whisper", "whisper", "/health"),
    ("searxng", "searxng", "/healthz"),
]

# Spring Boot apps with /actuator/prometheus (git-agent's gitagent_* run metrics since git-agent#18;
# Spock and mealie-helper since phase C). Each also reports app_build_info (build-logic).
METRICS = [
    ("ai-router", "router"),
    ("ingest-watcher", "ingest"),
    ("git-agent", "git-agent"),
    ("spock", "spock"),
    ("mealie-helper", "mealie-helper"),
    ("music-maker", "music-maker"),
    ("poster-maker", "poster-maker"),
    ("word-search", "word-search"),
    ("maze-maker", "maze-maker"),
    ("bible", "bible"),
    ("spot-the-difference", "spot-the-difference"),
    ("trivia-quiz", "trivia-quiz"),
    ("resume-tailor", "resume-tailor"),
    ("java-tips", "java-tips"),
    ("who-am-i", "who-am-i"),
    ("job-finder", "job-finder"),
    ("code-quiz", "code-quiz"),
]

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def read_properties(path):
    """The key=value lines of a .properties file, comments and blanks left out."""
    props = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "!")) or "=" not in line:
            continue
        key, value = line.split("=", 1)
        props[key.strip()] = value.strip()
    return props


def host_name(url_or_address, hosts):
    """The short host name for a URL or host:port, else the address itself."""
    if "://" in url_or_address:
        address = urlsplit(url_or_address).hostname or url_or_address
    else:
        address = url_or_address.rsplit(":", 1)[0]
    return hosts.get(address, address)


def address(url):
    """host:port of a URL."""
    parts = urlsplit(url)
    return parts.netloc


def probes(cluster, targets, hosts):
    """(service, url, skipped reason or None) for every health check."""
    found = []
    for service, key, path in SERVICES:
        url = cluster.get(f"cluster.{key}.url")
        if url:
            url = url.rstrip("/") + path
            # mini3's Prometheus can't reach a loopback-only service (the reranker since
            # reranker#1); the router's airouter.reranker.failures metric covers it.
            loopback = urlsplit(url).hostname in LOOPBACK
            found.append((service, url, "loopback only" if loopback else None))
    for key in sorted(cluster):
        if key.startswith("cluster.ollama.") and key.endswith(".url"):
            node = key[len("cluster.ollama.") : -len(".url")]
            found.append((f"ollama-{node}", cluster[key].rstrip("/") + "/api/version", None))
    for key in sorted(cluster):
        if key.startswith("cluster.apple.") and key.endswith(".url"):
            node = key[len("cluster.apple.") : -len(".url")]
            url = cluster[key].rstrip("/") + "/health"
            loopback = urlsplit(url).hostname in LOOPBACK
            found.append((f"fm-serve-{node}", url, "loopback only" if loopback else None))
    if "cluster.qdrant.rest-url" in cluster:
        found.append(("qdrant", cluster["cluster.qdrant.rest-url"].rstrip("/") + "/readyz", None))
    for key in sorted(targets):
        if key.startswith("probe."):
            found.append((key[len("probe.") :], targets[key], None))
    return found


def render(cluster, targets):
    """The whole prometheus.yml."""
    hosts = {k[len("host.") :]: v for k, v in targets.items() if k.startswith("host.")}
    out = [
        "# Generated by ops/monitoring/gen-prometheus.py from config/cluster.properties and",
        "# ops/monitoring/targets.properties. Edit those and run it; don't edit this file.",
        "global:",
        "  scrape_interval: 15s",
        "  evaluation_interval: 15s",
        "  scrape_timeout: 10s",
        "  external_labels:",
        '    cluster: "private-ai"',
        "",
        "rule_files:",
        '  - "/etc/prometheus/rules/*.yml"',
        "",
        "scrape_configs:",
        '  - job_name: "prometheus"',
        "    static_configs:",
        '      - targets: ["localhost:9090"]',
        '        labels: {host: "mini3"}',
        "",
        '  - job_name: "blackbox"',
        "    static_configs:",
        '      - targets: ["blackbox:9115"]',
        '        labels: {host: "mini3"}',
        "",
    ]
    for application, key in METRICS:
        url = cluster.get(f"cluster.{key}.url")
        if not url:
            continue
        out += [
            f'  - job_name: "{application}"',
            '    metrics_path: "/actuator/prometheus"',
            "    static_configs:",
            f'      - targets: ["{address(url)}"]',
            f'        labels: {{application: "{application}", host: "{host_name(url, hosts)}"}}',
            "",
        ]
    if "cluster.qdrant.rest-url" in cluster:
        url = cluster["cluster.qdrant.rest-url"]
        out += [
            '  - job_name: "qdrant"',
            '    metrics_path: "/metrics"',
            "    authorization:",
            "      type: Bearer",
            f'      credentials: "{QDRANT_KEY}"',
            "    static_configs:",
            f'      - targets: ["{address(url)}"]',
            f'        labels: {{application: "qdrant", host: "{host_name(url, hosts)}"}}',
            "",
        ]
    grafana = targets.get("probe.grafana")
    if grafana:
        # Grafana's own metrics (its alert evaluation times, memory, requests): the next stall
        # of Grafana on the NAS leaves data behind (2026-12-18 evening, cluster-build#74).
        base = grafana.split("/api/")[0]
        out += [
            '  - job_name: "grafana"',
            '    metrics_path: "/metrics"',
            "    static_configs:",
            f'      - targets: ["{address(base)}"]',
            f'        labels: {{application: "grafana", host: "{host_name(base, hosts)}"}}',
            "",
        ]
    nodes = sorted((k[len("node.") :], v) for k, v in targets.items() if k.startswith("node."))
    if nodes:
        out += ['  - job_name: "node"', "    static_configs:"]
        for host, target in nodes:
            out += [f'      - targets: ["{target}"]', f'        labels: {{host: "{host}"}}']
        out.append("")
    out += [
        "  # Health checks through the blackbox exporter: probe_success{service, host}.",
        '  - job_name: "probe"',
        '    metrics_path: "/probe"',
        "    params:",
        '      module: ["http_2xx"]',
        "    scrape_interval: 30s",
        "    static_configs:",
    ]
    for service, url, skipped in probes(cluster, targets, hosts):
        if skipped:
            out.append(f"      # {service}: {url} not probed ({skipped}; mini3 can't reach it)")
            continue
        out += [
            f'      - targets: ["{url}"]',
            f'        labels: {{service: "{service}", host: "{host_name(url, hosts)}"}}',
        ]
    out += [
        "    relabel_configs:",
        "      - source_labels: [__address__]",
        "        target_label: __param_target",
        "      - source_labels: [__param_target]",
        "        target_label: url",
        "      - source_labels: [service]",
        "        target_label: instance",
        "      - target_label: __address__",
        '        replacement: "blackbox:9115"',
    ]
    return "\n".join(out) + "\n"


def main(argv):
    text = render(read_properties(CLUSTER), read_properties(TARGETS))
    if "--check" in argv:
        if not OUT.exists() or OUT.read_text() != text:
            print(f"{OUT} is out of date: run {Path(__file__).name}", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
