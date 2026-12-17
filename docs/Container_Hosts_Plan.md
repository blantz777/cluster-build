# Container hosts: the apps as Docker images on the two Linux Minis

Status: plan, written 2026-12-15. Phase 0 is decided, phase 1 is done on both hosts (2026-12-16),
phases 2 and 3 on both (2026-12-17). Phase 4, building the images, is next; no image is built yet
and no app has moved.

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
- Spock stays on defiant in this plan: its dictation calls stt-serve on loopback
  (`cluster.stt.url=ws://127.0.0.1:1977/`). Moving it means opening stt-serve the way phase 7
  opens the reranker.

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
Not checked: the connection from Dockhand itself. The token crosses the home network in plain HTTP;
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

**Started 2026-12-17: Jib is in build-logic and the pilot image runs on `mini1`.** Not committed yet
(build-logic and maze-maker), so no image is tagged `latest` and CI builds none.

- `lantz.app-conventions` applies Jib 3.5.6 (build-logic's README, "Container image"): base image
  `eclipse-temurin:27-jre-resolute` by digest, both platforms, uid 1001, the `appInfo` files in the
  image, login with the Maven token. An app's heap ceiling is `containerJvmFlags` in its
  `build.gradle` (maze-maker: `-Xmx256m`, as in its `run.sh`).
- Two things differ from the list below. Jib 3.5.6 can't read Java 27 class files, so the plugin
  names the main class itself (the class with `@SpringBootApplication`). And a build from a work
  tree with uncommitted changes is tagged only `<commit>-dirty`, never `latest`.
- Pilot, by hand from defiant: `./gradlew jib` in maze-maker pushed
  `synology.blantz.net:3443/ai/maze-maker:4338e1f-dirty` (both platforms) with CI's Maven token, the
  first real push with it. On `mini1`, as `ai`, pulled with the read-only login and run with
  `--network host --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges`:
  started in 3.6 s, health UP, the page and `/api/maze` answer on the host and from defiant,
  `/actuator/info` and `app_build_info` report the commit, the process is uid 1001 confined as
  `container_t`, no SELinux refusals, no warnings in its log. Stopped afterwards.
- Measured: the image is 539 MB unpacked on the host (the base is most of it and is shared by
  every app), not the 200-300 MB guessed in phase 3; the container used 253 MB of memory.
- Still to do: commit build-logic and maze-maker; the CI step after a green check on `master`;
  `ops/smoke.sh` against another host (it checks `localhost` only); the `java-media` base image,
  which can't be pushed from a Mini with its read-only login; fonts in the base image for the apps
  that draw text (poster-maker, music-maker's lyrics pictures), not tried.

- **Jib in build-logic.** `lantz.app-conventions` applies `com.google.cloud.tools.jib`, so every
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

## Phase 6: the public apps move to `mini1`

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

## Phase 7: the reranker opens to `mini2`, then bible moves

bible gets a question's vector from the reranker's `/embed`, and the reranker listens on defiant's
loopback only (`--host 127.0.0.1` in `com.lantz.reranker.plist`; reranker#1 closed it because it
has no authentication). Moving bible off defiant means opening that, on purpose and narrowly:

1. **A key in the reranker.** It refuses a request from another machine without
   `Authorization: Bearer <key>` (the key in `~/.config/ai-secrets/reranker.api-key` on defiant
   and in `mini2`'s secrets); loopback callers, the router, need none. With tests, under the 95%
   gate.
2. **Listen on the LAN.** `--host 0.0.0.0` (or defiant's own address) in the plist template,
   `reranker/deploy.sh`.
3. **Only `mini2` may connect.** A `pf` rule on defiant passing port 8090 from `mini2`'s address
   and blocking it from every other; the key is the second lock, the rule the first.
4. **bible sends the key** (`bible.embed-key=${reranker.api-key}`) and its
   `cluster.reranker.url` becomes defiant's address for callers off defiant. The router keeps
   `localhost`. That is two values for one key in `cluster.properties`: add
   `cluster.reranker.lan-url` instead of changing the one the router reads.
5. Check from `mini2`: `/embed` answers with the key, refuses without; from `mini1` it doesn't
   connect at all.
6. Move bible as in phase 6 (no data to copy), then mealie-helper (it needs the `java-media`
   image and `mealie.token`).

The alternative, if this feels like too much for one app: leave bible on defiant. It is small.

A slow embed makes bible's search slow: the reranker shares the GPU with the models, as now. No
change there.

## Phase 8: monitoring moves off the NAS to `mini2`

Grafana, Loki and Tempo are already containers (the Dockhand stack `synology-dashboard`,
`ops/monitoring/loki-tempo.compose.yml`). Bring the same compose up on `mini2` with their data
copied over, change `cluster.grafana.url`, `cluster.loki.url`, `cluster.tempo.url`, the Alloy
agents' target and Grafana's alert webhook, and stop the NAS stack. Silence alerts first
(`ops/maintenance.py start`). Prometheus stays on mini3. Dockhand can manage the Minis' Docker
too, if one place to look is wanted.

16 GB on `mini2` holds bible, mealie-helper and these three; watch Loki's memory in the first
week.

## Phase 9: later

- **Qdrant.** It stays on the NAS. If the stalls come back or search slows, measure its memory
  and disk there first; 16 GB may be too little beside other things, and the 2012 CPU must be
  tested with Qdrant's image. The old Mac Pro (12 cores, 64 GB, Linux) is the candidate host if a
  Mini isn't enough; it draws several times a Mini's power, so only for this.
- **Spock** to `mini2`, if stt-serve is opened the way the reranker was.
- **A second copy.** With images in the registry and data backed up, either Mini can run the
  other's apps after a failure; write that down as a runbook once both are in use.

## What changes in the docs when a phase lands

`~/git/ai/CLAUDE.md` (and its copy, `workspace-CLAUDE.md`): the services table, the hosts table,
"Deploying / restarting". `docs/private-ai-cluster.html`. Each moved app's README ("Run it",
"Under a path of another site"). `ops/ci/README.md`. `reranker/README.md` ("Loopback only").

## Not checked while writing this

- The `setpci` register for this exact Mini; `lspci` and the power test in phase 1 decide.
- That every router endpoint the public apps call answers hosts other than defiant.
- Qdrant's memory use, and whether a read-only key is set on the NAS.
- Memory per app in a container (the limits in the compose files are to be measured, not guessed).
