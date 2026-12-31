# Monitoring: Prometheus on mini3; Grafana, Loki and Tempo on mini2

Enhancement #7 (Ai-router#1); the plan and what each group tracks: `docs/Observability_Plan.md`.
Phase A (2026-11-20): config in git, scrape targets fixed, a health probe for every service, the
Cluster dashboard. Phase B (2026-11-24): node exporters on defiant, ultra64 and m2max, with macOS
memory pressure and defiant's `fm serve` through the textfile collector (`node/`).
Phase G (2026-11-25): logs in Loki (Grafana Alloy on defiant and mini3) and traces in Tempo (every
Spring app, through build-logic), both beside Grafana, on the Synology until 2026-12-31 and on mini2 since (phase 8 of `docs/Container_Hosts_Plan.md`); see "Logs and traces".

| File | What it is |
|---|---|
| `targets.properties` | What `cluster.properties` doesn't name: host names for the `host` label, node exporters, extra probes |
| `gen-prometheus.py` | Writes `prometheus.yml` from `config/cluster.properties` + `targets.properties`; `--check` says if it's out of date |
| `prometheus.yml` | Generated; don't edit. Qdrant's key is a placeholder that `install.sh` fills in |
| `blackbox.yml` | The blackbox exporter's `http_2xx` module (5 s, IPv4, follows redirects) |
| `compose.yml` | The stack on mini3: Prometheus 3.16 (30-day retention) + blackbox exporter 0.27 |
| `install.sh` | Copies the config to `/opt/prometheus` on mini3, checks it with `promtool`, reloads Prometheus, lists the targets |
| `grafana/install.sh` | Data source + every `grafana/*-dashboard.json` into Grafana through its API (token in `~/.config/grafana/token`), then `alerts.py --install` |
| `grafana/gen-dashboards.py` | Writes dashboards 2–6 (Chat, Nodes, RAG, git-agent, CI / deploys / cloud) as `<uid>-dashboard.json`; edit the panels there and rerun (`--check`: the files are current) |
| `grafana/alerts.py` | Alert rules (folder Private AI, group `cluster`), contact points `email` (the router mailer's `to`) and `diagnose` (git-agent's `/api/alerts`, token `~/ai-env/git-agent/alerts-token`, made when missing; cluster-build#13, `docs/Alert_Diagnosis_Plan.md`) and the policy sending every alert to both: service down 2 min, scrape down 5 min, Ollama node down 2 min, a service restarted more than once in an hour without a deploy or planned restart (`ops/restart-service.sh` records those), critical memory pressure 5 min, swap in use above a quarter of the host's memory for 10 min (half on `studio3`, which swaps for every song; cluster-build#93), data volume > 90% for 15 min, a deploy rolled back or failed, a repo's `.ua` graph whose latest update needed a full rebuild or failed for an hour (`ua_update_*` from `ops/ci/ua-update.sh`), a Qdrant collection whose newest good backup is over 36 h old, a failed (or 40 days missing) restore test (`qdrant_backup_*`, `qdrant_restore_test_*` from `ops/qdrant-backup`; cluster-build#45), the cloud budget spent, a creation reported on a public app (`creations_reported_total{app}`, cluster-build#51; mail only, git-agent is not asked). Notifications are grouped by host (one mail and one webhook batch per host). `--print` shows them |
| `node/install.sh` | On a Mac of the cluster: `node_exporter` from Homebrew as login agent `net.blantz.node-exporter` on :9100, and `node/textfile.sh` every 30 s (`net.blantz.node-textfile`); `--fm-url` adds `fm_serve_up` |
| `node/textfile.sh` | `macos_memory_pressure_level` (1 normal, 2 warning, 4 critical), `macos_memory_free_percent`, `fm_serve_up`, `macos_timemachine_running` and `macos_timemachine_copied_bytes` (a large Time Machine backup from defiant stalls the NAS, and Grafana there fails its health check: cluster-build#41) |
| `textfile_event.py` | One CI check or deploy into defiant's textfile directory (phase E): `<metric>_last_timestamp_seconds{label,outcome}`, `<metric>_total{label,outcome}`, `<metric>_duration_seconds{label}`. `ops/ci/ci-check.sh` writes `ci_check_*{repo}` (pass / fail / skipped), `ops/activate.sh` `deploy_*{service}` (ok / rolled-back / rollback / failed). Never fails its caller. Tests: `python3 -m pytest ops/monitoring` |
| `grafana/datasources.py` | The Loki and Tempo data sources (uids `loki`, `tempo`), linked both ways: a log line's `trace_id` opens its trace, a span opens its service's log lines with its trace id; `grafana/install.sh` runs it |
| `loki/loki.yaml`, `tempo/tempo.yaml` | Loki 3.7 (30 days of logs) and Tempo 3.1 (14 days of traces, OTLP on :4317/:4318), one process each, files on mini2 (`/srv/ai/{loki,tempo}`) |
| `../containers/mini2/monitoring/compose.yml` | Grafana, Loki and Tempo as one stack for mini2 (phase 8 of `docs/Container_Hosts_Plan.md`), pasted into Dockhand; running since 2026-12-31; the copies on the Synology are stopped |
| `mini2/prepare.sh` | Makes the data folders on mini2 and copies Loki's and Tempo's config there, checks the Grafana mail secrets; starts nothing |
| `watchdog/` | `watchdog.py` (login agent `net.blantz.monitoring-watchdog` on defiant, every 5 minutes, installed 2026-12-31): asks Grafana, Loki, Tempo and Prometheus for their health from outside them, at the `cluster.*.url` addresses, and mails after two misses and when they answer again; the only thing that says so when the host running Grafana is down (`--print` shows the answers) |
| `alloy/` | Grafana Alloy per host: `common.alloy` (Spring and plain pipelines, Loki), `defiant.alloy` / `mini3.alloy` / `studio3.alloy` (which files, which `service`), login agent `net.blantz.alloy`, `install.sh <host>` |
| `grafana/cluster-dashboard.json` | Cluster: up now, 24 h availability and check time per service; scrapes; host memory, swap, disk |

## Planned downtime

Before a reboot, an OS update or other work that takes a host down, silence its alerts so they send
no mail and git-agent files no issue:

```bash
ops/maintenance.py start 20m defiant macOS update   # a host, or `all` for the whole cluster
ops/maintenance.py list
ops/maintenance.py end all                           # early; it also ends by itself
```

It's a Grafana silence on the `host` label (`cluster=private-ai` for `all`), at most 12 h. Unplanned
outages still alert; git-agent puts a host's alerts that start within 10 minutes of each other in
one issue (`git-agent.alerts.group-window`).

## A host or service moved

```bash
ops/monitoring/gen-prometheus.py      # after editing cluster.properties or targets.properties
ops/monitoring/install.sh
```

## What's where

- Prometheus: `http://10.0.1.248:9090` (mini3, Docker Desktop). Config in `/opt/prometheus`
  (`prometheus.yml`, `blackbox.yml`, `rules/`), bind-mounted; the stack folder is
  `/app/data/stacks/mini3/prometheus`, managed by the stack manager through mini3's Docker proxy.
- Grafana 13: `http://mini2.blantz.net:3340` (`10.0.1.253`), the `grafana` container of the Dockhand stack
  `monitoring` on mini2 (`ops/containers/mini2/monitoring/compose.yml`; data in `/srv/ai/grafana/data`, the mail
  secrets in `/srv/ai/secrets/grafana`). Until 2026-12-31 it ran on the Synology (stack `synology-dashboard`). Dashboards
  and alert rules are overwritten by `grafana/install.sh`: change them here, not in Grafana.
- Alert email goes out through Grafana's own SMTP, the iCloud account Forgejo and the router's mailer
  use. The stack's `grafana` service (`ops/containers/mini2/monitoring/compose.yml`) sets the host,
  the sender name "Private AI" and `MandatoryStartTLS`, and reads three secrets from
  `/srv/ai/secrets/grafana/` (mode 600, owner `ai`, made by hand, each without a trailing newline):
  `smtp-user` and `smtp-password` (from the router's `~/ai-env/router/smtp.properties` and its
  `password-file`) and `smtp-from`, which must be a bare address: Grafana refuses `Name <address>`.
  `GF_SERVER_ROOT_URL` (`http://mini2.blantz.net:3340/`) is the address in alert emails and issues.
- Probes run from mini3, so a service bound to loopback (defiant's `fm serve`) can't be probed;
  defiant's node exporter reports it as `fm_serve_up`.
- A Mac's node exporter, installed or updated (no checkout needed on the host):

  ```bash
  scp -r ~/git/ai/cluster-build/ops/monitoring/node <host>:/tmp/node-exporter
  ssh <host> /tmp/node-exporter/install.sh            # defiant: --fm-url http://127.0.0.1:1976
  ```
- Health checks: `probe_success{job="probe", service, host}`; metrics scrapes: `up{job, host}`.

## Logs and traces (phase G)

- **Loki** (`http://10.0.1.253:3100`) and **Tempo** (`http://10.0.1.253:3200`, OTLP/HTTP on
  `:4318`, gRPC `:4317`) are the `loki` and `tempo` containers of the Dockhand stack `monitoring`
  on mini2, next to Grafana, which reads them on loopback (`http://127.0.0.1:3100`,
  `http://127.0.0.1:3200`). Config and data: `/srv/ai/{loki,tempo}/`. After a config change:
  `ops/monitoring/mini2/prepare.sh`, then restart the container in Dockhand. They were on the
  Synology until 2026-12-31 (stack synology-dashboard, `/volume1/docker/grafana/{loki,tempo}/`,
  kept a week as the way back).
- **Logs:** Grafana Alloy (Homebrew `grafana-alloy`, login agent `net.blantz.alloy`, UI on
  `127.0.0.1:12345`) tails each host's service logs and pushes them to Loki: on defiant the router
  (`router.log`, `launchd.log`), git-agent, Spock, mealie-helper, the reranker and both Ollamas
  (their health-check and poll lines dropped); on mini3 ingest-watcher. Labels: `host`, `service`
  (a Spring app's `spring.application.name`), `filename`, `level`. A Spring line's stack trace stays
  with it, and its `[traceId-spanId]` becomes the structured metadata `trace_id`/`span_id`.

  ```bash
  scp -r ~/git/ai/cluster-build/ops/monitoring/alloy <host>:/tmp/alloy
  ssh <host> /tmp/alloy/install.sh <host>        # defiant (a login agent)
  ssh -t <host> sudo /tmp/alloy/install-daemon.sh <host>   # mini3, studio3: a system daemon, once
  ```

  On mini3 and studio3 Alloy is a **system daemon** (`/Library/LaunchDaemons/net.blantz.alloy.plist`,
  as brian; restart: `sudo launchctl kickstart -k system/net.blantz.alloy`). As a login agent
  started over ssh it was refused its LAN connections (`dial tcp 10.0.1.253:3100: connect: no route
  to host`, macOS Local Network privacy; found 2026-12-31 when the logs from both Macs didn't reach
  Loki); a system daemon isn't subject to it, as for the JVM services. After the daemon is there,
  `install.sh <host>` only renders the config. defiant's Alloy stays a login agent and reaches Loki.

  **The permission is what let studio3 through.** macOS shows a Local Network dialog on the screen of
  the Mac itself the first time Alloy tries to connect to the LAN, and nothing reaches Loki until
  someone approves it there (System Settings → Privacy & Security → Local Network lists `alloy`
  afterwards). It is asked per program, so after a Homebrew upgrade of `grafana-alloy` look at the
  Mac's screen once more: logs stop with `no route to host` in `~/ai-env/alloy/alloy.log` and
  `loki_write_request_duration_seconds_count{status_code="-1"}` grows. studio3 was approved
  2026-12-31 and sent 588 lines at once. mini3 (macOS 15) showed no dialog for the unsigned program;
  after `codesign -f -s - $(readlink -f /usr/local/bin/alloy)` (an ad-hoc signature), a restart of the
  daemon and a first log line, the dialog came, was approved, and `{host="mini3"}` reached Loki. A
  Homebrew upgrade replaces the binary, so sign it again, restart the daemon, and approve the dialog.

  On a container host (mini1, mini2) Alloy is a container of its own that reads every
  container's output from Docker, `service` being the container's name
  (`alloy/container/`; Fedora has no Alloy package):

  ```bash
  ops/monitoring/alloy/container/install.sh mini1   # from defiant
  ```

  In Grafana: Explore → Loki, e.g. `{service="ai-router", level="error"}` or
  `{host="defiant"} |= "NodeBusyException"`.
- **Traces:** every Spring app (build-logic's `net.blantz.app-conventions`) records spans with Micrometer
  Tracing on OpenTelemetry and sends them to Tempo, because `config/cluster.properties` sets
  `management.opentelemetry.tracing.export.otlp.endpoint` (and samples every request). Requests to
  `/actuator` (scrapes, health checks) aren't exported. The router adds its own spans under each
  request (`chat`, `gate.wait`, `model.call`, `rag.retrieval`, `rag.rerank`, `tool.call`; Ai-router's
  CLAUDE.md, "Traces"). In Grafana: Explore → Tempo, search by service (`ai-router`) or by a tag
  such as `request_id`; a span's "Logs for this span" opens its log lines in Loki.
- Prometheus probes `loki` and `tempo` (`/ready`) like the other services, so the service-down
  alert covers them.

