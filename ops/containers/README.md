# The apps that run as containers

The plan and what was found on the hosts: `docs/Container_Hosts_Plan.md` (cluster-build#56).

| Here | What |
|---|---|
| `hosts` | the container hosts: name and address |
| `base.yml` | what every app's stack has in common (host networking, read-only, no capabilities, the settings mount) |
| `<host>/<app>/compose.yml` | one stack per app; the folder says which host runs it |
| `java-media/` | the base image with ffmpeg (music-maker); `build.sh` builds it on a host and pushes it |
| `java-ytdlp/` | `ai/java-ytdlp`: `java-media` plus yt-dlp (mealie-helper); `build.sh` builds it on a host and pushes it |
| `fonts.sh` | copies the macOS fonts poster-maker and music-maker letter with from defiant to a host |
| `backup/` | the nightly pull of each host's `/srv/ai` to defiant |
| `sync-data.sh` | before an app's cutover only: copies what it keeps on defiant to its host |

**Before a cutover** that stops the original on defiant, silence defiant's alerts for the time it takes:
`ops/maintenance.py start 20m defiant cutover of <app>` (`monitoring/README.md`, "Planned downtime").
Without it, the probes of the stopped service mail and file an issue (bible and mealie-helper,
2026-12-18 19:07, cluster-build#72), and git-agent diagnoses a planned stop.

## Deploying

From defiant, as for a jar (`ops/activate.sh`), with the same checks, smoke test and rollback:

```bash
ops/container-deploy.sh maze-maker > /tmp/deploy.log 2>&1   # never pipe it
ops/container-deploy.sh maze-maker --list
ops/container-deploy.sh maze-maker --rollback
```

It deploys the app's commit in `~/git/ai/<app>`. CI pushes that image after a green check on
master; when the tag is missing the script builds and pushes it. The stack, `base.yml` and
`config/cluster.properties` are copied to the host on every deploy, so a change to any of them takes
a deploy of each app it concerns. Nothing is edited on the host or in Dockhand, which only shows
the stacks (through Hawser).

## On a host

Everything is under `/srv/ai`, owned by the user `ai` (uid 1001, the user the containers run as;
defiant logs in as `ai` with its ssh key):

| Path | What |
|---|---|
| `/srv/ai/stacks/<app>/` | `compose.yml`, `.env` (the tag that runs), `tags` (the last 5 deployed) |
| `/srv/ai/cluster/cluster.properties` | the cluster's settings, read-only in the containers |
| `/srv/ai/secrets/<app>/` | one file per secret property, mode 600; filled by hand, never by a script |
| `/srv/ai/<app>/` | what the app keeps (`/data` in its container) |

`mini2` (the internal apps, phase 7) has the same layout under `/srv/ai`, with its stacks in
`mini2/<app>/`.

A secret, without showing it (word-search's Qdrant key on mini1, the read-only one):

```bash
ssh ai@10.0.1.252 'umask 077; mkdir -p /srv/ai/secrets/word-search && cat > /srv/ai/secrets/word-search/qdrant.api-key' < ~/.config/ai-secrets/qdrant.read-only-api-key
```

## A new app

1. Its image: `IMAGES` in `ops/ci/ci-check.sh`, and `containerJvmFlags` in its `build.gradle`.
2. `<host>/<app>/compose.yml`, copied from one like it (maze-maker keeps nothing, poster-maker
   keeps files, word-search has a secret).
3. Its port in the host's firewall (the plan, phase 2 step 5), and the host's names in
   `cluster.web.hosts`.
4. Its checks in `ops/smoke.sh`, asked of `$H`.
