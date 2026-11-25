# The cluster explains itself: alert → logs → diagnosis → issue (cluster-build#13)

Status: built 2026-11-25 (git-agent `alerts` package; Grafana's `diagnose` contact point); live check pending.
Builds on the observability plan (Ai-router#1, `Observability_Plan.md`):
the alert rules and email of phase F, Loki and Tempo of phase G.

## What it does

When a Grafana alert fires, git-agent collects the alert, the service's recent logs from Loki and a
few metrics from Prometheus, has a model write what happened and the likely cause, and opens one
issue labelled `bug` in the repo concerned (a hidden `<!-- alert=<rule>/<scope> -->` marker in its
text identifies the alert), or comments on the one already open for that alert. When the alert resolves, it says so on the issue. Grafana's alert email still goes out as
today; the issue is where the explanation lives, and the email links to nothing new.

Nothing is fixed automatically: the issue is not labelled `git-agent`, so the job queue never picks
it up. You read it, and if you want a fix you add the label (or file a job) yourself.

## Where it runs: git-agent

git-agent already files and comments on issues in the `ai` repos as its own user (`ForgejoClient`,
token in `~/ai-env/git-agent/forgejo-token`), calls the models at `background` priority through the
router's node gates, and records each run (`RunRecords`). The router would need
a second Forgejo client and token. The cost: an alert about git-agent itself can't be diagnosed while
git-agent is down; Grafana's email still arrives, and the diagnosis runs when it's back if the alert
is still firing (see "Missed alerts").

## Flow

1. **Trigger.** A second Grafana contact point, `diagnose` (type webhook), posts to
   `http://defiant.blantz.net:8082/api/alerts` with a bearer token (`alerts.py` installs it; the
   token is a file on defiant, `~/ai-env/git-agent/alerts-token`, also given to Grafana). The
   notification policy sends every alert to `email` and, as a child route with `continue: true`, to
   `diagnose`. Grafana groups by `alertname` and sends again only after `repeat_interval` (12 h).
2. **Accept fast.** `AlertController` checks the token, answers 202 at once, and queues each alert
   of the payload (`status`, `labels`, `annotations`, `startsAt`, `fingerprint`, `values`). Grafana
   retries a failed webhook; a duplicate (same fingerprint and `startsAt`) is dropped.
3. **Work it** on git-agent's own `alerts` thread, one alert at a time (`AlertDiagnosis`; not the
   `long-jobs` thread, where a create_app can hold the line for hours):
   - **Which service and repo** (table below), from the alert's labels (`service`, `node`,
     `application`, `job`, `host`, in that order: an Ollama node's alert comes from the router's
     metrics, which carry the router's `job` and `host` too).
   - **Logs:** Loki `query_range` for that service (or host) from 30 minutes before `startsAt` to
     now: first `level=~"error|warn"`, then, if fewer than 50 lines, everything; at most 200 lines,
     newest last, repeated lines folded ("×37"), each cut to 500 characters, secrets masked
     (`Bearer …`, `token=…`, `password…`, API keys).
   - **Metrics:** the rule's own expression over the last hour (Prometheus `query_range`, 1-minute
     steps), plus `up`, `process_start_time_seconds` changes (restarts) and the last `deploy_*`
     and `ci_check_*` for the service.
   - **Traces:** later. With the apps sending spans, the slowest or failed traces of the service in
     that window can be added (Tempo search `{resource.service.name="…" && status=error}`).
4. **Diagnose.** One call to the escalation model (gpt-oss:120b on defiant, `background`), thinking
   on. The alert, logs and metrics are fenced as data, not instructions (logs can carry any text).
   The answer has fixed headings: **What happened**, **Likely cause**, **Evidence** (quoted log
   lines and numbers from the data only), **What to check next**, **Confidence** (low / medium /
   high). The model has no tools.
5. **File.** In the repo concerned:
   - an open issue with the marker `<!-- alert=<rule uid> scope=<service or host> -->` gets a
     comment (a firing alert that was resolved before: "fired again at …" plus the new diagnosis);
   - otherwise a new issue, title `<alert title>: <service> on <host>`, label `bug` (the org has no
     `alert` label; the marker is what identifies it),
     body = the diagnosis, the alert's summary and start time, links to Grafana (the rule and
     Explore on the logs) and the evidence folded under `<details>`.
   - Resolved: a comment "resolved at …, after N minutes". The issue stays open: you close it.
6. **Record.** A run of tool `diagnose_alert` in `ToolRunTracker` and `RunRecords` (the prompt,
   answer and data are kept 14 days like any run); `gitagent_alerts_total{rule, outcome}`.

## Repos and services

| Alert label | Repo |
|---|---|
| `service`/`application`/`job` = `router`, `ai-router` | Ai-router |
| `git-agent`, `spock`, `mealie-helper`, `ingest-watcher`, `reranker` | the repo of that name |
| `ollama-*`, `node` (`ollama-down`), `whisper`, `searxng`, `fm-serve-*`, `qdrant`, `forgejo`, `grafana`, `loki`, `tempo` | cluster-build |
| host rules (memory, disk) | cluster-build |
| `cloud-budget` | Ai-router (the rule's own `repo` label, set in `alerts.py`) |
| `deploy-failed` | the deployed service's repo |

The probe names the router `router` while its logs and traces say `ai-router`: the lookup maps both.
A rule's own `repo` label wins; then a table in `application.properties`
(`git-agent.alerts.repos.<service>=<repo>`), with cluster-build as the default. Logs: a service's own
stream in Loki; an Ollama node's only for defiant's two (`ultra128`, `image`), the others ship none;
a host alert reads the host's logs where Alloy runs (defiant, mini3).

## Limits

- At most one diagnosis per rule and scope per `repeat_interval`, and at most
  `git-agent.alerts.max-per-hour` (6) model calls an hour: a storm of alerts (a node down takes
  several services with it) gets one issue per rule, and the rest only a comment with the alert.
- The data sent to the model is capped (~12k tokens) so it fits the escalation model's context
  with room for the answer.
- On by `git-agent.alerts.enabled` (default false until checked live).

## Missed alerts (not built)

If git-agent was down when an alert fired, Grafana's retries may have run out, and the alert gets
only its email until Grafana repeats it (12 h). A catch-up at startup (ask Grafana for the alerts
firing now and diagnose those without an open issue) would need a Grafana token on defiant for
git-agent; left out until it's missed.

## Pieces

| Piece | Where |
|---|---|
| `alerts/AlertController` (`POST /api/alerts`, token check, 202) | git-agent |
| `alerts/Alert` (the webhook's alerts), `alerts/AlertScope` (logs, series, repo) | git-agent |
| `alerts/AlertDiagnosis` (queue, data, model, issue), `alerts/AlertSettings` | git-agent |
| `alerts/Telemetry` (Loki and Prometheus readers, secrets masked) | git-agent |
| `ForgejoClient.openIssues` / `createIssue` / `comment` (existing) | git-agent |
| prompt `prompts/alert-diagnosis/diagnose.txt` | git-agent |
| `diagnose` contact point, child route, token | cluster-build `ops/monitoring/grafana/alerts.py` |
| `cluster.loki.url`, `cluster.prometheus.url`, `cluster.grafana.url` | cluster-build `config/cluster.properties` |

## Checking it

- Unit tests with a recorded Grafana payload, a fake Loki/Prometheus and a mocked model.
- Live: Grafana's "Test" on the `diagnose` contact point sends a sample alert; then stop a service
  that matters little (mealie-helper) for 3 minutes and see the issue appear, and the "resolved"
  comment after it starts again.

## Open questions

1. ~~git-agent or the router?~~ git-agent (decided 2026-11-25).
2. Should a resolved alert close its issue when the diagnosis was "transient" (a restart during a
   deploy), or always leave it for you?
3. Also mail the diagnosis (the router's mailer), or is Grafana's email plus the issue enough?
