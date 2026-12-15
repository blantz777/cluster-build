# Container hosts: the apps as Docker images on the two Linux Minis

Status: plan, written 2026-12-15. Nothing is built. Start it once the apps are stable.

## What it does

Today every app is a jar that CI checks and `deploy.sh` copies into `~/ai-env/<service>` on defiant,
run by launchd. In this plan CI also builds a Docker image per app and pushes it to Forgejo's
container registry, and the apps that don't need a Mac run as containers on two Intel Mac Minis
that already run Fedora. defiant gets its memory back for the models, the public apps sit on a
machine with nothing else on it, and moving an app to another host becomes a pull and a restart.

Qdrant stays on the NAS for now (phase 9 looks at it again).

## The hosts

Two identical Mac Minis, model A1347 (late 2012): quad-core i7 2.3 GHz (one may be faster), 16 GB,
1 TB SSD, 8 GB swap, Fedora 44 on Linux 7.0, with a desktop today. Called `dock1` and `dock2` here;
`mini3` is taken (the 2018 Mini that runs ingest-watcher). Choose the real names and fixed addresses
in phase 1 and replace them in this file.

| Host | Runs | Why there |
|---|---|---|
| `dock1` | music-maker, poster-maker, spot-the-difference, word-search, maze-maker | The apps `www.blantz.net` passes on without a sign-in: a break-in through one lands on a host with no Qdrant, no Forgejo, no router |
| `dock2` | bible, mealie-helper; later Grafana, Loki, Tempo | Internal apps, and monitoring on an SSD instead of the NAS's disks (cluster-build#41 was those disks stalling) |
| defiant | The router, git-agent, Spock, the reranker, Ollama, stt-serve, `fm serve`, CI | Need the Mac: its GPU, Tart, or Apple's on-device models |

What can't be a container, and why:

- Ollama, the reranker, the art and music servers, Whisper, `fm serve`, stt-serve: they run on the
  Mac's GPU or Apple frameworks, which a container (a Linux VM on a Mac) can't reach.
- git-agent: its sandbox starts Tart VMs, which needs a macOS host.
- The router could (its native libraries have Linux builds), but it is the hub and calls the
  reranker, `fm serve` and stt-serve on defiant's loopback. It stays.
- Spock stays on defiant in this plan: its dictation calls stt-serve on loopback
  (`cluster.stt.url=ws://127.0.0.1:1977/`). Moving it means opening stt-serve the way phase 7
  opens the reranker.

Both Minis are x86-64; defiant is ARM. Every image is built for `linux/amd64` (and `linux/arm64`
too, so one can be tried on a Mac). The 2012 i7 has AVX but not AVX2: Java doesn't care, but test
any prebuilt image that might (Qdrant, if it ever moves here).

## Phase 0: decisions before starting

1. Names and fixed addresses for the two hosts (DHCP reservations in the router, DNS names like
   the other hosts').
2. The user the containers' files belong to: one account on both hosts (below: `ai`, uid 1000),
   with data under `/srv/ai`.
3. Whether `deploy.sh` keeps its name and learns the new target, or a new `container-deploy.sh`
   sits beside it until the launchd services are retired (this plan assumes the second).

## Phase 1: the hosts, headless and self-starting

On each Mini. Commands are from memory of Fedora and of this model; check each as you go.

1. **Updates and SSH.**
   ```bash
   sudo dnf -y upgrade --refresh
   sudo systemctl enable --now sshd
   ```
   Put defiant's public key (the CI runner's user) in `~/.ssh/authorized_keys`, then turn off
   password logins in `/etc/ssh/sshd_config.d/` (`PasswordAuthentication no`).
2. **Headless.** Boot to text mode, which frees the desktop's memory; no display plug is needed.
   ```bash
   sudo systemctl set-default multi-user.target
   sudo systemctl isolate multi-user.target
   ```
   `sudo systemctl set-default graphical.target` brings the desktop back.
3. **Never sleep.**
   ```bash
   sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
   ```
4. **Power on by itself after a power cut.** A Mac under Linux stays off unless the chipset is
   told otherwise, and the setting is lost when power is, so it is set at every boot. For this
   Intel-chipset Mini the usual setting is the LPC bridge's register `0xa4`:
   ```bash
   lspci -s 00:1f.0        # expect an Intel LPC controller; if not, stop and look the model up
   sudo setpci -s 00:1f.0 0xa4.b=0
   ```
   Make it a boot-time unit, `/etc/systemd/system/power-on-after-loss.service`:
   ```ini
   [Unit]
   Description=Power on again after a power cut (Mac mini)

   [Service]
   Type=oneshot
   ExecStart=/usr/sbin/setpci -s 00:1f.0 0xa4.b=0

   [Install]
   WantedBy=multi-user.target
   ```
   `sudo systemctl enable --now power-on-after-loss`, then test it: shut down, pull the power
   cord for a minute, plug it back in. The host must boot without a key press.
5. **The clock and unattended security updates.** `chronyd` is on by default; add
   `dnf5-plugin-automatic` (security updates only, no automatic reboot) so the hosts don't fall
   behind between Fedora releases. Fedora releases last about 13 months: plan one major upgrade a
   year per host, one host at a time.
6. **The account and the data folder.**
   ```bash
   sudo useradd -u 1000 -m ai        # skip if uid 1000 is already your own account
   sudo mkdir -p /srv/ai && sudo chown ai:ai /srv/ai
   ```

Done when: each host answers `ssh` by name from defiant, has no desktop running, and comes back
by itself after the power test.

## Phase 2: Docker, SELinux, firewalld

### Docker (the standard engine, not Podman)

Fedora ships Podman. Install Docker's own packages from Docker's repository and use only that.

```bash
sudo dnf -y remove podman-docker 2>/dev/null       # the Podman shim that answers to "docker"
sudo dnf -y install dnf-plugins-core
sudo dnf config-manager addrepo --from-repofile=https://download.docker.com/linux/fedora/docker-ce.repo
sudo dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker run --rm hello-world
```

- Check first that Docker's repository has packages for Fedora 44; if it lags a new release,
  point the repo file at the previous release until it catches up.
- `sudo usermod -aG docker ai` lets `ai` run Docker without sudo. Membership of that group is as
  good as root on the host, so only the deploy account gets it.
- `/etc/docker/daemon.json`, then `sudo systemctl restart docker`:
  ```json
  {
    "selinux-enabled": true,
    "log-driver": "json-file",
    "log-opts": { "max-size": "20m", "max-file": "5" },
    "live-restore": true
  }
  ```
  `selinux-enabled` confines each container with SELinux (off by default in Docker's own
  packages); the log options stop a chatty app filling the disk.

### SELinux (stays enforcing)

- A container can only read or write a host folder that carries a container label. Mount every
  host folder with `:Z` (one container owns it) or `:z` (several share it), and `:ro` where the
  app only reads:
  ```yaml
  volumes:
    - /srv/ai/music-maker:/data:Z
    - /srv/ai/cluster:/config:ro,z
  ```
- Only ever label folders under `/srv/ai`. `:Z` on a home folder or a system folder relabels it
  and breaks logins or services.
- When something is refused with "permission denied" though the file modes look right, it is
  SELinux. Look, don't switch it off:
  ```bash
  sudo ausearch -m avc -ts recent
  ```
- `getenforce` must say `Enforcing` when the phase is done.

### firewalld

One thing decides the design: **a port Docker publishes (`ports:` / `-p`) is opened by Docker's
own rules and is not filtered by firewalld's zones.** A firewalld rule that seems to close it
does nothing.

So the apps run with host networking (`network_mode: host`): each listens on its own port on the
host, as it does on defiant, and firewalld decides who reaches it. The ports don't clash
(8084, 8085, 8087, 8089, 8092, 8093, 8094), and the apps see the caller's real address, which
`AddressLimiter` counts by.

```bash
sudo firewall-cmd --get-default-zone                 # FedoraWorkstation or FedoraServer
sudo firewall-cmd --permanent --remove-service=mdns --remove-service=samba-client 2>/dev/null
sudo firewall-cmd --permanent --add-service=ssh
# each app port, from the home network only (10.0.0.x and 10.0.1.x):
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=10.0.0.0/23 port port=8085 protocol=tcp accept'
sudo firewall-cmd --reload
sudo firewall-cmd --list-all
```

- The Workstation zone opens ports 1025-65535 by default. Remove that
  (`--remove-port=1025-65535/tcp --remove-port=1025-65535/udp`) or switch the default zone to
  `FedoraServer`/`public`, or the rich rules mean nothing.
- One rich rule per app port per host; also `9100/tcp` for the node exporter (from mini3,
  10.0.1.248, only).
- Check from another machine, not from the host itself: `nc -vz dock1 8085` from defiant must
  connect; a port with no rule must not.
- Later, optional: limit what `dock1` may call (the router's :8080, Whisper's :9000, Qdrant's
  :6333 and nothing else on the LAN) with a firewalld policy for outgoing traffic. That is what
  turns "nothing else on the host" into "can't reach anything else either".

Done when: `hello-world` runs, SELinux is enforcing, and only SSH and the listed app ports answer
from defiant.

## Phase 3: the registry

Forgejo's package registry is also a container registry; the `ai` org already uses it for Maven.

- Address: `synology.blantz.net:3443` (HTTPS with a Let's Encrypt certificate, so Docker and Jib
  trust it as it is; the plain-HTTP port 3000 would need `insecure-registries` on every client).
- Image names: `synology.blantz.net:3443/ai/<app>:<tag>`. Images belong to the org, private like
  its repos.
- Two tokens for a Forgejo user of the `ai` org: one with `write:package` for CI (on defiant, in
  `~/.gradle/gradle.properties` beside the Maven one, never in git), one with `read:package` on
  each host:
  ```bash
  docker login synology.blantz.net:3443        # as ai, on dock1 and dock2
  ```
- Check Forgejo's `ROOT_URL` matches the address clients use; a mismatch shows as a login that
  works and a push that fails.
- Cleanup rules for the org's container packages (Forgejo: the org's Settings, Packages): keep
  the newest 5 tags per image, remove untagged layers. Without them the NAS fills with old layers.
- Pushes write to the NAS's disks. Images of 200-300 MB are small next to what stalled it, but
  don't push all ten at once.
- GitHub's mirrors carry git only: images stay on Forgejo.

## Phase 4: building the images

- **Jib in build-logic.** `lantz.app-conventions` applies `com.google.cloud.tools.jib`, so every
  app gets `./gradlew jib` with no Dockerfile and no Docker on defiant:
  - base image: a Java 27 runtime (Temurin or Corretto), pinned by digest;
  - platforms `linux/amd64` and `linux/arm64`;
  - tags: the commit's short id, and `latest`;
  - the container runs as uid 1000, not root; the `appInfo` commit and build time stay in the jar.
- **Two apps need more than Java.** music-maker calls `ffmpeg`/`ffprobe`; mealie-helper calls
  `ffmpeg` and `yt-dlp`. A small base image `ai/java-media` (the Java runtime plus those tools;
  its Dockerfile in `cluster-build/ops/containers/java-media/`) is built on a Mini, which has
  Docker, and pushed; Jib uses it for those two. yt-dlp ages fast: rebuild that base monthly.
- **CI.** After a green check on `master`, the workflow runs `jib` for that app (as it publishes a
  library's snapshot today). A pull request never pushes an image.
- **Pilot: maze-maker.** It calls nothing and keeps nothing. Build it, push it, and on `dock1`:
  ```bash
  docker run --rm --network host synology.blantz.net:3443/ai/maze-maker:latest
  ```
  then `ops/smoke.sh` against `dock1`.

Done when: maze-maker's image is in the registry after a push to master and answers on `dock1`.

## Phase 5: running, deploying, watching, backing up

### What a container is given

- `cluster-build/ops/containers/<host>/compose.yml`, one service per app: the image at a pinned
  tag (from a `.env` beside it), `network_mode: host`, `restart: unless-stopped`, a memory limit,
  and its mounts.
- `/srv/ai/cluster/cluster.properties` (read-only), copied by the deploy as `Ai-router/deploy.sh`
  does for defiant; the app is pointed at it with `cluster.config`.
- `/srv/ai/secrets/` (read-only, mode 600 files), holding **only what that host's apps need**,
  pointed at with `cluster.secrets`: `dock1` gets a Qdrant key for word-search, `dock2` one for
  bible and `mealie.token`. Use Qdrant's read-only key for both (they only search), so the key on
  the public host can't change a collection. That needs `read_only_api_key` set on the NAS.
- `/srv/ai/<app>/` for what the app keeps: music-maker's `songs`, `shows`, `makers`;
  poster-maker's `posters`, `makers`; spot-the-difference's `puzzles`. Each app's storage
  properties are set to the mounted path.

### Deploying

`ops/container-deploy.sh <service>` (the counterpart of `activate.sh`): check-all and the mutation
gate as today, build and push the image, then over ssh write the new tag into the host's `.env`,
`docker compose pull` and `up -d`, wait for health, and run `ops/smoke.sh <service>`. A failed
smoke test writes the previous tag back and restarts; `--rollback` and `--list` work on tags as
they do on jars now. `cluster.<app>.url` in `config/cluster.properties` says where each app lives,
so smoke tests, the router's dashboard (`/api/versions`) and Prometheus follow one edit.

### Watching

- The real Linux `node_exporter` on each host (no textfile workaround), scraped by mini3.
- Alloy on each host sending the containers' logs to Loki (`loki.source.docker`), with the same
  `service` label the alert diagnosis looks up.
- `ops/monitoring/gen-prometheus.py` reads the apps' new addresses; the dashboards and the
  "Service down" rule get the new hosts; `ops/maintenance.py` learns their names.
- git-agent's diagnosis prompt gets a line: on `dock1` and `dock2` the services are Docker
  containers (`docker logs <service>`).

### Backing up

On defiant, `~/ai-env/<app>` is in Time Machine. On the Minis nothing is, so this is new work, not
a detail: a nightly job copies `/srv/ai` (songs, slideshows, posters, puzzles, makers' keys) to the
NAS, small files only, and the backup-coverage issue (cluster-build#45) lists it.

## Phase 6: the public apps move to `dock1`

One app at a time, maze-maker and word-search first (they keep nothing), then
spot-the-difference, poster-maker, music-maker. For each:

1. Deploy it on `dock1` beside the running one and smoke-test it there.
2. For an app with data: stop the one on defiant, `rsync -a` its `~/ai-env/<app>` folders to
   `/srv/ai/<app>` on `dock1`, start the container. (Its makers' keys travel with the data, so
   people keep their songs and posters.)
3. Change `cluster.<app>.url`, and Apache's proxy target for its path on `www.blantz.net`
   (`/music/`, `/posters/`, `/spot/`, `/wordsearch/`, `/mazes/`). That server is yours; it must
   keep adding `X-Forwarded-For`, which is how the apps tell a visitor from the home network.
4. Check from outside and from the LAN, including one thing only a maker may do.
5. Remove the launchd daemon on defiant and its `~/ai-env/<app>` after a week.

These apps call the router (`/v1/images/art`, `/v1/audio/music`, chat) and Whisper over the LAN,
which works from any host. Check before the move that none of the router endpoints they use
answers defiant only (`/api/code/search` does; the apps don't use it).

## Phase 7: the reranker opens to `dock2`, then bible moves

bible gets a question's vector from the reranker's `/embed`, and the reranker listens on defiant's
loopback only (`--host 127.0.0.1` in `com.lantz.reranker.plist`; reranker#1 closed it because it
has no authentication). Moving bible off defiant means opening that, on purpose and narrowly:

1. **A key in the reranker.** It refuses a request from another machine without
   `Authorization: Bearer <key>` (the key in `~/.config/ai-secrets/reranker.api-key` on defiant
   and in `dock2`'s secrets); loopback callers, the router, need none. With tests, under the 95%
   gate.
2. **Listen on the LAN.** `--host 0.0.0.0` (or defiant's own address) in the plist template,
   `reranker/deploy.sh`.
3. **Only `dock2` may connect.** A `pf` rule on defiant passing port 8090 from `dock2`'s address
   and blocking it from every other; the key is the second lock, the rule the first.
4. **bible sends the key** (`bible.embed-key=${reranker.api-key}`) and its
   `cluster.reranker.url` becomes defiant's address for callers off defiant. The router keeps
   `localhost`. That is two values for one key in `cluster.properties`: add
   `cluster.reranker.lan-url` instead of changing the one the router reads.
5. Check from `dock2`: `/embed` answers with the key, refuses without; from `dock1` it doesn't
   connect at all.
6. Move bible as in phase 6 (no data to copy), then mealie-helper (it needs the `java-media`
   image and `mealie.token`).

The alternative, if this feels like too much for one app: leave bible on defiant. It is small.

A slow embed makes bible's search slow: the reranker shares the GPU with the models, as now. No
change there.

## Phase 8: monitoring moves off the NAS to `dock2`

Grafana, Loki and Tempo are already containers (the Dockhand stack `synology-dashboard`,
`ops/monitoring/loki-tempo.compose.yml`). Bring the same compose up on `dock2` with their data
copied over, change `cluster.grafana.url`, `cluster.loki.url`, `cluster.tempo.url`, the Alloy
agents' target and Grafana's alert webhook, and stop the NAS stack. Silence alerts first
(`ops/maintenance.py start`). Prometheus stays on mini3. Dockhand can manage the Minis' Docker
too, if one place to look is wanted.

16 GB on `dock2` holds bible, mealie-helper and these three; watch Loki's memory in the first
week.

## Phase 9: later

- **Qdrant.** It stays on the NAS. If the stalls come back or search slows, measure its memory
  and disk there first; 16 GB may be too little beside other things, and the 2012 CPU must be
  tested with Qdrant's image. The old Mac Pro (12 cores, 64 GB, Linux) is the candidate host if a
  Mini isn't enough; it draws several times a Mini's power, so only for this.
- **Spock** to `dock2`, if stt-serve is opened the way the reranker was.
- **A second copy.** With images in the registry and data backed up, either Mini can run the
  other's apps after a failure; write that down as a runbook once both are in use.

## What changes in the docs when a phase lands

`~/git/ai/CLAUDE.md` (and its copy, `workspace-CLAUDE.md`): the services table, the hosts table,
"Deploying / restarting". `docs/private-ai-cluster.html`. Each moved app's README ("Run it",
"Under a path of another site"). `ops/ci/README.md`. `reranker/README.md` ("Loopback only").

## Not checked while writing this

- That Docker's repository has Fedora 44 packages, and the exact `dnf` syntax on that release.
- The `setpci` register for this exact Mini; `lspci` and the power test in phase 1 decide.
- The Minis' default firewalld zone and what it opens.
- That every router endpoint the public apps call answers hosts other than defiant.
- Qdrant's memory use, and whether a read-only key is set on the NAS.
- Memory per app in a container (the limits in the compose files are to be measured, not guessed).
