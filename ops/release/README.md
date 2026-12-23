# Releases to Maven Central

The libraries other projects build against are released to Maven Central as `net.blantz:<name>`
(cluster-build#88). Today: `mcp-api` and `mcpserver`, which forgejo-mcp needs. Snapshots keep going
to the `ai` organization's Maven registry on Forgejo after every green check; Central gets tagged
releases only. A version on Central can never be changed or removed.

| File | What it does |
|---|---|
| `release.py` | `prepare`, `next`, `verify`, `deployment`, `bump`, `notes`, `announce`, `watch` (below) |
| `ci-release.sh` | The release job: verify, API check, `./gradlew check publishToMavenCentral` |
| `release.yml` | The Forgejo Actions workflow a `v*` tag starts; a copy is in each releasable library as `.forgejo/workflows/release.yml` |
| `weekly.sh`, `net.blantz.release-weekly.plist`, `install.sh` | The weekly watch (Mondays 06:30), as a login agent on defiant |
| `test_release.py` | Tests for `release.py` (run by `ops/lint/lint.sh`) |

## Once, by the owner

1. **Account.** Sign in at <https://central.sonatype.com> (the Central Portal).
2. **Namespace.** Your name (top right) → View Namespaces → add `net.blantz`. It shows a
   Verification Key. Add a DNS **TXT** record on `blantz.net` itself whose value is that key, check
   it answers (`dig +short TXT blantz.net`), and only then press Verify Namespace: a check made
   before the record is there is cached and delays it.
3. **Token.** <https://central.sonatype.com/usertoken> → Generate User Token. It shows a username
   and a password once.
4. **Signing key.** `gpg --full-generate-key` (your name and mail address; Central wants no signing
   subkey, see Sonatype's GPG page if `gpg --list-keys` shows one marked `[S]` under `sub`), then
   publish the public half: `gpg --keyserver keyserver.ubuntu.com --send-keys <KEYID>`.
   A new key takes a while to reach every server behind that name: the first upload on
   2026-12-23 failed validation ("Could not find a public key") minutes after the key was sent,
   and passed once both of the keyserver's addresses had it. If `gpg` answers "No route to
   host", add `disable-ipv6` to `~/.gnupg/dirmngr.conf` and `gpgconf --kill dirmngr`.
5. **Secrets on defiant**, one file each, mode 0600, in `~/.config/ai-secrets/` (never in a repo;
   the GitHub mirrors are public):

   | File | Holds |
   |---|---|
   | `central.username` | the token's username |
   | `central.password` | the token's password |
   | `central.signing-key` | `gpg --export-secret-keys --armor <KEYID>`, the whole block |
   | `central.signing-key-password` | the key's passphrase, if it has one |

6. `ops/release/install.sh` installs the weekly watch.

## A release

Dependencies first: `mcp-api`, then `mcpserver` (which must name the released `mcp-api`, not its
snapshot, before it can be released).

1. `ops/release/release.py prepare <library> <version>` in a clean, pushed checkout: sets the
   version in `build.gradle`, commits "Release <library> <version>" and tags `v<version>`. It
   refuses a dirty or unpushed tree, a snapshot dependency and an existing tag. It pushes nothing.
2. `git pushall` in the library. CI checks the commit; it does not publish a release version to the
   Forgejo registry.
3. When that check is green, `git push origin v<version>`. The tag starts the release job:
   - `release.py verify`: the tag matches the version, which is no snapshot; the commit is on
     master and CI passed it; every `net.blantz` dependency is a release that is on Central; the
     version is above the last release and not on Central yet;
   - the public API against the last release (`skills/api-compat`): a break needs a new major
     version;
   - `./gradlew check publishToMavenCentral`, signed, from its own clone
     (`~/ai-env/ci/release/<library>`);
   - it waits for the Portal's verdict on the upload (`release.py deployment <id>`): an upload
     the Portal fails, for example over a signature it can't check, fails the job.
   The log is `~/ai-env/ci/logs/release-<library>-<tag>.log`; `results.log` gets `uploaded` or
   `RELEASE FAILED`.
4. The upload waits in the Portal: look at it at
   <https://central.sonatype.com/publishing/deployments> and press Publish (or Drop). This last
   step is by hand on purpose, since it can't be undone; `CENTRAL_AUTO=1 ops/release/ci-release.sh
   <library> <tag>` publishes without it.
5. `ops/release/release.py next <library>`, then `git pushall`: back to the next `-SNAPSHOT`.
6. Once Central serves the version: `ops/release/release.py announce` puts the release notes on
   the GitHub mirror as a GitHub release (`release.py notes <library>` shows them first). The notes
   say how to depend on the version, which Java it needs, and list the commit subjects since the
   last release, without the routine ones and without our issue numbers. It posts nothing for a
   version that isn't on Central, for a tag the mirror doesn't have yet, or twice; the weekly
   watch runs it too, so a forgotten one is caught up. Token: `~/.config/ai-secrets/github.mirror-token`.
7. `ops/release/release.py bump <library>` names the new release in `build.gradle` and the docs of
   every repo in cluster-build's `settings.gradle` that uses the library (older versions and
   snapshots of them only), committing nothing: check (`./check-all.sh <library>`), then commit
   and push each. Renovate proposes the same on Saturdays for a repo that was missed (its rule
   `our libraries`).

A failed release job changes nothing on Central: fix what it names and push the tag's job again
(Actions → release → rerun), or run `ci-release.sh` by hand.

## The weekly watch

`release.py watch --file` (Mondays 06:30) keeps one issue titled "Release due" per library, opened
when something is due and closed when nothing is:

- **A vulnerability fixed since the last release.** The nightly dependency scan's reports
  (`~/ai-env/depscan/reports`) made since the tag are read: a finding an earlier one had and the
  newest doesn't was fixed on master, but the version on Central still has it, so a patch release
  is due now, with no 28 days to wait. A finding the newest scan still has is named too (fix it
  first; the scan's own issue has the details).
- Commits to the library's main code since its last tag, the oldest at least 28 days old; the same
  for a change to its dependencies alone.
- A tag whose version is not on Maven Central (a release that was uploaded and never published).
- A repo of the cluster (cluster-build's `settings.gradle`) that builds against a version older
  than the last release; a folder that only sits in the workspace is not counted.

`release.py watch` alone prints the same and files nothing. The weekly run also posts release
notes that are still missing (`release.py announce`).

## Not built yet

- The other libraries (`mcpclient`, `cloud-chat`, `frontend-protocols`): their builds have no
  Central publishing; add it as in `mcp-api`, add them to `LIBRARIES` in `release.py`, and copy
  `release.yml`.
- forgejo-mcp is not in Renovate's list (its account works in the `ai` organization); `bump`
  covers it.
- The first releases (mcp-api 1.0.1, mcpserver 2.1.1) are Java 27 bytecode. From 1.0.2 and 2.1.2
  on the libraries are compiled with `--release 17` and run on Java 17 and newer.
