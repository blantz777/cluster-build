# Monitoring: Prometheus on mini3, Grafana on the Synology

Enhancement #7 (Ai-router#1); the plan and what each group tracks: `docs/Observability_Plan.md`.
Phase A (2026-11-20): config in git, scrape targets fixed, a health probe for every service, the
Cluster dashboard. Phase B (2026-11-24): node exporters on defiant, ultra64 and m2max, with macOS
memory pressure and defiant's `fm serve` through the textfile collector (`node/`).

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
| `grafana/alerts.py` | Alert rules (folder Private AI, group `cluster`), contact point `email` (the router mailer's `to`) and the policy sending every alert there: service down 2 min, scrape down 5 min, Ollama node down 2 min, a service restarted > 3 times in an hour, critical memory pressure 5 min, data volume > 90% for 15 min, a deploy rolled back or failed, the cloud budget spent. `--print` shows them |
| `node/install.sh` | On a Mac of the cluster: `node_exporter` from Homebrew as login agent `com.lantz.node-exporter` on :9100, and `node/textfile.sh` every 30 s (`com.lantz.node-textfile`); `--fm-url` adds `fm_serve_up` |
| `node/textfile.sh` | `macos_memory_pressure_level` (1 normal, 2 warning, 4 critical), `macos_memory_free_percent`, `fm_serve_up` |
| `textfile_event.py` | One CI check or deploy into defiant's textfile directory (phase E): `<metric>_last_timestamp_seconds{label,outcome}`, `<metric>_total{label,outcome}`, `<metric>_duration_seconds{label}`. `ops/ci/ci-check.sh` writes `ci_check_*{repo}` (pass / fail / skipped), `ops/activate.sh` `deploy_*{service}` (ok / rolled-back / rollback / failed). Never fails its caller. Tests: `python3 -m pytest ops/monitoring` |
| `grafana/cluster-dashboard.json` | Cluster: up now, 24 h availability and check time per service; scrapes; host memory, swap, disk |

## A host or service moved

```bash
ops/monitoring/gen-prometheus.py      # after editing cluster.properties or targets.properties
ops/monitoring/install.sh
```

## What's where

- Prometheus: `http://10.0.1.248:9090` (mini3, Docker Desktop). Config in `/opt/prometheus`
  (`prometheus.yml`, `blackbox.yml`, `rules/`), bind-mounted; the stack folder is
  `/app/data/stacks/mini3/prometheus`, managed by the stack manager through mini3's Docker proxy.
- Grafana 13: `http://synology.blantz.net:3340`, the `Grafana` container of the Dockhand stack
  `synology-dashboard` (`/volume1/docker/dockhand/stacks/Synology NAS/synology-dashboard/`). Dashboards
  and alert rules are overwritten by `grafana/install.sh`: change them here, not in Grafana.
- Alert email goes out through Grafana's own SMTP, the iCloud account Forgejo and the router's mailer
  use. It needs these in the stack's `grafana` service, then a redeploy of the stack (the password
  file in the data volume, owned by 1026, mode 600):

  ```yaml
      GF_SMTP_ENABLED: "true"
      GF_SMTP_HOST: smtp.mail.me.com:587
      GF_SMTP_USER: <username in ~/ai-env/router/smtp.properties>
      GF_SMTP_PASSWORD__FILE: /var/lib/grafana/smtp-password
      GF_SMTP_FROM_ADDRESS: <from in ~/ai-env/router/smtp.properties>
      GF_SMTP_FROM_NAME: Private AI
      GF_SMTP_STARTTLS_POLICY: MandatoryStartTLS
  ```
- Probes run from mini3, so a service bound to loopback (defiant's `fm serve`) can't be probed;
  defiant's node exporter reports it as `fm_serve_up`.
- A Mac's node exporter, installed or updated (no checkout needed on the host):

  ```bash
  scp -r ~/git/ai/cluster-build/ops/monitoring/node <host>:/tmp/node-exporter
  ssh <host> /tmp/node-exporter/install.sh            # defiant: --fm-url http://127.0.0.1:1976
  ```
- Health checks: `probe_success{job="probe", service, host}`; metrics scrapes: `up{job, host}`.
