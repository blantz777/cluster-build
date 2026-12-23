#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Releases of the libraries to Maven Central (cluster-build#88); README.md here has the whole flow.

    release.py prepare <library> <version>   set the version, commit "Release ...", tag v<version>
    release.py next <library>                set the next -SNAPSHOT version and commit it
    release.py verify <repo dir> <tag>       what stands in the way of publishing this tag (CI)
    release.py deployment <id>               wait for the Central Portal's verdict on an upload (CI)
    release.py watch [--file]                what is due: unreleased work, a vulnerability fixed
                                             since the last release, a release missing on Central,
                                             repos here behind the newest release
    release.py bump <library>                name the newest release in every repo here that uses it
    release.py notes <library> [<tag>]       the release notes of a tag (the newest by default)
    release.py announce [--dry-run]          put the notes of each newest release that is on
                                             Central on the GitHub mirror, as a GitHub release

prepare and next change the library's live checkout (~/git/ai/<library>) and commit there; they
never push. bump edits build.gradle and the docs of the repos in cluster-build's settings.gradle and
commits nothing. verify, notes and watch change nothing here (watch --file opens or updates one
issue per library that has something due, and closes it when nothing is).
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = Path(os.environ.get("AI_WORKSPACE", HERE.parents[2]))
LIBRARIES = ("mcp-api", "mcpserver")  # the ones with Central publishing in their build
CENTRAL = os.environ.get("RELEASE_CENTRAL", "https://repo1.maven.org/maven2")
RESULTS = Path(os.environ.get("CI_RESULTS", "~/ai-env/ci/results.log")).expanduser()
API = os.environ.get("RELEASE_FORGEJO_API", "http://synology.blantz.net:3000/api/v1")
TOKEN_FILE = Path(os.environ.get("RELEASE_TOKEN_FILE", "~/.config/forgejo/issues-token")).expanduser()
PORTAL = os.environ.get("RELEASE_PORTAL", "https://central.sonatype.com/api/v1/publisher")
SECRETS = Path(os.environ.get("RELEASE_SECRETS", "~/.config/ai-secrets")).expanduser()
SCANS = Path(os.environ.get("RELEASE_SCANS", "~/ai-env/depscan/reports")).expanduser()
GITHUB = os.environ.get("RELEASE_GITHUB_API", "https://api.github.com/repos/blantz777")
GITHUB_TOKEN = SECRETS / "github.mirror-token"
STALE_DAYS = 28
TITLE = "Release due"

VERSION = re.compile(r"^version[ \t]*=[ \t]*'([^']+)'[ \t]*$", re.M)
RELEASE = re.compile(r"^\d+\.\d+\.\d+$")
DEP = re.compile(r"['\"]net\.blantz:([a-z0-9-]+):([^'\"${}]+)['\"]")


# ---- versions and build files ----------------------------------------------------------------

def version_of(build):
    """The version a build.gradle sets, or None."""
    m = VERSION.search(build)
    return m.group(1) if m else None


def set_version(build, version):
    """The build.gradle text with its one version line changed."""
    if len(VERSION.findall(build)) != 1:
        raise ValueError("build.gradle must set the version exactly once, as: version = '1.2.3'")
    return VERSION.sub(f"version = '{version}'", build)


def is_release(version):
    return bool(RELEASE.match(version or ""))


def next_snapshot(version):
    """1.2.3 (or 1.2.3-SNAPSHOT) -> 1.2.4-SNAPSHOT."""
    major, minor, patch = (int(n) for n in version.removesuffix("-SNAPSHOT").split("."))
    return f"{major}.{minor}.{patch + 1}-SNAPSHOT"


def numbers(version):
    return tuple(int(n) for n in version.removesuffix("-SNAPSHOT").split("."))


def older(version, release):
    """True when a version comes before a release; 1.0.1-SNAPSHOT comes before 1.0.1."""
    if numbers(version) == numbers(release):
        return version.endswith("-SNAPSHOT")
    return numbers(version) < numbers(release)


def blantz_deps(build):
    """(artifact, version) of every net.blantz dependency a build.gradle names."""
    return sorted(set(DEP.findall(build)))


def on_central(artifact, version, opener=urllib.request.urlopen):
    """True when net.blantz:<artifact>:<version> can be fetched from Maven Central."""
    url = f"{CENTRAL}/net/blantz/{artifact}/{version}/{artifact}-{version}.pom"
    try:
        with opener(urllib.request.Request(url, method="HEAD"), timeout=20) as answer:
            return answer.status == 200
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def passed(repo, commit, results):
    """True when CI's results log has a pass for this repo and commit."""
    short = commit[:7]
    for line in results.splitlines():
        parts = line.split("\t")
        if len(parts) >= 4 and parts[1] == repo and parts[2] == short and parts[3].startswith("pass"):
            return True
    return False


# ---- git -------------------------------------------------------------------------------------

def git(repo_dir, *args, check=True):
    done = subprocess.run(["git", "-C", str(repo_dir), *args], capture_output=True, text=True,
                          check=check)
    return done.stdout.strip()


def last_tag(repo_dir, ref):
    """The newest v<release> tag that is an ancestor of ref, or None."""
    tag = git(repo_dir, "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", ref, check=False)
    return tag or None


# ---- verify (run by ci-release.sh) -----------------------------------------------------------

def problems(repo, version, tag, on_master, ci_passed, deps, central, previous):
    """Why a tag must not be published; empty when nothing stands in the way."""
    out = []
    if tag != f"v{version}":
        out.append(f"the tag {tag} doesn't match the build's version {version}")
    if not is_release(version):
        out.append(f"the version {version} is not a release (x.y.z, no -SNAPSHOT)")
    if not on_master:
        out.append("the tagged commit is not on origin/master")
    if not ci_passed:
        out.append("CI has no passing check for the tagged commit")
    for artifact, dep in deps:
        if dep.endswith("-SNAPSHOT"):
            out.append(f"depends on the snapshot net.blantz:{artifact}:{dep}")
        elif not central(artifact, dep):
            out.append(f"net.blantz:{artifact}:{dep} is not on Maven Central")
    if is_release(version) and previous and numbers(version) <= numbers(previous.removeprefix("v")):
        out.append(f"the version {version} is not above the last release {previous}")
    if is_release(version) and central(repo, version):
        out.append(f"net.blantz:{repo}:{version} is on Maven Central already; it can't be replaced")
    return out


def verify(repo_dir, tag, opener=urllib.request.urlopen):
    repo_dir = Path(repo_dir)
    repo = repo_dir.name
    build = (repo_dir / "build.gradle").read_text()
    commit = git(repo_dir, "rev-parse", f"{tag}^{{commit}}")
    on_master = subprocess.run(["git", "-C", str(repo_dir), "merge-base", "--is-ancestor", commit,
                                "origin/master"], check=False).returncode == 0
    results = RESULTS.read_text() if RESULTS.is_file() else ""
    previous = last_tag(repo_dir, f"{commit}^")
    found = problems(repo, version_of(build) or "", tag, on_master, passed(repo, commit, results),
                     blantz_deps(build), lambda a, v: on_central(a, v, opener), previous)
    for line in found:
        print(f"release {repo} {tag}: {line}")
    if not found:
        print(f"release {repo} {tag}: ready (last release: {previous or 'none'})")
    return 1 if found else 0


# ---- the Portal's verdict on an upload (run by ci-release.sh) --------------------------------

def deployment_state(deployment, opener=urllib.request.urlopen):
    """(state, errors) of an upload, as the Central Portal reports it."""
    import base64
    token = base64.b64encode(((SECRETS / "central.username").read_text().strip() + ":"
                              + (SECRETS / "central.password").read_text().strip()).encode())
    req = urllib.request.Request(f"{PORTAL}/status?id={deployment}", method="POST",
                                 headers={"Authorization": "Bearer " + token.decode()})
    try:
        with opener(req, timeout=30) as answer:
            data = json.loads(answer.read().decode())
    except urllib.error.HTTPError as e:  # 404: no such upload (dropped); 401: the token
        return f"HTTP {e.code}", {}
    return data.get("deploymentState", "UNKNOWN"), data.get("errors") or {}


def verdict(state, errors):
    """(done, ok, lines) for one answer of the Portal: an upload that is still being looked at is
    not done; one that failed lists why."""
    if state in ("PENDING", "VALIDATING"):
        return False, False, []
    if state in ("VALIDATED", "PUBLISHING", "PUBLISHED"):
        return True, True, [f"the Central Portal says {state}"]
    lines = [f"the Central Portal says {state}"]
    for what, reasons in sorted(errors.items()):
        lines += [f"  {what}: {reason}" for reason in reasons]
    return True, False, lines


def await_deployment(deployment, state_of=deployment_state, tries=40, pause=time.sleep):
    for _ in range(tries):
        done, ok, lines = verdict(*state_of(deployment))
        if done:
            for line in lines:
                print(f"release: deployment {deployment}: {line}")
            return 0 if ok else 1
        pause(15)
    print(f"release: deployment {deployment}: no verdict from the Central Portal yet; look at "
          "https://central.sonatype.com/publishing/deployments")
    return 1


# ---- prepare and next (run by a person) ------------------------------------------------------

def clean_master(repo_dir):
    """Why the checkout can't take a release commit, or None."""
    if git(repo_dir, "status", "--porcelain"):
        return "the work tree has uncommitted changes"
    if git(repo_dir, "rev-parse", "--abbrev-ref", "HEAD") != "master":
        return "not on master"
    git(repo_dir, "fetch", "-q", "origin")
    if git(repo_dir, "rev-parse", "HEAD") != git(repo_dir, "rev-parse", "origin/master"):
        return "master and origin/master differ (push or pull first)"
    return None


def prepare(library, version):
    repo_dir = WORKSPACE / library
    why = None if is_release(version) else f"{version} is not a release version (x.y.z)"
    why = why or clean_master(repo_dir)
    build_file = repo_dir / "build.gradle"
    build = build_file.read_text()
    snapshots = [f"net.blantz:{a}:{v}" for a, v in blantz_deps(build) if v.endswith("-SNAPSHOT")]
    if not why and snapshots:
        why = ("it depends on " + ", ".join(snapshots) + ": release that first, then name its "
               "released version here")
    if not why and git(repo_dir, "tag", "--list", f"v{version}"):
        why = f"the tag v{version} exists already"
    if why:
        print(f"release {library}: {why}", file=sys.stderr)
        return 1
    build_file.write_text(set_version(build, version))
    git(repo_dir, "commit", "-q", "-am", f"Release {library} {version}")
    git(repo_dir, "tag", "-a", f"v{version}", "-m", f"{library} {version}")
    print(f"release {library}: committed and tagged v{version}; nothing is pushed.\n"
          f"  1. git -C {repo_dir} pushall            (CI checks the commit)\n"
          f"  2. when that check is green: git -C {repo_dir} push origin v{version}\n"
          f"     (the tag starts the release job, which uploads to the Central Portal)\n"
          f"  3. afterwards: {Path(__file__).name} next {library}")
    return 0


def to_next(library):
    repo_dir = WORKSPACE / library
    build_file = repo_dir / "build.gradle"
    build = build_file.read_text()
    version = version_of(build) or ""
    why = clean_master(repo_dir)
    if not why and not is_release(version):
        why = f"the version is {version}, not a release"
    if why:
        print(f"release {library}: {why}", file=sys.stderr)
        return 1
    snapshot = next_snapshot(version)
    build_file.write_text(set_version(build, snapshot))
    git(repo_dir, "commit", "-q", "-am", f"Back to snapshots: {snapshot}")
    print(f"release {library}: version is {snapshot}; committed, not pushed")
    return 0


# ---- watch (weekly) --------------------------------------------------------------------------

COORDINATE = re.compile(r"""['"][A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+:[^'"]+['"]|^\s*\w+Version\s*=""")


def dependency_lines(build):
    """The lines of a build.gradle that name a dependency or a dependency's version."""
    return sorted(line.strip() for line in build.splitlines()
                  if COORDINATE.search(line) and not line.strip().startswith("//"))


def cluster_repos(settings):
    """The repos cluster-build's settings.gradle builds together: the ones that are ours to keep
    in step (a folder that only happens to sit in the workspace is not)."""
    m = re.search(r"\[(.*?)\]\.each", settings, re.S)
    return re.findall(r"'([^']+)'", m.group(1)) if m else []


def scan_history(library, since, scans):
    """[(run, ids found for the library)] of the nightly scans made after a time, oldest first."""
    out = []
    for run in sorted(p for p in scans.glob("*") if (p / "summary.json").is_file()):
        try:
            made = time.mktime(time.strptime(run.name, "%Y%m%d-%H%M%S"))
            found = json.loads((run / "summary.json").read_text()).get(library, {}).get("found", [])
        except (ValueError, OSError):
            continue
        if made > since:
            out.append((run.name, sorted({f["id"] for f in found})))
    return out


def vulnerable(history):
    """(still found, fixed since): ids the newest scan still finds, and ids an earlier scan since
    the release found that the newest doesn't, so the fix is on master and not in the release."""
    if not history:
        return [], []
    latest = set(history[-1][1])
    earlier = set().union(*(ids for _, ids in history[:-1])) if len(history) > 1 else set()
    return sorted(latest), sorted(earlier - latest)


def due(library, tag, unreleased, oldest_days, central, behind, still=(), fixed=(),
        dependencies_changed=False):
    """What is due for one library, as lines; empty when nothing is."""
    out = []
    if tag is None:
        out.append("Never released to Maven Central.")
    else:
        if not central:
            out.append(f"{tag} is tagged but net.blantz:{library}:{tag[1:]} is not on Maven Central.")
        if fixed:
            out.append(f"{tag} has {', '.join(fixed)}, fixed on master since: a patch release is "
                       "due now.")
        if still:
            out.append(f"{tag} has {', '.join(still)}, not fixed on master yet (the nightly scan's "
                       "issue has it); release once it is.")
        if unreleased and oldest_days >= STALE_DAYS:
            out.append(f"{unreleased} commit(s) to its main code since {tag}, the oldest "
                       f"{oldest_days} days ago: a release is due.")
        elif dependencies_changed and not fixed and oldest_days >= STALE_DAYS:
            out.append(f"Its dependencies changed since {tag}, {oldest_days} days ago: a release "
                       "is due.")
    for repo, version in behind:
        out.append(f"{repo} builds against {version}, older than {tag}.")
    return out


def users(library, tag, workspace):
    """(repo, version) of the cluster's repos that name an older version of the library than its
    last tag."""
    if tag is None:
        return []
    settings = workspace / "cluster-build" / "settings.gradle"
    repos = cluster_repos(settings.read_text()) if settings.is_file() else None
    out = []
    for build_file in sorted(workspace.glob("*/build.gradle")):
        if repos is not None and build_file.parent.name not in repos:
            continue
        for artifact, version in blantz_deps(build_file.read_text()):
            if artifact == library and older(version, tag[1:]):
                out.append((build_file.parent.name, version))
    return out


def look(library, now=None, opener=urllib.request.urlopen):
    repo_dir = WORKSPACE / library
    git(repo_dir, "fetch", "-q", "--tags", "origin")
    tag = last_tag(repo_dir, "origin/master")
    if not tag:
        return due(library, None, 0, 0, True, [])
    now = now or time.time()
    stamps = git(repo_dir, "log", "--format=%ct", f"{tag}..origin/master", "--", "src/main").split()
    tagged = int(git(repo_dir, "log", "-1", "--format=%ct", tag))
    oldest_days = int((now - int(stamps[-1])) // 86400) if stamps else 0
    changed = dependency_lines(git(repo_dir, "show", f"{tag}:build.gradle")) != dependency_lines(
        git(repo_dir, "show", "origin/master:build.gradle"))
    if changed and not stamps:
        when = git(repo_dir, "log", "--format=%ct", f"{tag}..origin/master", "--", "build.gradle").split()
        oldest_days = int((now - int(when[-1])) // 86400) if when else 0
    still, fixed = vulnerable(scan_history(library, tagged, SCANS))
    return due(library, tag, len(stamps), oldest_days, on_central(library, tag[1:], opener),
               users(library, tag, WORKSPACE), still, fixed, changed)


def forgejo(method, path, data=None, opener=urllib.request.urlopen):
    token = TOKEN_FILE.read_text().strip()
    req = urllib.request.Request(API + path, method=method,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": "token " + token,
                                          "Content-Type": "application/json"})
    with opener(req, timeout=20) as answer:
        text = answer.read().decode()
    return json.loads(text) if text else None


def file_issue(library, lines, call=forgejo):
    """Opens, updates or closes the library's one "Release due" issue; says what it did."""
    repo = f"/repos/ai/{library}"
    found = [i for i in call("GET", f"{repo}/issues?state=open&type=issues&q={TITLE.replace(' ', '+')}")
             if i["title"] == TITLE]
    body = "\n".join(f"- {line}" for line in lines) + (
        "\n\nFrom the weekly release watch (`cluster-build/ops/release/release.py watch`); "
        "how to release is in `cluster-build/ops/release/README.md`.")
    if not lines:
        for issue in found:
            call("POST", f"{repo}/issues/{issue['number']}/comments", {"body": "Nothing is due any more."})
            call("PATCH", f"{repo}/issues/{issue['number']}", {"state": "closed"})
        return "closed" if found else "nothing due"
    if not found:
        call("POST", f"{repo}/issues", {"title": TITLE, "body": body})
        return "opened"
    if found[0]["body"] != body:
        call("PATCH", f"{repo}/issues/{found[0]['number']}", {"body": body})
        return "updated"
    return "unchanged"


def watch(file=False):
    for library in LIBRARIES:
        lines = look(library)
        print(f"{library}: " + ("; ".join(lines) if lines else "nothing due"))
        if file:
            print(f"{library}: issue {file_issue(library, lines)}")
    return 0


# ---- bump (after a release, run by a person) -------------------------------------------------

def bumped(text, library, version):
    """A build file's or a document's text with every older net.blantz:<library> version replaced
    by a release; a newer one (a snapshot ahead of it) is left alone."""
    def swap(m):
        return m.group(1) + (version if older(m.group(2), version) else m.group(2))
    return re.sub(rf"(net\.blantz:{re.escape(library)}:)(\d+\.\d+\.\d+(?:-SNAPSHOT)?)", swap, text)


def bump(library):
    tag = last_tag(WORKSPACE / library, "origin/master")
    if not tag or not on_central(library, tag[1:]):
        print(f"release {library}: no release on Maven Central to move to", file=sys.stderr)
        return 1
    repos = cluster_repos((WORKSPACE / "cluster-build" / "settings.gradle").read_text())
    for repo in repos:
        if repo == library:
            continue
        files = git(WORKSPACE / repo, "ls-files", "build.gradle", "*.md").split("\n")
        changed = []
        for name in filter(None, files):
            path = WORKSPACE / repo / name
            text = path.read_text()
            new = bumped(text, library, tag[1:])
            if new != text:
                path.write_text(new)
                changed.append(name)
        if changed:
            print(f"{repo}: net.blantz:{library}:{tag[1:]} in {', '.join(changed)}")
    print(f"release {library}: nothing is committed; check (./check-all.sh {library}), then "
          "commit and push each repo")
    return 0


# ---- release notes ---------------------------------------------------------------------------

ROUTINE = re.compile(r"^(Release \S+ \d|Back to snapshots)")


def notes_text(library, tag, previous, subjects, java):
    """The notes of one release: how to depend on it, what Java it needs, what changed."""
    version = tag[1:]
    # Without the routine commits, and without our own issue numbers: the notes are public.
    changes = [re.sub(r"\s*\((?:[\w-]+)?#\d+(?:, (?:[\w-]+)?#\d+)*\)$", "", s)
               for s in subjects if not ROUTINE.match(s)]
    lines = [f"`net.blantz:{library}:{version}` on Maven Central"
             + (f", for Java {java} and newer." if java else "."),
             "", "```groovy", f"implementation 'net.blantz:{library}:{version}'", "```", "",
             f"Changes since {previous}:" if previous else "First release."]
    if previous:
        lines += [f"- {s}" for s in changes] or ["- none in the code"]
    return "\n".join(lines) + "\n"


def notes(library, tag=None):
    repo_dir = WORKSPACE / library
    tag = tag or last_tag(repo_dir, "origin/master")
    if not tag:
        return None, ""
    previous = last_tag(repo_dir, f"{tag}^")
    subjects = git(repo_dir, "log", "--reverse", "--format=%s", f"{previous}..{tag}").split("\n") \
        if previous else []
    build = git(repo_dir, "show", f"{tag}:build.gradle")
    java = (re.search(r"options\.release\s*=\s*(\d+)", build)
            or re.search(r"targetCompatibility\s*=\s*JavaVersion\.VERSION_(\d+)", build))
    return tag, notes_text(library, tag, previous, [s for s in subjects if s],
                           java.group(1) if java else None)


def github(method, path, data=None, opener=urllib.request.urlopen):
    """(status, answer) of one call to the GitHub mirror's API; 404 is an answer, not an error."""
    req = urllib.request.Request(GITHUB + path, method=method,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": "Bearer " + GITHUB_TOKEN.read_text().strip(),
                                          "Accept": "application/vnd.github+json"})
    try:
        with opener(req, timeout=30) as answer:
            text = answer.read().decode()
            return answer.status, json.loads(text) if text else None
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return 404, None
        raise


def announce_one(library, tag, body, central, call=github, dry_run=False):
    """Puts one release's notes on the GitHub mirror; says what it did. Never before the version
    is on Central, never for a tag the mirror doesn't have (GitHub would make the tag itself, on
    the wrong commit), and never twice."""
    if not central:
        return "not on Maven Central yet"
    if call("GET", f"/{library}/git/ref/tags/{tag}")[0] != 200:
        return "the mirror doesn't have the tag yet"
    if call("GET", f"/{library}/releases/tags/{tag}")[0] == 200:
        return "already there"
    if dry_run:
        return "would post"
    call("POST", f"/{library}/releases", {"tag_name": tag, "name": f"{library} {tag[1:]}", "body": body})
    return "posted"


def announce(dry_run=False):
    for library in LIBRARIES:
        tag, body = notes(library)
        if not tag:
            print(f"{library}: no release")
            continue
        print(f"{library} {tag}: "
              + announce_one(library, tag, body, on_central(library, tag[1:]), dry_run=dry_run))
    return 0


def main(argv):
    if len(argv) == 3 and argv[0] == "prepare" and argv[1] in LIBRARIES:
        return prepare(argv[1], argv[2])
    if len(argv) == 2 and argv[0] == "next" and argv[1] in LIBRARIES:
        return to_next(argv[1])
    if len(argv) == 3 and argv[0] == "verify":
        return verify(argv[1], argv[2])
    if len(argv) == 2 and argv[0] == "deployment":
        return await_deployment(argv[1])
    if len(argv) == 2 and argv[0] == "bump" and argv[1] in LIBRARIES:
        return bump(argv[1])
    if len(argv) in (2, 3) and argv[0] == "notes" and argv[1] in LIBRARIES:
        print(notes(argv[1], *argv[2:])[1], end="")
        return 0
    if argv and argv[0] == "announce" and argv[1:] in ([], ["--dry-run"]):
        return announce(dry_run=argv[1:] == ["--dry-run"])
    if argv and argv[0] == "watch" and argv[1:] in ([], ["--file"]):
        return watch(file=argv[1:] == ["--file"])
    print(__doc__.strip(), file=sys.stderr)
    print(f"\nLibraries: {', '.join(LIBRARIES)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
