# GitBlit → Forgejo: install and copy the data (phase 1)

This phase installs Forgejo next to GitBlit and copies every GitBlit repository into it, so you
can look around. **Nothing changes for GitBlit or your clones:** keep pushing to GitBlit as usual.
The switch happens later ([CUTOVER.md](CUTOVER.md)), with a final re-import of whatever changed in
between.

Files here:

| File | What |
|---|---|
| `docker-compose.yml` | Forgejo for Container Manager: web on 3000, SSH on 2222, data in `/volume1/docker/forgejo`, GitBlit's repositories mounted read-only at `/gitblit` |
| `migrate-gitblit.py` | Lists GitBlit's repos over ssh, creates organizations, imports each repo from `/gitblit`, writes `mapping.tsv`, verifies every branch and tag |
| `rewrite-remotes.py`, `forgejo-setup.py` | Cutover only (phase 2) |

How GitBlit maps to Forgejo:

| GitBlit | Forgejo |
|---|---|
| top-level repo `spock.git` | `brian/spock` (your user; `--root-owner`) |
| project folder `ai/tools.git` | organization `ai`, repo `ai/tools` (project title and description from `projects.conf`) |
| deeper folders `ai/sub/x.git` | `ai/sub-x` (Forgejo has one level of organizations) |
| personal `~brian/x.git` | `brian/x` |
| repo description, `accessRestriction` | description; every repo private (`--keep-visibility` makes GitBlit's anonymous-view repos public) |
| branches, tags, full history | all of them |
| GitBlit tickets (`refs/gitblit/...`), LFS objects | not migrated (the `list` output flags any repo with LFS) |

## 0. Before you start

- **DSM ssh:** Control Panel → Terminal & SNMP → Enable SSH (port 22), and key login for `brian`
  from defiant (`ssh brian@synology.blantz.net` without a password). The script lists GitBlit's
  folder this way; it never uses GitBlit's web login.
- **Container Manager** installed (Package Center).
- **CPU:** `ssh brian@synology.blantz.net uname -m` should say `x86_64` or `aarch64`; Forgejo
  publishes images for both.
- **The GitBlit password** you sent in chat: change it, since it's now in a transcript. Nothing
  here needs it.

## 1. Find GitBlit's repositories folder

On the NAS:

```bash
sudo find / -name gitblit.properties -not -path '/proc/*' 2>/dev/null
grep -E '^git.repositoriesFolder' <that file>       # default: ${baseFolder}/git
ls <base folder>                                     # git/ and projects.conf sit side by side
```

Check that `brian` (the uid in the compose file) can read it, because Forgejo runs as that uid:

```bash
sudo -u brian ls <repositories folder> | head
```

If it can't (the GitBlit package often owns its folder), either give `brian` read access in File
Station (Properties → Permission), or copy the folder and mount the copy:

```bash
sudo rsync -a <repositories folder>/ /volume1/docker/forgejo/gitblit-copy/
sudo chown -R brian:users /volume1/docker/forgejo/gitblit-copy
```

## 2. Install Forgejo

1. Make the data folder: `mkdir -p /volume1/docker/forgejo/data`.
2. Edit `docker-compose.yml`:
   - `USER_UID` / `USER_GID`: `id -u brian` / `id -g brian` on the NAS (1026 / 100 is DSM's
     usual first user);
   - the `/gitblit` volume: the folder from step 1;
   - the image's major version: the current one on forgejo.org (17 when written).
3. Container Manager → Project → Create: name `forgejo`, path `/volume1/docker/forgejo`, upload
   `docker-compose.yml`, start. Container → forgejo → Log should end with the web server listening
   on 3000.
4. **HTTPS:** Control Panel → Login Portal → Advanced → Reverse Proxy → Create. On the
   **General** tab:
   - Source: protocol HTTPS, hostname `synology.blantz.net`, port 3443;
   - Destination: protocol HTTP, hostname `localhost`, port 3000.
   Nothing is needed on the Custom Header tab.

   The certificate is set elsewhere, not in that dialog: Control Panel → **Security** (its own
   page in the Control Panel list) → **Certificate** tab → **Settings** button. The new entry is
   listed by its source, `synology.blantz.net:3443`; pick the `synology.blantz.net` certificate
   for it. If that certificate is already DSM's default, the entry uses it without any change.
   If DSM's firewall is on, allow 3443 and 2222 (Security → Firewall).

   **The certificate is self-signed.** The browser warns once (trust it in Keychain Access →
   the certificate → Trust → Always Trust). Git uses SSH on 2222, so it never sees the certificate.
   The scripts here talk to Forgejo over plain HTTP on 3000 inside the LAN, because Python checks
   HTTPS certificates against its own list and would refuse a self-signed one.
5. Open `https://synology.blantz.net:3443/`. The install page is prefilled from the compose file
   (SQLite, domain, ports). Under **Administrator account settings** create `brian` (an admin),
   then **Install Forgejo**.

## 3. Your SSH key in Forgejo

Settings → SSH / GPG Keys → Add key: the contents of `~/.ssh/id_ed25519.pub` on defiant. Check:

```bash
ssh -p 2222 -T git@synology.blantz.net      # "Hi there, brian! You've successfully authenticated…"
```

## 4. A token for the script

Settings → Applications → Generate New Token: name `migration`, permissions **read and write**
for *organization*, *repository* and *user*. Copy it once; you'll delete it after the cutover.

## 5. Copy the repos

On defiant, in this folder:

```bash
export FORGEJO_TOKEN=<the token>
ROOT=<repositories folder on the NAS, from step 1>

./migrate-gitblit.py --gitblit-root "$ROOT" list
```

`list` prints every GitBlit repo with its Forgejo name and writes `mapping.tsv`. Check the names
(and any `LFS` note) before importing.

**Two repos, one name.** Forgejo names ignore case, so `Ai-router.git` and a personal
`~brian/ai-router.git` would both be `brian/ai-router`; the script stops and says so. Choose per
repo, and pass the same options to every later run (`migrate`, `verify`, and the cutover's
`migrate --replace`), since `mapping.tsv` is rewritten each time:

- `--rename '~brian/ai-router.git=brian/ai-router-personal'`: another name (`OWNER/` optional);
- `--skip '~brian/ai-router.git'`: leave it in GitBlit only;
- `--personal-owner brian-personal`: every `~brian/…` repo into an organization of its own.

Easiest is to put them in a shell variable once:
`OPTS=(--rename '~brian/ai-router.git=brian/ai-router-personal')` and run
`./migrate-gitblit.py --gitblit-root "$ROOT" "${OPTS[@]}" list`. Then import one repo and look at it in the web UI:

```bash
./migrate-gitblit.py --gitblit-root "$ROOT" migrate --only spock
```

Then the rest (repos already imported are skipped; `--dry-run` shows the plan first):

```bash
./migrate-gitblit.py --gitblit-root "$ROOT" migrate
./migrate-gitblit.py --gitblit-root "$ROOT" verify
```

`verify` compares every branch and tag on GitBlit (ssh :29418) with Forgejo and should end with
`N match, 0 differ or failed`. Imports read the local folder, so even a few dozen repos take
minutes.

**If an import fails:** the message comes from Forgejo. "You can not import from local
directories" means the token's user isn't an admin or `IMPORT_LOCAL_PATHS` didn't apply (recreate
the container); "permission denied", or "repository … does not exist" for a repo `list` showed,
means the container's user can't read that folder (step 1's read access). A failed import leaves
an empty repo in Forgejo; the next `migrate` re-imports empty repos by itself. To redo a group on
purpose: `migrate --replace --only 'nbcu/*'` (`--only` takes shell wildcards; quote them).

## 6. Look around

Nothing depends on Forgejo yet, so take your time:

- organizations and repos match GitBlit's projects (the web UI's Explore page);
- a few repos: branches, tags, commit counts, history (`Commits` count against
  `git rev-list --count --all` in your clone);
- clone one over SSH and build it:

  ```bash
  cd /tmp && git clone ssh://git@synology.blantz.net:2222/brian/spock.git && cd spock && git log --oneline | head
  ```

- `mapping.tsv` names are the ones you want: rename in GitBlit and re-run, or rename in Forgejo
  later (a rename leaves a redirect).

When it looks right, go on with [CUTOVER.md](CUTOVER.md). Until then, new pushes go to GitBlit
only; the cutover re-imports everything (`--replace`) so nothing is lost.
