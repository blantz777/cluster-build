# Observability plan (enhancement #7, Ai-router#1)

Started from scratch on 2026-11-20: the setup we had was built for an older cluster (router on the
M4 Mini, an "intel-mini-1") and tracks almost nothing we now care about. Scope (the user's call):
every group below that is useful, not only per-request spans.

## Where things are today

| Piece | Where | State |
|---|---|---|
| Prometheus 3.16 | mini3 `10.0.1.248:9090` (Docker, 30 d retention) | up; config not in git (the copy in `Ai-router/documentation/docker/prometheus` is older still) |
| Grafana 13.3.1 | Synology `:3340` | up; dashboards and data sources not in git |
| Kibana / Elasticsearch | — | not running |
| Scrape: ai-router | `10.0.1.251:8080` (the M4 Mini's old address) | **down** since the router moved to defiant |
| Scrape: node-m4mini | shuttle `:9100` | up, but shuttle is the ChannelsDVR server now |
| Scrape: ingest-watcher, node-intel-mini (mini3), prometheus | mini3 | up |
| App metrics | ingest-watcher only (`ingest.*`: files, segments, errors, embedding time) | router exposes `/actuator/prometheus` with Spring's defaults; git-agent, Spock, mealie-helper expose none |

Nothing watches defiant's host, the Ollama nodes, Qdrant, the reranker, fm serve, SearXNG, Forgejo
or the CI runner.

## What we track

Each group answers one question. Metric names are Micrometer's (dots); Prometheus shows them with
underscores and unit suffixes. Every app metric carries `application` and `host` tags.

### 1. Is everything up?

- **Health probes** (blackbox exporter on mini3, every 30 s): each service's health URL — router,
  git-agent, Spock, mealie-helper (`/actuator/health`), ingest-watcher, reranker (`/health`), the
  four Ollama instances and the image one (`/api/version`), fm serve, Qdrant (`/readyz`), SearXNG,
  Whisper, Forgejo (`/api/healthz`), Grafana. `probe_success`, `probe_duration_seconds`.
- **Versions:** `app.build.info{commit, dirty, built}` from each app's `/actuator/info` (the
  `appInfo` task already writes it), so a dashboard shows what's deployed where.
- **Alerts:** a probe down 2 minutes; a service restarted more than 3 times in an hour
  (`process.start.time` changes).

### 2. How is chat?

Router, per request (`router.chat.*`), tagged `route`, `model`, `node`, `protocol`
(anthropic / openai / ollama / gemini), `client` (from the User-Agent, coarse: claude-code,
gemini-cli, spock, mealie-helper, other), `stream`, `outcome` (ok / error / cancelled / refused):

- `router.chat.requests` (counter), `router.chat.duration` (timer, histogram),
  `router.chat.ttft` (time to first token), `router.chat.tokens.in` / `.out` (counters; Ollama's
  `prompt_eval_count` / `eval_count`), `router.chat.tokens.per.second` (distribution);
- `router.chat.in.flight` (gauge per node);
- `router.tool.calls{tool, server, outcome}` and `router.tool.duration` — MCP tools (git-agent's, mcpsample);
- `router.skills.injected{skill}`.

### 3. Are the model nodes healthy?

- **Host:** node exporter on defiant, ultra64 and m2max (and shuttle for fm serve): memory used,
  compressed and swapped, swap-ins (the M4 Mini's trouble), CPU, disk, network. macOS's own memory
  pressure level isn't in node exporter: a small textfile script (`memory_pressure`, `vm_stat`)
  adds it.
- **Ollama** has no metrics endpoint, so the router polls each node's `/api/ps` every 30 s:
  `ollama.model.loaded{node, model, num_ctx}` (gauge: bytes in memory),
  `ollama.model.loads{node, model}` (counter: a model appearing, or its `num_ctx` changing — the
  reload that two clients with different `num_ctx` cause), `ollama.up{node}`.
- **Load:** `router.chat.in.flight` per node (group 2) and, once #9's NodeGate exists, its queue
  length and wait time.

### 4. RAG and code search

Router: `router.rag.retrieval.duration`, `router.rag.rerank.duration`, `router.rag.chunks{collection}`
(distribution of chunks kept), `router.rag.empty{collection}` (retrievals that found nothing),
`router.codesearch.reindex{repo, outcome}`. Qdrant's own `/metrics` (scraped from the NAS):
points per collection, search latency. ingest-watcher keeps its `ingest.*` metrics and adds
`ingest.queue.size` and `ingest.last.success` (timestamp).

### 5. Cloud spend

Router: `router.cloud.calls{provider, model, outcome}` (refused counts the gate's refusals),
`router.cloud.cost.usd{provider}` (counter), `router.cloud.budget.remaining.usd` (gauge for today).

### 6. git-agent

- `gitagent.tool.runs{tool, outcome}`, `gitagent.tool.duration{tool}`, `gitagent.lane.waiting{lane}`;
- queue: `gitagent.issues.queued`, `gitagent.pulls.open{state}` (state: ci-failing, needs-you, in
  progress), `gitagent.pulls.answers{kind}` (ci / review / comment);
- create_app: `gitagent.createapp.rounds{type, outcome}`, `gitagent.createapp.duration{type}`,
  `gitagent.createapp.coverage{type}` — so we can see whether runs get faster and cleaner;
- `gitagent.model.calls{role, outcome}`, `gitagent.model.duration{role}` (planner, coder, critic,
  repair, escalation).

### 7. CI and deploys

Written by the scripts into node exporter's textfile directory on defiant (no Pushgateway):
`ci_check_last{repo, outcome}` (timestamp), `ci_check_duration_seconds{repo}`,
`deploy_last{service, outcome}` (outcome: ok / rolled-back), `deploy_rollbacks_total{service}`.
`ops/ci/ci-check.sh` and `ops/activate.sh` write them.

### Logs and traces (later)

- **Logs:** the services write files (`logs/*.log`, launchd's `StandardOutPath`). Recommended:
  **Loki** with Promtail (or Grafana Alloy) on defiant and mini3, shown in the Grafana we have (decided 2026-11-20). Not
  Kibana: Elasticsearch wants several GB of heap and a second UI; Loki is small and lives in
  Grafana.
- **Traces:** OpenTelemetry spans per chat request (route → retrieval → rerank → model, with TTFT),
  Micrometer Tracing with the OTLP exporter, into **Tempo** next to Loki. Worth it once groups 2–4
  show where time goes on average and we need the single slow request.

## Where it all lives

- Config in git: `cluster-build/ops/monitoring/` — `prometheus.yml`, alert rules, blackbox
  config, the textfile scripts, Grafana provisioning (data source, dashboards as JSON), and an
  `install.sh` per host. The stale `Ai-router/documentation/docker/{prometheus,grafana}` goes.
- Prometheus stays on mini3 (already there; small). Grafana stays on the Synology.
- Host names and ports come from `cluster.properties` where they exist; `prometheus.yml` is
  generated from it (`ops/monitoring/gen-prometheus.sh`), so a moved host is one edit.
- Alerts: Grafana alerting, email only, through the same SMTP account Forgejo uses.

## Dashboards

1. **Cluster** — every probe as a tile, versions deployed, alerts firing.
2. **Chat** — requests, errors, TTFT and tokens/s by route and model; in flight per node; clients.
3. **Nodes** — memory, swap and pressure per Mac; loaded models and reloads per Ollama.
4. **RAG** — retrieval and rerank time, empty retrievals, collection sizes, ingest.
5. **git-agent** — runs, queue, PRs, create_app rounds and time.
6. **CI and deploys** — pass rate and time per repo, deploys and rollbacks; cloud spend.

## Phases

| Phase | What | Who |
|---|---|---|
| A (**done 2026-11-20**) | `ops/monitoring/` in git; fix the scrape targets (router on defiant, drop shuttle's node job or relabel it fm-serve); blackbox probes for group 1; Grafana data source and Cluster dashboard | me; installs on mini3 and the Synology with you |
| B (**done 2026-11-24**) | Node exporter on defiant, ultra64, m2max (Homebrew, a launchd plist each) + the memory-pressure textfile script | the plists and script: me; installing on ultra64/m2max: you |
| C (**done 2026-11-24**; the router, git-agent and ingest-watcher report `app_build_info` from their next deploy) | `/actuator/prometheus` on git-agent (already, git-agent#18), Spock, mealie-helper; `app_build_info` from `build-logic`'s conventions. The `application` and `host` tags are Prometheus target labels (gen-prometheus.py), not app tags | me |
| D (**done 2026-11-24**, Ai-router 567d0ef; names in Ai-router's `documentation/reference/observability.md`, "Metrics") | Router metrics: groups 2, 3 (Ollama poller), 4, 5 | me |
| E (**done 2026-11-24**, git-agent 1fb267e, cluster-build 92d94d3; a deploy's duration is activate.sh's restart and smoke test, not the build) | git-agent metrics (group 6); CI/deploy textfile metrics (group 7: `ci_check_*{repo,outcome}`, `deploy_*{service,outcome}` from `ops/monitoring/textfile_event.py`; a rollback is `deploy_total{outcome="rolled-back"}`). create_app's coverage isn't read from a passing build: left out | me |
| F (**done 2026-11-25**: installed; Grafana's SMTP on, test email sent) | Dashboards 2–6 as provisioned JSON (`grafana/gen-dashboards.py`); alert rules and email (`grafana/alerts.py`) | me; Grafana's SMTP with you |
| G (**done 2026-11-25**: Loki and Tempo up, the five apps deployed and tracing, Alloy on defiant and mini3) | Loki (+ Alloy on defiant and mini3) for logs; OTel traces from every Spring app into Tempo, the router's own spans (`ops/monitoring/README.md`, "Logs and traces") | me; the NAS stack with you |

Each phase is its own commit and deploy, asked for each time.

## Decisions (2026-11-20)

1. Logs: **Loki** in the existing Grafana (with Promtail or Alloy), not Elasticsearch + Kibana.
2. Alerts: **email only**, through the SMTP account Forgejo uses.
3. Prometheus retention stays **30 days**.
