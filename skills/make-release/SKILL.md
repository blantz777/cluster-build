---
name: make-release
description: Make a new release of one of our projects - a versioned, tagged build that other people download. Covers the two kinds we have - an MCP server with its own build (pit-mcp, apache-mcp, launchd-mcp, api-compat-mcp, forgejo-mcp), released as a tag plus a jar and checksums on the Forgejo and GitHub release pages, and a library on Maven Central (mcp-api, mcpserver). Use when asked to release, cut, tag or publish a version, to write release notes, or to put a jar on a release page. Not for deploying a service of the cluster (that is deploy.sh or container-deploy.sh).
metadata:
  author: Brian A Lantz
  version: "1.0"
allowed-tools: Bash Read Write Edit
---

# Make a release

A release cannot be taken back: a tag that strangers have fetched, a jar they have downloaded and a
version on Maven Central all stay. So every step that leaves this machine waits for the user's word,
and a release is never started because one "seems due".

**What needs the user's go-ahead, each time, for this release** (an earlier yes does not carry):

| Step | Why |
|---|---|
| Committing the version change | commits only when asked |
| `git pushall`, and pushing the tag | pushes only when asked |
| `gh release create` | `gh` acts as the user's GitHub account |
| The Forgejo release page | it needs `~/.config/forgejo/admin-token`, which is not ours to use unasked |
| Publish in the Central Portal | the user presses it themselves; never do it for them |

Ask for them together at the start ("release launchd-mcp 0.2.0: commit, push, tag, GitHub page,
Forgejo page with the admin token?"), then do only what was agreed.

First decide which kind it is:

- **A library on Maven Central** (`mcp-api`, `mcpserver`): follow
  `~/git/ai/cluster-build/ops/release/README.md`, "A release". It is complete; the summary is at the
  end of this file.
- **A program with its own build** (the MCP servers): the steps below.
- **A service of the cluster** (router, git-agent, the apps): that is a deploy, not a release.

## The programs

| Repo | Version is set by | Build | Files on the release page | Runs on |
|---|---|---|---|---|
| `pit-mcp` | `-PreleaseVersion=<v>` | `ci/check.sh`, then `./gradlew shadowJar -PreleaseVersion=<v>` | `pit-mcp-<v>.jar`, `pit-mcp-<v>.jar.sha256` | Java 17 |
| `apache-mcp` | `-PreleaseVersion=<v>` | `./gradlew clean check packages -PreleaseVersion=<v>` | `apache-mcp.jar`, `apache-mcp-<v>-1.noarch.rpm`, `apache-mcp_<v>-1_all.deb`, `SHA256SUMS` | Java 17 |
| `launchd-mcp` | `-PreleaseVersion=<v>` | `./gradlew clean check shadowJar -PreleaseVersion=<v>` | `launchd-mcp.jar`, `SHA256SUMS` | Java 17 |
| `api-compat-mcp` | `version = '<v>'` in `build.gradle` | `./gradlew clean check bootJar` | `api-compat-mcp-<v>.jar`, `SHA256SUMS` | Java 24 |
| `forgejo-mcp` | `version = '<v>'` in `build.gradle` | `./gradlew clean check bootJar` | `forgejo-mcp-<v>.jar`, `SHA256SUMS` | Java 17 |

The table is what the last releases did; the repo's own `CLAUDE.md` and README win where they
differ, and the newest release page shows the names in use (keep them: READMEs and people's
scripts point at them). `apache-mcp.jar` and `launchd-mcp.jar` are copies of
`build/libs/<name>-<v>.jar` under the plain name. pit-mcp's releases so far are pre-releases.

The helper is `~/.claude/skills/make-release/scripts/release.py` (`--help` lists its commands). It
pushes nothing and tags nothing.

## Steps for a program

### 1. Choose the version

Look at the last tag (`git tag --sort=-creatordate | head -3`) and what changed since
(`git log <last tag>..HEAD --oneline`). Semantic versioning, as a user of the program sees it:

- **patch** (0.2.0 → 0.2.1): fixes, documentation, a licence or packaging change, same tools;
- **minor** (0.2.1 → 0.3.0): a new tool, option or mode; nothing that worked stops working;
- **major**: a tool removed or renamed, an argument or a setting changed in meaning, a higher
  minimum Java. Below 1.0.0 such a change raises the minor number, and the notes say so first.

Propose the number with one line of reasons and let the user confirm it. A pre-release is
`<v>-beta.N` and is marked as one on both pages.

### 2. Get the repo ready

In a commit of its own, titled `Version <v>`:

- the version where the repo keeps it: `build.gradle`'s `version` (api-compat-mcp, forgejo-mcp), or
  the default after `getOrElse` moved to the next snapshot (`'<next>-SNAPSHOT'`) in the others;
- every place that names the old version: `grep -rn '<old version>' README.md docs packaging` (file
  names in install steps, package names, "since" lines). Leave history alone ("0.1.0 was GPL");
- anything the repo's `CLAUDE.md` lists under Releases.

Then the whole check, as CI runs it: `ci/check.sh` (or `./gradlew clean check` in forgejo-mcp).
Nothing is released from a failing or dirty tree.

Commit and `git pushall` (with the go-ahead), wait for CI, then:

```bash
python3 ~/.claude/skills/make-release/scripts/release.py preflight ~/git/ai/<repo> v<v>
```

It must say `ready to tag`: a clean checkout on `master`, equal to `origin/master`, CI green on
that commit, the tag unused. Fix what it names; do not go round it.

### 3. Build the files from that commit

Build with the table's command in the checkout (it is clean and equal to what was pushed). Copy
the files to attach into a fresh folder in the scratchpad, under the names of the table. Then:

- **Run the jar alone on the oldest Java it promises**, not the JDK that built it:

  ```bash
  printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"check","version":"0"}}}' | ~/.sdkman/candidates/java/17.0.10-amzn/bin/java -jar <jar> 2>/dev/null | head -1
  ```

  The answer must name the server and **the release's version** (a `-SNAPSHOT` there means the
  build forgot `-PreleaseVersion`). For api-compat-mcp use `25-amzn`, the oldest installed JDK
  that is at least 24, and say in the report that 24 itself was not tried. launchd-mcp also has
  `java -jar launchd-mcp.jar check`.
- Check the jar carries its licence: `unzip -l <jar> | grep -i -E 'LICENSE|NOTICE'`.
- Checksums, run inside that folder:

  ```bash
  python3 ~/.claude/skills/make-release/scripts/release.py sums <each file>
  ```

  It writes `SHA256SUMS` (for pit-mcp write `shasum -a 256 <jar> > <jar>.sha256` instead, as its
  earlier releases have).

### 4. Write the release notes

A Markdown file in the scratchpad, for someone who uses the program and has never seen our
issues. Read the two newest release pages of the repo first and match them.

- Title of the page: `<repo> <v>`.
- Open with one sentence on what this release is ("This release adds port mode: ...").
- Then `## New`, `## Changed`, `## Fixed` as needed, each a short list in the user's terms: what
  they can now do, what behaves differently, what they must change. Not commit subjects.
- Anything that breaks an existing setup comes first, under `## Breaking`, with what to do.
- End with what it needs and how to get it: the Java version, the file to download, the one command
  that runs it, and that `SHA256SUMS` checks the download.
- No internal names: no `cluster-build#N`, no host names, no addresses of ours, no "the user".
- Say what was not tried ("the packages were not installed on a real Rocky or Debian host").

Show the notes to the user before anything is tagged.

### 5. Tag and push

An annotated tag on the checked commit, then the tag alone (with the go-ahead):

```bash
git -C ~/git/ai/<repo> tag -a v<v> -m "<repo> <v>"
```

```bash
git -C ~/git/ai/<repo> pushall v<v>
```

`pushall` pushes to Forgejo only; Forgejo mirrors the tag to GitHub within about two minutes.
Never push to GitHub directly and never move or delete a pushed tag: a wrong release is followed
by a new patch version.

### 6. The GitHub release page

Wait until the mirror has the tag (`gh api repos/blantz777/<repo>/git/ref/tags/v<v>` answers),
then, with the go-ahead:

```bash
gh release create v<v> --repo blantz777/<repo> --verify-tag --title "<repo> <v>" --notes-file <notes.md> <files...>
```

Add `--prerelease` for a beta. `--verify-tag` makes it fail instead of creating a tag of its own.
Check it: `gh release download v<v> --repo blantz777/<repo> --dir <empty folder>`, then
`shasum -a 256 -c SHA256SUMS` in that folder.

### 7. The Forgejo release page

The same files and notes. Only after the user has said to use the admin token for this release:

```bash
python3 ~/.claude/skills/make-release/scripts/release.py page --repo <repo> --tag v<v> --title "<repo> <v>" --notes-file <notes.md> --asset <file> --asset SHA256SUMS --token-file ~/.config/forgejo/admin-token --dry-run
```

Drop `--dry-run` when it lists the right files. Then check what the page serves:

```bash
python3 ~/.claude/skills/make-release/scripts/release.py verify --repo <repo> --tag v<v>
```

If the user does not want the admin token used, skip this page and say so in the report; they can
make it by hand from the tag.

### 8. Afterwards

- Files named by version in the README now exist: open the release page links once.
- Copies of ours that run the old jar are **not** replaced by a release (`~/ai-env/launchd-mcp`,
  `~/ai-env/api-compat-mcp`): name them to the user; replacing one is a deploy and needs its own
  go-ahead.
- The workspace map: update the repo's row in `~/git/ai/CLAUDE.md` (the newest version and its
  date) and copy the file to `cluster-build/workspace-CLAUDE.md` in the same step.
- If an issue tracks the release, comment there with the two links.
- Report: the version, the commit, both page links, each file with its checksum, what was verified
  (which Java ran the jar, both downloads checked) and what was not.

## If something goes wrong

- **Before the tag is pushed:** fix it, rebuild, start step 3 again. A local tag may be deleted.
- **After the tag is pushed, before any page:** the pages can wait; fix forward with a new version
  if the tagged commit itself is wrong.
- **A page has a wrong file:** say so to the user before changing anything. A file may be replaced
  only if nobody can have fetched it yet; otherwise release the next patch version and say in its
  notes what was wrong.
- **`verify` fails:** the upload was cut or the wrong file was attached. Do not announce the
  release; tell the user what differs.

## A library on Maven Central (summary)

`mcp-api` first, then `mcpserver` naming the released `mcp-api`. Each step that pushes needs the
go-ahead; details and failure cases are in `cluster-build/ops/release/README.md`.

1. `ops/release/release.py prepare <library> <version>` in a clean, pushed checkout (sets the
   version, commits, tags; pushes nothing). A break in the public API needs a new major version:
   the `api-compat` skill shows it beforehand.
2. `git pushall` in the library; wait for CI to pass.
3. `git push origin v<version>`: the tag starts the release job (verify, API check, signed upload).
   Log: `~/ai-env/ci/logs/release-<library>-<tag>.log`.
4. **The user** presses Publish at <https://central.sonatype.com/publishing/deployments>.
5. `release.py next <library>`, then `git pushall`: back to the next `-SNAPSHOT`.
6. Once Central serves it: `release.py notes <library>` to read the notes, `release.py announce`
   to post them on the GitHub mirror.
7. `release.py bump <library>` moves the repos that use it; `./check-all.sh <library>`, then commit
   and push each.
