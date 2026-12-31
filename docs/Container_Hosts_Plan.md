# Container hosts: the apps as Docker images on the two Linux Minis

Status: plan, written 2026-12-15. Phase 0 is decided, phase 1 is done on both hosts (2026-12-16),
phases 2 and 3 on both (2026-12-17), phases 4 and 5 the same day. Phase 6 is half done: the six
public apps run as containers on `mini1` beside the originals on defiant. All six are cut over:
`www.blantz.net` reaches them on `mini1`. The clean-up on defiant is done (2026-12-31): the six apps' `deploy.sh`, `restart.sh`, plists in the repos, deploy workflows, `activate.sh`/`deploy-all.sh`/`ci-deploy.sh` entries, `defiant.alloy` lines and `~/ai-env/<app>` folders are gone; only the six plists in `/Library/LaunchDaemons` wait for the owner's `sudo ops/containers/remove-defiant-original.sh <six apps>`. Phase 7 is done (2026-12-18): the reranker
opens to `mini2` behind a key and a `pf` rule, and bible and mealie-helper run on `mini2`, with
Apache, the router and monitoring pointing there. Left of it: a real yt-dlp video import.
Phase 8 (2026-12-31): Prometheus stays on mini3; Grafana, Loki and Tempo run on `mini2`
(`ops/containers/mini2/monitoring`, deployed from Dockhand) and the monitoring watchdog runs on
defiant. Cut over the same day: addresses, Grafana's data sources, Prometheus's probes and
every host's Alloy point at mini2, and the router, git-agent, Spock, the eleven container apps and
ingest-watcher were restarted for the trace address (2026-12-31). The NAS stack was cut down to Prometheus and the exporters.
Left: the NAS data folders (`/volume1/docker/grafana/{data,loki,tempo}`), deleted after a week of mini2 running.

## What it does

Today every app is a jar that CI checks and `deploy.sh` copies into `~/ai-env/<service>` on defiant,
run by launchd. In this plan CI also builds a Docker image per app and pushes it to Forgejo's
container registry, and the apps that don't need a Mac run as containers on two Intel Mac Minis
that already run Fedora. defiant gets its memory back for the models, the public apps sit on a
machine with nothing else on it, and moving an app to another host becomes a pull and a restart.

Qdrant stays on the NAS for now (phase 9 looks at it again).

## The hosts

Two Mac Minis, model A1347 (late 2012): quad-core i7, 16 GB, 1 TB SSD, 8 GB swap, Fedora 44 on
Linux 7.0. `mini2` is the faster of the two. (`mini3` is the 2018 Mini that runs ingest-watcher.)

| Host | Address | Speed |
|---|---|---|
| `mini1` | 10.0.1.252 | the slower |
| `mini2` | 10.0.1.253 | the faster |

The roles below follow the plan's first draft: the public apps on `mini1`, the internal apps and
later monitoring on `mini2`. People wait on the public apps, and Music Maker's slideshow export
(ffmpeg) is the heaviest CPU work either host will do, so there is a case for swapping the roles
and giving the public apps the faster host. Decide before phase 6; until an app has moved, a swap
is only an edit to this file.

| Host | Runs | Why there |
|---|---|---|
| `mini1` | music-maker, poster-maker, spot-the-difference, word-search, maze-maker, trivia-quiz | The apps `www.blantz.net` passes on without a sign-in: a break-in through one lands on a host with no Qdrant, no Forgejo, no router |
| `mini2` | bible, mealie-helper; later Grafana, Loki, Tempo | Internal apps, and monitoring on an SSD instead of the NAS's disks (cluster-build#41 was those disks stalling) |
| defiant | The router, git-agent, Spock, the reranker, Ollama, stt-serve, `fm serve`, CI | Need the Mac: its GPU, Tart, or Apple's on-device models |

What can't be a container, and why:

- Ollama, the reranker, the art and music servers, Whisper, `fm serve`, stt-serve: they run on the
  Mac's GPU or Apple frameworks, which a container (a Linux VM on a Mac) can't reach.
- git-agent: its sandbox starts Tart VMs, which needs a macOS host.
- The router could (its native libraries have Linux builds), but it is the hub and calls the
  reranker, `fm serve` and stt-serve on defiant's loopback. It stays.
- Spock stayed on defiant until phase 9 (2026-12-31) because its dictation calls stt-serve on
  loopback (`cluster.stt.url=ws://127.0.0.1:1977/`); it moved with dictation off, and ai/spock#21 has
  what turning it on takes (opening stt-serve the way phase 7 opened the reranker).

Both Minis are x86-64; defiant is ARM. Every image is built for `linux/amd64` (and `linux/arm64`
too, so one can be tried on a Mac). The 2012 i7 has AVX but not AVX2: Java doesn't care, but test
any prebuilt image that might (Qdrant, if it ever moves here).

## Phase 0: decisions before starting (complete, 2026-12-16)

1. **Names and fixed addresses:** `mini1` at 10.0.1.252 and `mini2` at 10.0.1.253.
2. **The user the containers' files belong to:** `ai`, uid 1001, on both hosts, with data under
   `/srv/ai`.
3. **The deploy script:** a new `container-deploy.sh` beside `deploy.sh`, which stays as it is
   until the launchd services are retired.

## Phase 1: the hosts, headless and self-starting

On each Mini. Commands are from memory of Fedora and of this model; check each as you go.

All six steps are done on both hosts (2026-12-16, by the user). Two loose ends turned up when
`mini1` was looked at afterwards, and are the first things in phase 2: defiant's key is not
accepted on `mini2`, and `mini1`'s address has the prefix `/32`.

1. **Updates and SSH.** Done.
   ```bash
   sudo dnf -y upgrade --refresh
   sudo systemctl enable --now sshd
   ```
   Put defiant's public key (the CI runner's user) in `~/.ssh/authorized_keys`, then turn off
   password logins in `/etc/ssh/sshd_config.d/` (`PasswordAuthentication no`).
2. **Headless.** Done. Boot to text mode, which frees the desktop's memory; no display plug is needed.
   ```bash
   sudo systemctl set-default multi-user.target
   sudo systemctl isolate multi-user.target
   ```
   `sudo systemctl set-default graphical.target` brings the desktop back.
3. **Never sleep.** Done.
   ```bash
   sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
   ```
4. **Power on by itself after a power cut.** Done. A Mac under Linux stays off unless the chipset is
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
5. **The clock and unattended security updates.** Done. Two parts, on each host.

   **The clock.** `chronyd` is on by default on Fedora; confirm it rather than assume it, since
   certificates, log times and the apps' daily jobs (the verse and the puzzle of the day) depend
   on it.
   ```bash
   timedatectl
   ```
   Expect `System clock synchronized: yes`, `NTP service: active`, `RTC in local TZ: no` and the
   time zone defiant uses, `America/New_York`. To put right whatever differs:
   ```bash
   sudo systemctl enable --now chronyd              # NTP service not active
   sudo timedatectl set-timezone America/New_York   # wrong zone
   sudo timedatectl set-local-rtc 0                 # RTC in local TZ: yes (left over from macOS)
   chronyc tracking                                 # "Leap status: Normal", an offset of milliseconds
   ```

   **Security updates by themselves, never a reboot by itself.** The plugin is dnf5's
   `automatic` (package `dnf5-plugin-automatic`; if `dnf` doesn't find it, `dnf search automatic`).
   Its defaults are in `/usr/share/dnf5/dnf5-plugins/automatic.conf`; the host's own settings go
   in `/etc/dnf/automatic.conf`, which need hold only what differs:
   ```bash
   sudo dnf -y install dnf5-plugin-automatic
   sudo tee /etc/dnf/automatic.conf >/dev/null <<'EOF'
   [commands]
   upgrade_type = security
   download_updates = yes
   apply_updates = yes
   reboot = never

   [emitters]
   emit_via = stdio,motd
   EOF
   sudo systemctl enable --now dnf5-automatic.timer
   ```
   - `upgrade_type = security`: only updates that carry a security advisory (`default` would
     take every update).
   - `apply_updates = yes`: install them; the default only downloads.
   - `reboot = never`: the default, written out so nobody wonders.
   - `emit_via = stdio,motd`: the report goes to the journal and to the message shown at login
     (`/etc/motd.d/dnf5-automatic`).

   Check it:
   ```bash
   systemctl list-timers dnf5-automatic.timer    # shows the next run and the unit it starts
   sudo dnf5 automatic --no-installupdates       # a run by hand that installs nothing
   journalctl -u dnf5-automatic -n 50            # after the first timed run (unit name as listed above)
   ```

   What it leaves to you:
   - **Reboots.** A new kernel, glibc or systemd takes effect only after a restart.
     `sudo dnf needs-restarting -r` says whether one is due (it exits 1 when it is). Reboot by
     hand, one host at a time, after `ops/maintenance.py start`, and once the apps have moved, at
     a quiet hour. Look monthly until phase 5's monitoring can raise it.
   - **Docker (from phase 2).** Docker's own repository is not known to carry security
     advisories, so `security` will most likely never upgrade `docker-ce`. Upgrade it by hand at
     the same sitting as a reboot: `sudo dnf upgrade 'docker-ce*' containerd.io`.
   - **Fedora releases.** Each lasts about 13 months, so plan one major upgrade a year per host,
     one host at a time, the internal one first:
     ```bash
     sudo dnf upgrade --refresh
     sudo dnf system-upgrade download --releasever=45
     sudo dnf5 offline reboot
     ```

   Done when: `timedatectl` shows the clock synchronized in the right zone, the timer is listed
   with a next run, and the run by hand ends without an error.
6. **The account and the data folder.** Done: `ai` is uid 1001 on both hosts.
   ```bash
   sudo useradd -u 1001 -m ai
   sudo mkdir -p /srv/ai && sudo chown ai:ai /srv/ai
   ```

Done when: each host answers `ssh` by name from defiant, has no desktop running, and comes back
by itself after the power test.

## Phase 2: Docker, SELinux, firewalld

Rewritten 2026-12-16 as steps, after a read-only look at `mini1` over ssh. Do the steps in this
order on one host, finish it, then do the other.

**Done on both hosts 2026-12-17** (by the user; step 6's extras, the removal of Ollama and the NAS
mount, and `mini2`'s node exporter over ssh from defiant). Checked the same day, after each host's
last reboot, with the commands under "Done when":

| Check | `mini1` (10.0.1.252/23) | `mini2` (10.0.1.253/23) |
|---|---|---|
| SELinux | Enforcing, and in `/etc/selinux/config`; no refusals since boot | the same |
| firewalld | running, zone `public`: ssh, 9100 from mini3 only, 8085 8087 8089 8092 8094 8098 from the home network | running, zone `public`: ssh, 9100 from mini3 only, 8084 8093 from the home network |
| Docker | Docker's own 29.10.2, Compose v5.8.1, `selinux` in its security options, `daemon.json` as in step 4 | the same |
| `ai` | in the `docker` group; `hello-world` runs as `ai` | the same |
| node exporter | active (the hand install, 1.8.1, as `nobody`) | active (Fedora's package, 1.13.1) |
| From defiant | only 22 answers; 9100 and 5355 do not | the same |
| Left behind | no containers, no failed units | the same |

Not tested: that mini3 reaches 9100 (nothing scrapes it until phase 5), and the app ports, which
have a rule but nothing listening yet. Different from the steps as written: on `mini2` `brian` was
not in the `docker` group and was added; `mini1`'s node exporter is still the hand install.

### What was found on `mini1` (2026-12-16)

| Thing | Found | What it means here |
|---|---|---|
| SELinux | `Disabled` in `/etc/selinux/config` (no `selinux=0` on the kernel line) | It has to be switched on with a relabel, in two stages (steps 1 and 7) |
| firewalld | Installed, not running, not enabled | Every listening port is open to the LAN today (step 5) |
| Docker | Fedora's own build, `moby-engine` 29.10.1, running; no `docker compose`; no `/etc/docker` | To be replaced by Docker's packages (step 3). `docker-ce.repo` is already in place there |
| Old containers | `searxng`, `prometheus`, `tei-reranker`, stopped 5 months ago, with their images, 3 networks and 8 volumes | Clear out if nothing in them is wanted (step 2) |
| Address | `10.0.1.252/32` on `Wired connection 2`, gateway 10.0.0.1 | The prefix should be `/23` (before you start, below) |
| Accounts | `brian` uid 1000 (in the `docker` group), `ai` uid 1001, `/srv/ai` owned by `ai` | As planned |
| node exporter | `node_exporter.service` already listening on 9100 (a hand install, 1.8.1 in `/usr/local/bin`, run as `nobody`). `mini2` had none: Fedora's `node-exporter` package (1.13.1, user `prometheus`, unit `prometheus-node-exporter.service` with the alias `node_exporter`) was installed there 2026-12-17 | Phase 5 only has to scrape it |
| Other listeners | 5355 (name lookup), 631 on loopback (printing), 33025 and 41311 (not identified) | Closed by step 5; step 6 switches off what a server doesn't need |
| Disk | btrfs, 41 GB of 1.1 TB used | Docker's `overlayfs` storage works on it as it is |

`mini2` was not looked at: it refused defiant's key for `brian`. Run the "look first" block on it
before assuming it matches.

### Before you start

1. **Add defiant's ssh key to `mini2`.** `mini1` accepts it; `mini2` does not yet
   (`ssh -o BatchMode=yes brian@10.0.1.253 true` from defiant says "Permission denied"). The key
   is `~/.ssh/id_ed25519.pub` on defiant, the one that ends `brian@defiant.blantz.net`.

   If `mini2` still takes a password over ssh, from defiant:
   ```bash
   ssh-copy-id -i ~/.ssh/id_ed25519.pub brian@10.0.1.253
   ```
   If password logins are already off there, show the key on defiant
   (`cat ~/.ssh/id_ed25519.pub`, one line) and, at `mini2`'s console or from a machine that can
   log in, as `brian`:
   ```bash
   mkdir -p ~/.ssh && chmod 700 ~/.ssh
   nano ~/.ssh/authorized_keys          # paste the line at the end, save
   chmod 600 ~/.ssh/authorized_keys
   ```
   Check from defiant; it must print `mini2`'s name without asking for anything:
   ```bash
   ssh -o BatchMode=yes brian@10.0.1.253 hostname
   ```
   Then, if not done yet, turn password logins off as in phase 1's step 1. The deploy (phase 5)
   will log in as `ai`; its key is added the same way when that phase starts.
2. **The address prefix.** `/32` means "no neighbours": the host sends everything, even to the
   machine beside it, by way of the router. It works, but it is not what the home network is
   (10.0.0.x and 10.0.1.x together are `10.0.0.0/23`). On each host, with its own address:
   ```bash
   nmcli -t -f NAME,DEVICE con show --active          # the wired connection's name
   sudo nmcli con mod "Wired connection 2" ipv4.addresses 10.0.1.252/23
   sudo nmcli con up "Wired connection 2"             # an ssh session may pause for a second
   ip -br addr show enp1s0f0                          # now 10.0.1.252/23
   ip route                                           # a line "10.0.0.0/23 dev enp1s0f0 ..."
   ```
3. **Look first** (on `mini2`, and again on `mini1` if time has passed):
   ```bash
   getenforce; grep '^SELINUX=' /etc/selinux/config; cat /proc/cmdline
   systemctl is-enabled firewalld docker; systemctl is-active firewalld docker
   rpm -qa | grep -i -e docker -e moby -e containerd -e runc -e podman | sort
   docker ps -a; docker volume ls; ls /etc/yum.repos.d/
   ```
4. **Have a screen and keyboard within reach.** Steps 1, 5 and 7 can each lock ssh out if they go
   wrong, and the fix is then typed at the console. Keep one ssh session open while you test a
   second.

### Step 1: SELinux from disabled to permissive

A system that has run with SELinux disabled has files with no labels, so it can't go straight to
enforcing: it would refuse logins. Permissive first: everything is allowed, and what enforcing
would refuse is logged.

```bash
sudo dnf -y install selinux-policy-targeted policycoreutils policycoreutils-python-utils container-selinux
sudo sed -i 's/^SELINUX=.*/SELINUX=permissive/' /etc/selinux/config
grep '^SELINUX=' /etc/selinux/config        # SELINUX=permissive
sudo fixfiles -F onboot                     # asks for every file to be labelled at the next boot
sudo reboot
```

The next boot labels every file and then restarts once more by itself. With 41 GB on an SSD expect
several minutes with no ssh; don't cut the power. Then:

```bash
getenforce                                  # Permissive
sudo ausearch -m avc -ts boot | tail -40    # what enforcing would have refused since boot
```

`<no matches>` is the good answer. Stay permissive through steps 2 to 6: anything Docker or the
firewall would be refused shows up in that log while nothing is broken yet.

### Step 2: clear out the old containers (only if nothing in them is wanted)

On `mini1` these are `searxng`, `prometheus` and `tei-reranker`, last run 5 months ago; mini3 runs
SearXNG and Prometheus now. Look, then delete. The last two commands cannot be undone: the volumes
hold the old Prometheus data and the downloaded reranker model.

```bash
docker ps -a
docker volume ls
docker rm searxng prometheus tei-reranker
docker network prune            # the three leftover networks
docker image prune -a           # every image no container uses
docker volume prune -a          # every volume no container uses
```

If `docker ps -a` answers `permission denied ... /var/run/docker.sock`, your account is not in the
`docker` group on that host (`brian` is on `mini1`; `mini2` was not looked at). Put `sudo` in front
of each `docker` command here and in step 3 instead of joining the group.

Docker's data folder, `/var/lib/docker`, stays through step 3, so whatever you keep is still there
afterwards.

### Step 3: Docker's own packages in place of Fedora's

Fedora ships Podman, and its own build of Docker (`moby-engine`), which is what `mini1` runs. The
two builds can't be installed together, which is why `dnf install docker-ce` complains until
Fedora's is removed. Decided 2026-12-16: Docker's own packages, as first planned. The cost is
that the automatic security updates don't cover them (phase 1, step 5), so Docker is upgraded by
hand.

```bash
sudo systemctl disable --now docker.service docker.socket containerd.service
sudo dnf remove 'moby-*' docker-cli docker-buildx containerd runc podman-docker
```

Read the list `dnf` shows before answering yes: it should name only those packages (packages not
installed are skipped). If it wants to take `container-selinux` or anything else with it, say no
and look again.

The repository (already there on `mini1`; `ls /etc/yum.repos.d/docker-ce.repo`), then the packages:

```bash
sudo dnf config-manager addrepo --from-repofile https://download.docker.com/linux/fedora/docker-ce.repo
sudo dnf install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

`dnf` asks to accept Docker's signing key. Accept only if the fingerprint it shows is
`060A 61C5 1B55 8A7F 742B 77AA C52F EB6B 621E 9F35` (from Docker's install page for Fedora, which
lists Fedora 44 as supported; read 2026-12-16).

```bash
sudo systemctl enable --now docker
sudo docker run --rm hello-world       # "Hello from Docker!"
docker version                         # Client and Server, both "Docker Engine - Community"
docker compose version                 # v2 or later
```

If the service won't start and `journalctl -u docker` says `failed to find iptables`:
`sudo alternatives --set iptables /usr/bin/iptables-nft`, then `sudo systemctl restart docker`.

### Step 4: Docker's settings and who may use it

```bash
sudo mkdir -p /etc/docker
sudo tee /etc/docker/daemon.json >/dev/null <<'EOF'
{
  "selinux-enabled": true,
  "log-driver": "json-file",
  "log-opts": { "max-size": "20m", "max-file": "5" },
  "live-restore": true
}
EOF
sudo systemctl restart docker
docker info --format '{{.SecurityOptions}}'     # the list must include name=selinux
sudo usermod -aG docker ai
```

- `selinux-enabled` confines each container with SELinux (off by default in Docker's packages).
  It needs step 1 done first: with SELinux disabled on the host there is nothing to confine with.
- The log options stop a chatty app filling the disk. `live-restore` keeps containers running
  while the Docker service itself restarts, as it does when its package is upgraded.
- Membership of the `docker` group is as good as root on the host. `ai` gets it because the
  deploy logs in as `ai`. `brian` is already in it on `mini1`; take that out
  (`sudo gpasswd -d brian docker`) if you'd rather type `sudo docker`.
- A new group shows only in a new login: `sudo -iu ai docker ps` must list (nothing) without an
  error.

### Step 5: the firewall

firewalld is installed but off, so nothing is filtered today. Set it up before starting it, so ssh
is never shut out, and use the plain `public` zone, which is on every Fedora and opens only ssh
and the DHCPv6 client.

```bash
sudo firewall-offline-cmd --set-default-zone=public
sudo firewall-offline-cmd --zone=public --add-service=ssh        # "already enabled" is fine
sudo systemctl enable --now firewalld
sudo systemctl restart docker          # Docker adds its own zone once firewalld is running
sudo firewall-cmd --get-default-zone   # public
sudo firewall-cmd --list-all           # services: dhcpv6-client ssh (mdns too, see below)
```

Now, **from defiant, open a second ssh session** to the host before closing the first. If it
doesn't connect, type `sudo systemctl stop firewalld` in the session you still have (or at the
console) and look at `--list-all` again.

Remove what a server doesn't offer, and add one rule per app port, for the home network only:

```bash
sudo firewall-cmd --permanent --zone=public --remove-service=mdns --remove-service=samba-client 2>/dev/null

# mini1 (the public apps): music 8085, posters 8087, word search 8089, mazes 8092, spot 8094, trivia 8098
for p in 8085 8087 8089 8092 8094 8098; do
  sudo firewall-cmd --permanent --zone=public \
    --add-rich-rule="rule family=ipv4 source address=10.0.0.0/23 port port=$p protocol=tcp accept"
done

# mini2 (the internal apps): mealie-helper 8084, bible 8093
for p in 8084 8093; do
  sudo firewall-cmd --permanent --zone=public \
    --add-rich-rule="rule family=ipv4 source address=10.0.0.0/23 port port=$p protocol=tcp accept"
done

# both hosts: the node exporter, for Prometheus on mini3 only
sudo firewall-cmd --permanent --zone=public \
  --add-rich-rule='rule family=ipv4 source address=10.0.1.248/32 port port=9100 protocol=tcp accept'

sudo firewall-cmd --reload
sudo firewall-cmd --list-all
```

Why the design is this way:

- **A port Docker publishes (`ports:` / `-p`) is opened by Docker's own rules and is not filtered
  by firewalld's zones.** A firewalld rule that seems to close it does nothing. With firewalld
  running, Docker makes a zone of its own, `docker`, for its bridge networks.
- So the apps run with host networking (`network_mode: host`): each listens on its own port on
  the host, as it does on defiant, and Docker makes no rules for such a container, so firewalld
  decides who reaches it. The ports don't clash (8084, 8085, 8087, 8089, 8092, 8093, 8094, 8098),
  and the apps see the caller's real address, which `AddressLimiter` counts by.
- `www.blantz.net`'s Apache is on the same home network, so the rules above already let it reach
  the public apps' ports; it needs none of its own.

Check from defiant, not from the host itself. Nothing listens on the app ports yet, so borrow one
for a minute. On the host:

```bash
python3 -m http.server 8092        # mini1; use 8093 on mini2. Stop it with Ctrl-C afterwards
```

and from defiant (`/usr/bin/nc`):

```bash
nc -vz -w 3 10.0.1.252 22          # succeeds
nc -vz -w 3 10.0.1.252 8092        # succeeds while the test server runs
nc -vz -w 3 10.0.1.252 5355        # must time out: no rule
nc -vz -w 3 10.0.1.252 9100        # must time out from defiant (only mini3 may)
```

Later, optional: limit what `mini1` may call (the router's :8080, Whisper's :9000, Qdrant's :6333
and nothing else on the LAN) with a firewalld policy for outgoing traffic. That is what turns
"nothing else on the host" into "can't reach anything else either".

**Dockhand (added 2026-12-17).** Each host also lets the NAS, and only the NAS, reach port 2376,
for Dockhand (which runs on the NAS and which only the user signs in to):

```bash
sudo firewall-cmd --permanent --add-rich-rule='rule family=ipv4 source address=10.0.0.254/32 port port=2376 protocol=tcp accept'
sudo firewall-cmd --reload
```

What answers there is Hawser 0.2.54, Dockhand's agent, in its standard mode (installed on both
hosts 2026-12-17): `/usr/local/bin/hawser` under systemd (`hawser.service`), settings and its token
in `/etc/hawser/config` (root only), stacks in `/srv/hawser/stacks`. It passes requests on to
Docker's socket, so whoever holds a host's token is root on that host. Each host has its own token.

```bash
mkdir -p ~/hawser-install && cd ~/hawser-install
curl -fsSL -o install.sh https://raw.githubusercontent.com/Finsys/hawser/main/scripts/install.sh
less install.sh                                   # read it before running it
HAWSER_VERSION=0.2.54 STACKS_DIR=/srv/hawser/stacks bash install.sh
sudo sed -i "s|^TOKEN=change-me-before-starting|TOKEN=$(openssl rand -base64 36 | tr -d '/+=' | cut -c1-40)|" /etc/hawser/config
```

Under SELinux enforcing the service as installed never starts (`status=226/NAMESPACE`): its unit
asks systemd to remount Docker's socket writable, which is refused (`mounton` on a
`container_var_run_t` socket, the only refusals in the audit log since boot). Connecting to a
socket needs no writable mount, so a drop-in leaves the socket out:

```bash
sudo mkdir -p /etc/systemd/system/hawser.service.d
printf '[Service]\nReadWritePaths=\nReadWritePaths=-/srv/hawser/stacks\n' | sudo tee /etc/systemd/system/hawser.service.d/10-selinux.conf
sudo systemctl daemon-reload
sudo systemctl enable --now hawser
```

Checked on each host: a request with no token or a wrong one gets 401, the right one gets Docker's
version; from defiant port 2376 does not answer. In Dockhand: Settings, Environments, "Hawser -
Standard", the host's address, port 2376, and the token from `sudo grep '^TOKEN=' /etc/hawser/config`.
The connection from Dockhand itself works (confirmed 2026-12-19). The token crosses the home network in plain HTTP;
`TLS_CERT` and `TLS_KEY` in the config would encrypt it. Hawser is not covered by the automatic
updates: upgrade it by running the installer again with a newer `HAWSER_VERSION`.

When reading the audit log over ssh or in a script, give `ausearch` the option `--input-logs`:
without a terminal it reads its standard input instead of the logs and reports `<no matches>`.

### Step 6: switch off what a server doesn't need (optional)

Left over from the desktop install on `mini1`: printing, network discovery, Bluetooth, the modem
manager. The firewall already hides them; this frees a little memory and shortens the list of
things that can go wrong.

```bash
sudo systemctl disable --now cups.service cups.socket cups.path avahi-daemon.service avahi-daemon.socket bluetooth.service ModemManager.service
sudo ss -tlnp                      # what still listens, and which program
```

Use that last command to put names to ports 33025 and 41311 on `mini1`.

Found on `mini2` (2026-12-17, read-only over ssh), beyond the list above:

- **Ollama** (`ollama.service`, installed by its own script, not an rpm) listens on every address,
  port 11434, with two models from six months ago. Nothing in `cluster.properties` uses it.
- **Crash reporting** (`abrtd` and three `abrt-*` watchers), **virtual machine sockets**
  (`virt*.socket`, about 30), **iSCSI**, **smart cards** (`pcscd.socket`), GNOME's remote desktop:
  desktop leftovers. The guest tools (`vboxservice`, `vmtoolsd`, `qemu-guest-agent`) are enabled
  but never start on real hardware.
- **Port 5355** is `systemd-resolved` answering LLMNR name lookups; `LLMNR=no` closes it.
- **Two high ports with no program** (40835 and 33609 there) belong to the kernel's NFS lock
  manager, there because `/mnt/ai-models` is mounted from the NAS (`/etc/fstab`). They change at
  every boot and go when the mount goes. `mini1`'s 33025 and 41311 are probably the same thing.

```bash
sudo systemctl disable --now ollama.service
sudo systemctl disable --now abrtd.service abrt-journal-core.service abrt-oops.service abrt-xorg.service abrt-vmcore.service
sudo systemctl disable --now $(systemctl list-unit-files 'virt*' --state=enabled --no-legend | awk '{print $1}')
sudo systemctl disable --now iscsid.socket iscsiuio.socket iscsi-onboot.service iscsi-starter.service pcscd.socket gnome-remote-desktop.service
sudo systemctl disable vboxservice.service vmtoolsd.service vgauthd.service qemu-guest-agent.service
sudo mkdir -p /etc/systemd/resolved.conf.d
printf '[Resolve]\nLLMNR=no\nMulticastDNS=no\n' | sudo tee /etc/systemd/resolved.conf.d/no-llmnr.conf
sudo systemctl restart systemd-resolved
```

Done on `mini2` 2026-12-17, and Ollama and the NAS mount removed altogether: the `/etc/fstab` line
(the old file is `/etc/fstab.before-ai-models`), `/mnt/ai-models`, the unit, `/usr/local/bin/ollama`,
`/usr/local/lib/ollama` (3.5 GB), `/usr/share/ollama` and the `ollama` account. Its models were a
link into the NAS share and are still on the NAS (`/volume1/ai-models/ollama`). What listens there
now: ssh on 22 and the resolver on loopback 53, nothing else.

The same on `mini1` the same day (its Ollama was installed but already stopped; its two unnamed
ports were the NFS lock manager too). What listens there now: ssh on 22, the node exporter on 9100
and the resolver on loopback 53.

### Step 7: SELinux to enforcing

After steps 2 to 6 have run in permissive:

```bash
sudo ausearch -m avc -ts boot | tail -40
```

Read what is there. A refusal for `sshd`, `dockerd`, `containerd` or `node_exporter` has to be
understood first (a program installed outside the usual folders, such as a node exporter run from
a home folder, is the likely one; `sudo restorecon -Rv <its folder>` or moving it to
`/usr/local/bin` usually settles it). With nothing worrying left:

```bash
sudo setenforce 1                  # enforcing now, until the next boot
getenforce                         # Enforcing
```

From defiant, open a new ssh session, run `sudo docker run --rm hello-world`, and check
`systemctl is-active node_exporter docker firewalld`. If ssh is refused, `sudo setenforce 0` in the
session you kept puts it back. When all of that works, make it permanent and prove it over a boot:

```bash
sudo sed -i 's/^SELINUX=.*/SELINUX=enforcing/' /etc/selinux/config
sudo reboot
```

### SELinux rules for later phases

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
  SELinux. Look, don't switch it off: `sudo ausearch -m avc -ts recent`.

### Done when

On each host, after its last reboot:

```bash
getenforce                                        # Enforcing
sudo firewall-cmd --state                         # running
docker info --format '{{.SecurityOptions}}'       # includes name=selinux
sudo -iu ai docker run --rm hello-world           # "Hello from Docker!"
docker compose version
```

and from defiant only ssh and the ports with a rule answer.

## Phase 3: the registry

Forgejo's package registry is also a container registry; the `ai` org already uses it for Maven.

**Done 2026-12-17.** What was found and set up:

- The registry was already on, and `ROOT_URL` matches: `https://synology.blantz.net:3443/v2/`
  answers 401 and points clients at `https://synology.blantz.net:3443/v2/token`. Both Minis reach it
  with the certificate trusted.
- One read-only token for both hosts, of the Forgejo user `brian` (`minis-pull` was the name
  suggested), permission package: Read and nothing else. `ai` is logged in with it on `mini1` and `mini2`
  (`/home/ai/.docker/config.json`, mode 600, stored unencrypted as Docker does).
- Checked on each host with the stored login: the org's packages list answers 200, the registry
  accepts it, `/api/v1/user` and the org's repos answer 403, starting an upload answers 401, and
  `docker pull` of an image that doesn't exist says "not found", not "unauthorized".
- CI's token: `forgejoMavenToken` in `~/.gradle/gradle.properties` (user `brian`) already
  publishes the Maven snapshots, and phase 4 reuses it. Checked 2026-12-17 from defiant: the
  registry accepts it and lets it start an upload (202; the probe upload was cancelled), and it
  has no reach beyond packages (`/api/v1/user` and the org's repos answer 403). No image has been
  pushed with it yet.
- The cleanup rule (Container, keep the most recent 5) is set in the org's Settings, Packages (by
  the user, 2026-12-17); it can't be read through the API, so it was not checked from here. Use its Preview once
  phase 4 has pushed a few images: it must list only old image tags, never a Maven package.

As planned:

- Address: `synology.blantz.net:3443` (HTTPS with a Let's Encrypt certificate, so Docker and Jib
  trust it as it is; the plain-HTTP port 3000 would need `insecure-registries` on every client).
- Image names: `synology.blantz.net:3443/ai/<app>:<tag>`. Images belong to the org, private like
  its repos.
- Two tokens for a Forgejo user of the `ai` org: one with `write:package` for CI (on defiant, in
  `~/.gradle/gradle.properties` beside the Maven one, never in git), one with `read:package` on
  each host:
  ```bash
  docker login synology.blantz.net:3443        # as ai, on mini1 and mini2
  ```
- Check Forgejo's `ROOT_URL` matches the address clients use; a mismatch shows as a login that
  works and a push that fails.
- Cleanup rules for the org's container packages (Forgejo: the org's Settings, Packages): keep
  the newest 5 tags per image, remove untagged layers. Without them the NAS fills with old layers.
- Pushes write to the NAS's disks. Images of 200-300 MB are small next to what stalled it, but
  don't push all ten at once.
- GitHub's mirrors carry git only: images stay on Forgejo.

## Phase 4: building the images

**Done 2026-12-17.** What was built, and where it differs from the list below:

- `net.blantz.app-conventions` applies Jib 3.5.6 (build-logic's README, "Container image"): base image
  `eclipse-temurin:27-jre-resolute` by digest, both platforms, uid 1001, the `appInfo` files in the
  image, login with the Maven token. An app's heap ceiling is `containerJvmFlags` in its
  `build.gradle`, the same as in its `run.sh`.
- Jib 3.5.6 can't read Java 27 class files, so the plugin names the main class itself (the class
  with `@SpringBootApplication`). A build from a work tree with uncommitted changes is tagged only
  `<commit>-dirty`, never `latest`.
- `ai/java-media` (`ops/containers/java-media/`: the same Java runtime plus Ubuntu's ffmpeg 8,
  which reads HEIC) is built on `mini1` and pushed with CI's token by `build.sh`, since the Minis'
  own login only pulls. It exists for `linux/amd64` only, so music-maker sets
  `containerPlatforms = ['amd64']`. No yt-dlp in it yet: that is mealie-helper's, phase 7.
- CI: after a green check on `master`, `ops/ci/ci-check.sh` runs the app's `jib`
  (`image pushed` in `results.log`). A push that changes no build input is not checked, so it gets
  no image; `container-deploy.sh` builds a missing one.
- `ops/smoke.sh <app> <host>` asks another host.
- Pilot (maze-maker, by hand, then through CI): started in 3.6 s, confined as `container_t`, no
  SELinux refusals. The image is 539 MB unpacked on the host (the base is most of it, shared by
  every app); music-maker's, on `java-media`, about 1.1 GB.
- **Fonts** (settled the same day, see "Fonts" in phase 6). The base image has only the DejaVu fonts.
  poster-maker letters in Impact, Georgia, Futura, American Typewriter, Baskerville, Chalkboard SE,
  Didot, Helvetica Neue and Courier New, and music-maker's lyrics pictures in Baskerville: all
  macOS fonts, none in the apps. In a container each falls back to DejaVu Sans, so the words are
  there but plain. Java asks for a font by its exact family name, so installing lookalikes in the
  image changes nothing without a change in the apps. See "Fonts" in phase 6.

- **Jib in build-logic.** `net.blantz.app-conventions` applies `com.google.cloud.tools.jib`, so every
  app gets `./gradlew jib` with no Dockerfile and no Docker on defiant:
  - base image: a Java 27 runtime (Temurin or Corretto), pinned by digest;
  - platforms `linux/amd64` and `linux/arm64`;
  - tags: the commit's short id, and `latest`;
  - the container runs as uid 1001 (the hosts' `ai`), not root; the `appInfo` commit and build time stay in the jar.
- **Two apps need more than Java.** music-maker calls `ffmpeg`/`ffprobe`; mealie-helper calls
  `ffmpeg` and `yt-dlp`. A small base image `ai/java-media` (the Java runtime plus those tools;
  its Dockerfile in `cluster-build/ops/containers/java-media/`) is built on a Mini, which has
  Docker, and pushed; Jib uses it for those two. yt-dlp ages fast: rebuild that base monthly.
- **CI.** After a green check on `master`, the workflow runs `jib` for that app (as it publishes a
  library's snapshot today). A pull request never pushes an image.
- **Pilot: maze-maker.** It calls nothing and keeps nothing. Build it, push it, and on `mini1`:
  ```bash
  docker run --rm --network host synology.blantz.net:3443/ai/maze-maker:latest
  ```
  then `ops/smoke.sh` against `mini1`.

Done when: maze-maker's image is in the registry after a push to master and answers on `mini1`.

## Phase 5: running, deploying, watching, backing up

### What a container is given

- **One stack per app** (decided 2026-12-17; it was one compose file per host):
  `cluster-build/ops/containers/<host>/<app>/compose.yml`, a single service, with what every app
  has in common taken from one shared file (`ops/containers/base.yml`, by `extends`): the image at
  a pinned tag (from a `.env` beside the compose file), `network_mode: host`,
  `restart: unless-stopped`, read-only with a `/tmp` of its own, no capabilities, a memory limit,
  and its mounts. On the host the files are in `/srv/ai/stacks/<app>/`, put there by the deploy.
  - Why per app: a deploy or a rollback touches one app and one `.env`, a bad edit can't restart
    the others, and nothing ties the apps together (host networking, no shared volumes).
  - Git is the source and `container-deploy.sh` is the only thing that deploys. Dockhand (on the
    NAS, through Hawser, phase 2) is where to look: each app shows as its own stack, with its logs
    and a restart button. Stacks are not created or edited in Dockhand, so a deploy keeps its health
    check, smoke test and rollback, and doesn't need the NAS.
  - To see in the pilot: that Dockhand shows a stack started by `docker compose` on the host and
    can restart it. If that doesn't work out, the fallback is a manual step that copies an app's
    compose file from git into Dockhand.
- `/srv/ai/cluster/cluster.properties` (read-only), copied by the deploy as `Ai-router/deploy.sh`
  does for defiant; the app is pointed at it with `cluster.config`.
- `/srv/ai/secrets/` (read-only, mode 600 files), holding **only what that host's apps need**,
  pointed at with `cluster.secrets`: `mini1` gets a Qdrant key for word-search, `mini2` one for
  bible and `mealie.token`. Use Qdrant's read-only key for both (they only search), so the key on
  the public host can't change a collection. That needs `read_only_api_key` set on the NAS.
- `/srv/ai/<app>/` for what the app keeps: music-maker's `songs`, `shows`, `makers`;
  poster-maker's `posters`, `makers`; spot-the-difference's `puzzles`. Each app's storage
  properties are set to the mounted path.

### Deploying

`ops/container-deploy.sh <service>` (the counterpart of `activate.sh`): check-all and the mutation
gate as today, build and push the image, then over ssh copy the app's compose file to
`/srv/ai/stacks/<app>/`, write the new tag into its `.env`, `docker compose pull` and `up -d` in
that folder, wait for health, and run `ops/smoke.sh <service>`. A failed
smoke test writes the previous tag back and restarts; `--rollback` and `--list` work on tags as
they do on jars now. `cluster.<app>.url` in `config/cluster.properties` says where each app lives,
so smoke tests, the router's dashboard (`/api/versions`) and Prometheus follow one edit.

### Watching

- The real Linux `node_exporter` on each host (no textfile workaround), scraped by mini3.
- Alloy on each host sending the containers' logs to Loki (`loki.source.docker`), with the same
  `service` label the alert diagnosis looks up.
- `ops/monitoring/gen-prometheus.py` reads the apps' new addresses; the dashboards and the
  "Service down" rule get the new hosts; `ops/maintenance.py` learns their names.
- git-agent's diagnosis prompt gets a line: on `mini1` and `mini2` the services are Docker
  containers (`docker logs <service>`).

### Backing up

On defiant, `~/ai-env/<app>` is in Time Machine. On the Minis nothing is, so this is new work, not
a detail: a nightly job copies `/srv/ai` (songs, slideshows, posters, puzzles, makers' keys) to the
NAS, small files only, and the backup-coverage issue (cluster-build#45) lists it.

### What was built (2026-12-17)

- `ops/containers/` (its README): `base.yml`, `mini1/<app>/compose.yml` for the six public apps,
  `hosts`, and `ops/container-deploy.sh`, tested with a deploy, a `--rollback` and a `--list` of
  maze-maker. The tags deployed are kept in `/srv/ai/stacks/<app>/tags` (newest 5).
- The settings reach an app as `CLUSTER_CONFIG` and `CLUSTER_SECRETS` in its environment. What
  differs from defiant (the storage folders, `ffmpeg` by name) is a command line argument in the
  app's stack. The Minis' names are in `cluster.web.hosts`, or every request would get 421.
- Secrets are per app, `/srv/ai/secrets/<app>/`, owned by `ai` (the user the app runs as), mode
  600. `mini1` has word-search's Qdrant key: the **read-only** one since 2026-12-17
  (`QDRANT__SERVICE__READ_ONLY_API_KEY` in the NAS's Qdrant stack; defiant's copy is
  `~/.config/ai-secrets/qdrant.read-only-api-key`). Checked: it lists, scrolls and facets, and
  gets 403 on a delete and on a snapshot. bible on `mini2` takes the same key (phase 7).
  trivia-quiz needs none.
- defiant reaches the hosts as `ai` over ssh with its own key (`/home/ai/.ssh/authorized_keys`);
  `ai` has no sudo.
- Dockhand: each app shows as a stack and can be restarted there (confirmed by the owner,
  2026-12-19, both hosts).
- Watching: mini3 scrapes both hosts' node exporters and probes the six containers
  (`probe.<app>-mini1` in `targets.properties`, until each app's cutover); `maintenance.py` takes
  `mini1` and `mini2`. Logs go to Loki through Alloy as a container of its own
  (`ops/monitoring/alloy/container/`, on both hosts since 2026-12-18), with
  `host` and `service` labels like defiant's. Fedora has no Alloy package, and reading Docker's
  socket means SELinux confinement is off for that one container; it listens on nothing.
  git-agent's diagnosis prompt names the hosts (in effect from git-agent's next deploy).
- Backing up: the NAS mount is gone from the Minis (phase 2), so defiant pulls instead:
  `ops/containers/backup/` (login agent `net.blantz.container-backup`, 03:10) mirrors each host's
  `/srv/ai`, without the secrets, to `~/ai-env/container-backup/<host>/`, which Time Machine keeps.
  Grafana's "Container host backup old" rule fires when a host's newest good copy is over 36
  hours old (`container_backup_last_timestamp_seconds{host,outcome}`; `ops/monitoring/grafana/alerts.py`).
- Memory, measured idle: about 255 to 290 MB per app, 1.6 GB for the six of 16 GB. The limits in
  the stacks are ceilings (512 MB to 3 GB), not yet measured under work.

## Phase 6: the public apps move to `mini1`

**Cut over 2026-12-17: all six are served from `mini1`.** How it went:

- Each was deployed with `container-deploy.sh` and passed its smoke test from defiant. Also
  checked: no warnings in any log, no SELinux refusals, a wrong `Host` gets 421 and
  `www.blantz.net` is answered, the lists of songs, slideshows, posters and puzzles match
  defiant's, word-search draws a puzzle from Qdrant, `ffmpeg` runs in music-maker's container and
  its upload folder is writable, and a chat through the router from `mini1` is answered (the
  router's art, music and chat endpoints check no caller address).
- Not tried on `mini1`: making a song, a slideshow, a poster or a puzzle. Each takes the Studio's
  painter or music server for minutes and would leave a creation only the copy has.
- The data on `mini1` is a copy of defiant's from that day (`ops/containers/sync-data.sh`), and is
  thrown away by the next copy.
- **spot-the-difference is cut over (2026-12-17).** `www.blantz.net/spot` reaches `mini1` (three
  public requests counted on the container, none on defiant), a public visitor may not make a
  puzzle, the daily painting is on there, `cluster.spot-the-difference.url` names `mini1`, and
  Prometheus probes and scrapes it by that line. Its last copy from defiant was made just before;
  `sync-data.sh` now refuses it.
- **maze-maker, trivia-quiz and word-search are cut over too (2026-12-17)**, checked the same
  way (`/mazes`, `/trivia`, `/wordsearch`), with their `cluster.<app>.url` and monitoring switched.
  They keep nothing, so there was nothing to copy.
- **music-maker and poster-maker are cut over (2026-12-17, 14:15)**: a last copy of their data
  at 14:10 with nothing being made on defiant, then Apache, then `/music` and `/posters` counted on
  `mini1`; the lists on both hosts were still the same afterwards, so nothing was lost between.
  Their originals on defiant are stopped and disabled too.
- `/demo/music/` and `/demo/posters/` answered 404: the demo addresses of `ops/apache/demo.conf`
  had never been put on the server. They are in since 2026-12-17 and reach `mini1`: making is
  open there and closed on the plain paths, a forged `X-Demo` on a plain path is ignored, and the
  apps' `/actuator` pages answer 403 from outside on all eight paths. Not tried from outside:
  making something through a demo address (the proof of work, the day's budget counting down).
- The four originals on defiant are stopped and disabled (2026-12-17, by hand: `launchctl
  bootout` and `disable` take sudo's password). Their plists and `~/ai-env/<app>` folders stay
  for a week (step 6).

### The cutover (yours to start: Apache)

For one app, or all six in one sitting:

1. `ops/containers/sync-data.sh [app]` once more, so `mini1` has what was made since.
2. Apache on `www.blantz.net`: the app's `ProxyPass` target from `defiant.blantz.net:<port>` (or
   `10.0.0.247`) to `10.0.1.252:<port>`. Same ports, same paths, same headers (`X-Forwarded-For`,
   and `X-Demo` on `/demo/...`). `mini1`'s firewall already lets `10.0.0.0/23` reach the six ports.
3. In `config/cluster.properties`, `cluster.<app>.url=http://10.0.1.252:<port>`, and delete the
   app's `probe.<app>-mini1` line in `ops/monitoring/targets.properties`; then
   `ops/monitoring/gen-prometheus.py` and `ops/monitoring/install.sh`. The router's dashboard
   follows on the router's next deploy.
4. (spot-the-difference's daily painting was a step here; done.)
5. Stop the original: `sudo launchctl bootout system/net.blantz.<app>`. From here
   `sync-data.sh` refuses that app, and its deploy is `ops/container-deploy.sh <app>`, not
   `<app>/deploy.sh`.
6. A week later: the plist, `~/ai-env/<app>`, the app's lines in `defiant.alloy`, `activate.sh`
   and `deploy-all.sh`, and the docs listed at the end.

**The owner is still defiant (and the iPad).** An app treats a request as the owner's (may rename
or delete anything, no limits; for spot-the-difference, may make a puzzle by hand) when it has no
`X-Forwarded-For` and comes from the machine the app runs on, or from an address in
`cluster.web.trusted` (cluster-build#69). On `mini1` the machine itself is the Mini, so defiant's
address is in that list since 2026-12-17. Checked on spot-the-difference: defiant may make a
puzzle, `mini2` and a request with `X-Forwarded-For` may not.

### Fonts (done 2026-12-17: defiant's own files)

poster-maker and music-maker letter in macOS fonts that no image has. `ops/containers/fonts.sh`
copies those fifteen files from defiant to `/srv/ai/fonts` on `mini1`, and the two stacks mount the
folder read-only at `/usr/share/fonts/mac`. They are never in git, an image or the backup. A
lyrics heart drawn on `mini1` now matches defiant's. One difference was left: Baskerville has no
little heart, which macOS borrows from another font and Linux draws as a box, so music-maker now
draws a text its face can't set in Java's serif. Rerun `fonts.sh` and deploy the two apps when an
app names a new font.

What the plan said before the move:

One app at a time, maze-maker, trivia-quiz and word-search first (they keep nothing; trivia-quiz's
questions are files in its jar, and playing calls no other service, so it needs no secret), then
spot-the-difference, poster-maker, music-maker. For each:

1. Deploy it on `mini1` beside the running one and smoke-test it there.
2. For an app with data: stop the one on defiant, `rsync -a` its `~/ai-env/<app>` folders to
   `/srv/ai/<app>` on `mini1`, start the container. (Its makers' keys travel with the data, so
   people keep their songs and posters.)
3. Change `cluster.<app>.url`, and Apache's proxy target for its path on `www.blantz.net`
   (`/music/`, `/posters/`, `/spot/`, `/wordsearch/`, `/mazes/`, `/trivia/`). That server is yours; it must
   keep adding `X-Forwarded-For`, which is how the apps tell a visitor from the home network.
4. Check from outside and from the LAN, including one thing only a maker may do.
5. Remove the launchd daemon on defiant and its `~/ai-env/<app>` after a week.

These apps call the router (`/v1/images/art`, `/v1/audio/music`, chat) and Whisper over the LAN,
which works from any host. Check before the move that none of the router endpoints they use
answers defiant only (`/api/code/search` does; the apps don't use it).

## Phase 7: the reranker opens to `mini2`, then bible and mealie-helper move

bible gets a question's vector from the reranker's `/embed`, and the reranker listened on
defiant's loopback only (reranker#1 closed it because it has no authentication). Moving bible off
defiant means opening that, on purpose and narrowly. mealie-helper doesn't call the reranker; it
moves in the same phase because both are `mini2`'s first apps.

**Done 2026-12-18**, all ten steps: the key, the LAN listener, the `pf` rule and its boot daemon
(`ops/pf/`; it is an `/etc/pf.blantz.conf` loaded by `net.blantz.pf`, not an anchor), bible's key,
the `mini2` secrets and Alloy, the `ai/java-ytdlp` image, both apps deployed with
`container-deploy.sh`, Apache pointed at `10.0.1.253:8093`, the originals stopped, the router
redeployed (its `/mealie` redirect follows `cluster.mealie-helper.url`) and Prometheus and Alloy
reinstalled. Not tried yet: a real recipe import from a video, a website and a description on
`mini2`. What follows is the plan as it was written; the notes under it say what differed.

What differed: yt-dlp's stand-alone build unpacks itself into `/tmp`, which Docker mounts
without permission to run programs, so mealie-helper's stack sets `TMPDIR` to `/data/tmp`. The
reranker's first deploy failed its own smoke test, which expected defiant's LAN address to answer
without the key; only loopback is exempt, so the test now expects 401 without and 200 with it.

1. **A key in the reranker (reranker#4, done in code).** A request from this machine (loopback:
   the router) needs nothing; one from another machine needs `Authorization: Bearer <key>`, the
   key being the first line of `--api-key-file`. No key file, or an unreadable one, refuses every
   other machine. 100% line and branch coverage. *Owner's:* make the key,
   `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'` into
   `~/.config/ai-secrets/reranker.api-key` (mode 600) on defiant.
2. **Listen on the LAN (done in the plist).** `--host 0.0.0.0` and `--api-key-file` in
   `net.blantz.reranker.plist`; `reranker/deploy.sh`'s smoke test expects the LAN address to
   answer. **Deploy order matters: the key file before the deploy, and the `pf` rule (step 3)
   straight after.** Between the two the port is open to every machine on the LAN, with only the
   key in the way.
3. **Only `mini2` may connect (owner's, sudo).** A `pf` rule on defiant passing port 8090 from
   `10.0.1.253` and blocking it from every other address; the key is the second lock, the rule the
   first. The rule must survive a reboot: put it in an anchor file (`/etc/pf.anchors/com.lantz`),
   load it from a launchd daemon that runs `pfctl -a com.lantz -f ...` at boot and `pfctl -E`
   (macOS has no persistent `pf.conf` change that survives an update, so the daemon is the part
   that lasts), and check it after the next restart. The exact rule and the daemon go in
   `reranker/README.md` when they are written and tried.
4. **bible sends the key (done in code).** `bible.embed-key=${reranker.api-key:}` (the file
   `reranker.api-key` in its secrets folder); on defiant there is none and none is needed. The
   router keeps `localhost`. `cluster.reranker.lan-url` (defiant's address, in
   `config/cluster.properties`) is the address for callers off defiant: bible's stack on `mini2`
   passes `--bible.embed-url=${cluster.reranker.lan-url}/embed`.
5. **Check from `mini2`:** `/embed` answers with the key (200), refuses without (401); from
   `mini1` it doesn't connect at all (the commands are in `reranker/README.md`).
6. **`mini2` is made ready** (done 2026-12-18): `/srv/ai/secrets/bible/` with `qdrant.api-key` (the
   read-only one) and `reranker.api-key`, `/srv/ai/secrets/mealie-helper/` with `mealie.token`
   (as in `ops/containers/README.md`, by hand, never by a script); Alloy on `mini2` so its
   containers' logs reach Loki (`ops/monitoring/alloy/container/install.sh mini2`); a look at
   `mini2` in Dockhand.
7. **mealie-helper's image.** It runs `yt-dlp` and `ffmpeg` as programs, and its settings name
   Homebrew paths on defiant. `ops/containers/java-ytdlp/build.sh` builds `ai/java-ytdlp`
   (`ai/java-media` plus yt-dlp's stand-alone build) on a host and pushes it; the digest it prints
   goes in `mealie-helper/build.gradle` as `containerBaseImage` (with `containerPlatforms =
   ['amd64']`), and the stack points both tools at the image's paths. Not yet tried: a video
   import from the image (newer yt-dlp may want a JavaScript runtime for some sites, YouTube
   among them; find out with a real link before cutover).
8. **Move bible**, as in phase 6 (no data to copy): deploy with `ops/container-deploy.sh bible`
   (smoke test from defiant), then **Apache** (owner's): `/bible/` and `/verse/` proxy to
   `10.0.1.253:8093`, same headers, with the front door's rules for them already in
   `ops/apache/demo.conf`; then `cluster.bible.url` in `config/cluster.properties`,
   `gen-prometheus.py` and `install.sh`, then stop the original (`sudo launchctl bootout`,
   `disable`).
9. **Then mealie-helper**, the same way: `container-deploy.sh mealie-helper`; `cluster.mealie-helper.url`
   (the router's `/mealie` redirect and Spock's link follow it); no Apache path, it is not public.
   Try one recipe from a website, one from a video, and one from a description.
10. Owner is `mini2` itself after the move; defiant's address is already in `cluster.web.trusted`.
    A week later: the clean-up on defiant as for phase 6 step 6.

The alternative, if this feels like too much for one app: leave bible on defiant. It is small.

A slow embed makes bible's search slow: the reranker shares the GPU with the models, as now. No
change there.

## Phase 8: monitoring moves to `mini2`

**Decided 2026-12-31: Prometheus stays on mini3.** Only the second move below is done, and it
stands alone: Prometheus is just a data source for Grafana and a prober of the stack's health
pages, so moving Grafana, Loki and Tempo changes four addresses in it, not its place. The first
section is kept as the plan for moving Prometheus later; its steps are not started.

### Prometheus, from mini3 (not moving for now; decided 2026-12-17, then undecided 2026-12-31)

Prometheus and the blackbox exporter are already containers on mini3
(`ops/monitoring/compose.yml`, config in `/opt/prometheus`). On `mini2` they become a stack like
the apps': `ops/containers/mini2/prometheus/compose.yml`, config and rules in
`/srv/ai/prometheus` (labelled mounts), data in a folder there so the nightly backup can leave it
out by name.

**Not started (looked at 2026-12-17). mini3's stack can't be copied over as it is:**

- `prometheus.yml` is mode 600, since it holds Qdrant's key, and Prometheus runs as `nobody`. That
  works on mini3 only because Docker on a Mac ignores who owns a file; on Linux it would not start.
  On `mini2`: run it as `ai` (uid 1001, as the apps are) with the file owned by `ai`, mode 600.
- The bind mounts have no SELinux labels (`:Z`), so a confined container can't open them.
- It publishes 9090 and 9115, and Docker's published ports go around firewalld (phase 2). Prometheus
  has no login and `--web.enable-lifecycle` lets anyone who reaches it reload it. Use host
  networking, as the apps do, with blackbox on loopback only (`--web.listen-address=127.0.0.1:9115`),
  which also means the `blackbox:9115` address in `gen-prometheus.py` becomes `127.0.0.1:9115`.
- The paths are `/opt/prometheus`; on the Minis everything is under `/srv/ai`.
- mini3 runs `prom/prometheus:latest`, not the `v3.16.0` the compose file names. Pin one image, by
  digest, in the new stack.
- The data volume on mini3 is 2.7 GB (step 4). The rules folder is empty: the alerts are Grafana's.
- `mini2` has 14 GB of memory free and runs no container yet.

1. Silence alerts first (`ops/maintenance.py start 1h all`).
2. **Firewalls, before anything is switched.** The Minis' node exporters let only mini3 in today, so
   each needs `10.0.1.253` as well, and loses mini3 once the move has held:
   - `mini1`, `mini2`: the firewalld rich rule for 9100 (phase 2, step 5), which names only
     `10.0.1.248` on both today (read 2026-12-17). `mini2` scrapes its own exporter over its LAN
     address, so that rule names its own address.
   - the Macs (defiant, both Studios, mini3, shuttle): `ops/monitoring/node/install.sh` sets no
     limit on 9100, so nothing changes unless a Mac's own firewall was turned on by hand.
   - `mini1`'s app ports are open to the home network already, so the probes get through.
3. Bring the stack up on `mini2` beside the one on mini3, with the same `prometheus.yml` (it holds
   Qdrant's key: mode 600, never in git), and compare the two targets pages. The health checks of
   mini3's own services (ingest-watcher, SearXNG) now cross the LAN, which they could not while
   Prometheus sat beside them.
4. The 30 days of history: copy mini3's `prometheus_data` volume over while both are stopped, or
   start empty and keep mini3's readable for a month. Copying is a few GB and keeps the
   dashboards' longer ranges; decide on the day.
5. Switch what reads it, in one change: `cluster.prometheus.url` in `config/cluster.properties`
   (git-agent's alert diagnosis reads it), Grafana's Prometheus data source
   (`ops/monitoring/grafana/install.sh`), and `ops/monitoring/install.sh` (`MONITORING_HOST`,
   `PROMETHEUS_URL`, the `/opt/prometheus` paths, `docker exec` as `ai`). In
   `gen-prometheus.py` the `host: "mini3"` label of Prometheus's and blackbox's own jobs becomes
   `mini2`, and the "mini3 can't reach it" note on loopback-only services is reworded.
6. Stop the stack on mini3, and take `9090` and `9115` out of anything that allowed them there.
   `mini2`'s firewall opens 9090 to the NAS (Grafana) and defiant (git-agent, the install
   script) only; 9115 to nobody.

Done when: every target is up from `mini2`, Grafana's dashboards and alert rules read it, an
alert fired on purpose reaches the mail and git-agent, and mini3 runs no Prometheus.

What it costs: mini3 becomes a host that only ingests and searches. `mini2` holds more of the
watching, which matters for the next step.

### Grafana, Loki and Tempo, from the NAS

Grafana, Loki and Tempo are containers of the Dockhand stack `synology-dashboard` on the NAS (the
stack also holds an older Prometheus with node, SNMP and cAdvisor exporters that nothing in git
reads; mini3's Prometheus is the one in use). They become one stack on `mini2`,
`ops/containers/mini2/monitoring/compose.yml`, deployed from Dockhand by the owner's choice (a
stack `monitoring` in the mini2 environment, the file pasted in; git holds the copy): host
networking, run as `ai` (1001:1001), read-only root,
`:Z` mounts, Grafana pinned to 13.4.1 (it was `latest`), no Grafana plugins installed (no
dashboard here uses one). Written 2026-12-31 and running on `mini2` the same day (step 4 done). `ops/monitoring/mini2/prepare.sh` makes the folders and puts the
Loki and Tempo configs on the host; it starts nothing, and Docker would otherwise create a
missing mount folder owned by root.

What is not the same as on the NAS:

- Grafana reaches Loki and Tempo on `127.0.0.1` (`LOKI_URL`, `TEMPO_URL` for `datasources.py`).
- Port 3340 is Grafana's own (the NAS mapped 3340 to 3000). Its address becomes
  `http://mini2.blantz.net:3340/` (`GF_SERVER_ROOT_URL`: the links in alert mails and issues).
- The mail account's user, from address and password are three files under
  `/srv/ai/secrets/grafana/` (`smtp-user`, `smtp-from`, `smtp-password`, mode 600, made by hand);
  the NAS had them in the stack file and in Grafana's data folder.
- Loki and Tempo also bind their gRPC and ring ports on every address; firewalld keeps them closed.
- The nightly pull of `/srv/ai` leaves out `/loki/data/` and `/tempo/data/`.

**Steps** (each says whose it is; nothing is done yet):

1. **The secrets** (owner's): the three files above on `mini2`, from `~/ai-env/router/smtp.properties`.
2. **The firewall** (owner's, sudo on `mini2`): `firewall-cmd --permanent --add-rich-rule` for
   3340, 3100 and 4318 from `10.0.0.0/23` (the home network; mini1's app ports use the same
   source), then `--reload`. 3200 and the gRPC ports stay closed.
3. **Silence alerts** (`ops/maintenance.py start 1h all`), then **the data**: stop `Grafana`, `Loki`
   and `Tempo` in Dockhand, and copy `/volume1/docker/grafana/{data,loki/data,tempo/data}` to
   `/srv/ai/{grafana,loki,tempo}/data` on `mini2` with `rsync -a --no-owner --no-group` (the files are
   the NAS user's; this makes them `ai`'s). Copying Grafana's data keeps its database: the
   service-account token in `~/.config/grafana/token`, the admin login and the alert state still
   work. Loki's 30 days and Tempo's 14 are the larger part; starting them empty loses only history.
   `smtp-password` in Grafana's data folder is not needed any more (step 1 has it).
4. **Install and look** (`ops/monitoring/mini2/prepare.sh` first, then deploy the stack in
   Dockhand). Check each answers (`curl` 127.0.0.1 on `mini2`: 3340 `/api/health`, 3100 `/ready`,
   3200 `/ready`). Then, before anything reads it: Grafana at `http://10.0.1.253:3340/` with the same
   login, the dashboards, Explore on Loki with `{host="defiant"}` and the old logs, a trace in
   Tempo. The alert rules are Grafana's: the copied database has them, and the NAS Grafana is
   stopped, so only one evaluates.
5. **Point at it, in one change** (`config/cluster.properties`, on the day): `cluster.grafana.url`,
   `cluster.loki.url`, `cluster.tempo.url` and
   `management.opentelemetry.tracing.export.otlp.endpoint` (to `10.0.1.253` and its ports);
   `GRAFANA` in `ops/maintenance.py`, `alerts.py`, `datasources.py` and `grafana/install.sh`;
   `alloy/common.alloy`'s Loki push URL; the Grafana, Loki and Tempo lines of
   `ops/monitoring/targets.properties` and the Grafana scrape job, then
   `gen-prometheus.py` and `install.sh` (mini3's Prometheus stays where it is). Re-run
   `grafana/install.sh` with `GRAFANA_URL=http://10.0.1.253:3340 LOKI_URL=http://127.0.0.1:3100
   TEMPO_URL=http://127.0.0.1:3200` so the data sources and the contact points are Grafana's own
   on the new host.
6. **The senders**: reinstall Alloy on defiant, mini3 and studio3 (`alloy/install.sh <host>`) and
   on `mini1` and `mini2` (`alloy/container/install.sh <host>`); redeploy or restart what reads
   `cluster.properties` for tracing (the router, git-agent, Spock; the container apps at their
   next deploy, which copies it). git-agent reads `cluster.loki.url` and `cluster.grafana.url`
   when it starts. Alloy can write to two Loki addresses at once if you want the NAS's kept up
   to date for a few days as a fallback.
7. **The watchdog** (`ops/monitoring/watchdog/install.sh`, on defiant): it asks Grafana, Loki, Tempo
   and Prometheus for their health every 5 minutes, from outside them, and mails after two misses
   and again when they answer. It reads the addresses from the installed `cluster.properties`, so
   it follows step 5. **Install it before step 3**: it is the only thing that says so when
   `mini2` is down, because Grafana evaluates every rule and Prometheus has none of its own.
8. **Check an alert end to end** on purpose: it reaches the mail and git-agent's webhook
   (`/api/alerts` takes a token, not an address, so the new source address needs nothing).
9. **Stop the stack on the NAS** a week later (Dockhand: Grafana, Loki, Tempo, and the Prometheus
   and exporters nothing reads), and take the three ports out of anything that allowed them.

Done when: Grafana's dashboards and alert rules work from `mini2`, every host's logs arrive in its
Loki, the apps' traces in its Tempo, the watchdog is quiet, and the NAS runs none of them.

**One host watches everything.** Grafana and its alerts now live on `mini2`, which also runs the
apps they watch; the watchdog on defiant is what notices when `mini2` is down, and mini3's
Prometheus keeps its own record of the health pages meanwhile. 16 GB on `mini2` holds bible,
mealie-helper and these three (about 2.5 GB of limits); watch Loki's memory in the first week.


## Phase 9: later

- **Qdrant.** It stays on the NAS. If the stalls come back or search slows, measure its memory
  and disk there first; 16 GB may be too little beside other things, and the 2012 CPU must be
  tested with Qdrant's image. The old Mac Pro (12 cores, 64 GB, Linux) is the candidate host if a
  Mini isn't enough; it draws several times a Mini's power, so only for this.
- **Spock** moved to `mini2` on 2026-12-31 with dictation off (the page hides the microphone while `spock.stt.url` is blank). Turning it back on means opening stt-serve to the LAN behind a key: ai/spock#21.
- **A second copy.** With images in the registry and data backed up, either Mini can run the
  other's apps after a failure; write that down as a runbook once both are in use.

## What changes in the docs when a phase lands

`~/git/ai/CLAUDE.md` (and its copy, `workspace-CLAUDE.md`): the services table, the hosts table,
"Deploying / restarting". `docs/private-ai-cluster.html`. Each moved app's README ("Run it",
"Under a path of another site"). `ops/ci/README.md`. `reranker/README.md` ("Loopback only").

## Not checked while writing this

- The `setpci` register for this exact Mini; `lspci` and the power test in phase 1 decide.
- Qdrant's memory use.
- Memory per app in a container (the limits in the compose files are to be measured, not guessed).
