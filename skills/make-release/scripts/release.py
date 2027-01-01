#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Helpers for releasing a program of ours (an MCP server with its own build), as the make-release
skill describes. It pushes nothing and tags nothing.

    release.py preflight <repo dir> <tag>
        Is the checkout ready to be tagged: clean, on master, pushed, CI green, tag unused.
    release.py sums <file>... [--out SHA256SUMS]
        Write the checksums of the files to attach, in `shasum -a 256` form.
    release.py page --repo R --tag T --title "..." --notes-file F --asset A... --token-file P
                    [--prerelease] [--dry-run]
        Make the Forgejo release page for a tag that is already pushed and attach the files.
    release.py verify --repo R --tag T
        Download what a Forgejo release page holds and compare it with its own checksums.

`page` needs a token that may write to the repository, and has no default: the only one on this
machine is the administrator's, which the user approves for each release. `preflight` and `verify`
read with ~/.config/forgejo/read-token. No token is ever printed.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

API = os.environ.get("RELEASE_FORGEJO_API", "http://synology.blantz.net:3000/api/v1")
OWNER = os.environ.get("RELEASE_FORGEJO_OWNER", "ai")
READ_TOKEN_FILE = os.environ.get("RELEASE_READ_TOKEN_FILE", "~/.config/forgejo/read-token")


class Refused(Exception):
    """Something is not ready; the message says what."""


class Forgejo:
    def __init__(self, token, opener=urllib.request.urlopen):
        self.token = token
        self.opener = opener

    def send(self, method, path, data=None, content_type="application/json"):
        url = path if path.startswith("http") else API + path
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", "token " + self.token)
        if data is not None:
            req.add_header("Content-Type", content_type)
        with self.opener(req, timeout=300) as resp:
            return resp.read()

    def call(self, method, path, body=None):
        raw = self.send(method, path, None if body is None else json.dumps(body).encode())
        return json.loads(raw) if raw else {}

    def get_or_none(self, path):
        try:
            return self.call("GET", path)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def upload(self, repo, release_id, path):
        """One file as a release asset (multipart, field `attachment`)."""
        boundary = uuid.uuid4().hex
        head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"attachment\"; "
                f"filename=\"{path.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n")
        data = head.encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        name = urllib.parse.quote(path.name)
        raw = self.send("POST", f"/repos/{OWNER}/{repo}/releases/{release_id}/assets?name={name}",
                        data, f"multipart/form-data; boundary={boundary}")
        return json.loads(raw)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def sums_text(paths):
    names = [p.name for p in paths]
    if len(set(names)) != len(names):
        raise Refused("two files have the same name")
    return "".join(f"{sha256(p.read_bytes())}  {p.name}\n" for p in paths)


def parse_sums(text):
    """`<hex>  <name>` lines (shasum form) to {name: hex}."""
    out = {}
    for row in text.splitlines():
        parts = row.split()
        if len(parts) == 2 and len(parts[0]) == 64:
            out[parts[1].lstrip("*")] = parts[0].lower()
    return out


def git(repo_dir, *args, run=subprocess.run):
    done = run(["git", "-C", str(repo_dir), *args], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def preflight(repo_dir, tag, forgejo, run=subprocess.run, out=print):
    """Every reason the checkout cannot be tagged yet; empty when it can."""
    problems = []
    if not tag.startswith("v") or not tag[1:2].isdigit():
        problems.append(f"the tag '{tag}' is not v<version>")
    name = Path(git(repo_dir, "remote", "get-url", "origin", run=run)).name.removesuffix(".git")
    if git(repo_dir, "status", "--porcelain", run=run):
        problems.append("the checkout has uncommitted changes")
    branch = git(repo_dir, "rev-parse", "--abbrev-ref", "HEAD", run=run)
    if branch != "master":
        problems.append(f"the checkout is on '{branch}', not master")
    git(repo_dir, "fetch", "--quiet", "--tags", "origin", run=run)
    head = git(repo_dir, "rev-parse", "HEAD", run=run)
    if head != git(repo_dir, "rev-parse", "origin/master", run=run):
        problems.append("HEAD is not what origin/master has (push, or pull, first)")
    if git(repo_dir, "tag", "--list", tag, run=run):
        problems.append(f"the tag {tag} exists already")
    status = forgejo.get_or_none(f"/repos/{OWNER}/{name}/commits/{head}/status") or {}
    state = status.get("state") or "none"
    if state != "success":
        problems.append(f"CI for {head[:7]} is '{state}', not success")
    out(f"{OWNER}/{name} at {head[:7]} for {tag}:")
    for p in problems:
        out(f"  NOT READY: {p}")
    if not problems:
        last = git(repo_dir, "tag", "--sort=-creatordate", run=run).splitlines()
        out("  ready to tag" + (f" (last tag {last[0]})" if last else " (the first tag)"))
    return problems


def page(forgejo, repo, tag, title, notes, assets, prerelease=False, dry_run=False, out=print):
    if not notes.strip():
        raise Refused("the release notes are empty")
    missing = [str(a) for a in assets if not a.is_file()]
    if missing:
        raise Refused(f"no such file: {', '.join(missing)}")
    if not assets:
        raise Refused("a release page needs its files (--asset)")
    sums_text(assets)  # refuses two files of one name
    q = urllib.parse.quote(tag, safe="")
    if forgejo.get_or_none(f"/repos/{OWNER}/{repo}/tags/{q}") is None:
        raise Refused(f"{OWNER}/{repo} has no tag {tag}: push the tag first")
    if forgejo.get_or_none(f"/repos/{OWNER}/{repo}/releases/tags/{q}") is not None:
        raise Refused(f"{OWNER}/{repo} has a release page for {tag} already")
    if dry_run:
        out(f"would make the release page {OWNER}/{repo} {tag}: {title}"
            + (" (pre-release)" if prerelease else ""))
        for a in assets:
            out(f"  {a.name}  {a.stat().st_size} bytes  {sha256(a.read_bytes())}")
        return None
    made = forgejo.call("POST", f"/repos/{OWNER}/{repo}/releases",
                        {"tag_name": tag, "name": title, "body": notes, "prerelease": prerelease})
    out(f"release page {made['html_url']}")
    for a in assets:
        forgejo.upload(repo, made["id"], a)
        out(f"  attached {a.name}")
    return made


def verify(forgejo, repo, tag, out=print):
    """Downloads every file of the page and compares it with the page's own checksum files."""
    q = urllib.parse.quote(tag, safe="")
    release = forgejo.get_or_none(f"/repos/{OWNER}/{repo}/releases/tags/{q}")
    if release is None:
        raise Refused(f"{OWNER}/{repo} has no release page for {tag}")
    files = {a["name"]: forgejo.send("GET", a["browser_download_url"])
             for a in release["assets"]}
    expected = {}
    for name, data in files.items():
        if name == "SHA256SUMS":
            expected.update(parse_sums(data.decode()))
        elif name.endswith(".sha256"):
            got = parse_sums(data.decode()) or {name[:-7]: data.decode().split()[0].lower()}
            expected.update(got)
    bad = 0
    for name in sorted(files):
        if name == "SHA256SUMS" or name.endswith(".sha256"):
            continue
        if name not in expected:
            out(f"  NO CHECKSUM  {name}")
            bad += 1
        elif sha256(files[name]) != expected[name]:
            out(f"  MISMATCH     {name}")
            bad += 1
        else:
            out(f"  ok           {name}")
    for name in sorted(set(expected) - set(files)):
        out(f"  MISSING      {name}")
        bad += 1
    if not expected:
        raise Refused("the page has no SHA256SUMS or .sha256 file")
    if bad:
        raise Refused(f"{bad} file(s) of {OWNER}/{repo} {tag} do not check out")
    return len(files)


def read_token(path):
    p = Path(path).expanduser()
    try:
        return p.read_text().strip()
    except OSError as e:
        raise Refused(f"cannot read the token file {p}: {e.strerror}") from e


def parser():
    p = argparse.ArgumentParser(description="Helpers for a release of one of our programs.")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("preflight")
    f.add_argument("repo_dir")
    f.add_argument("tag")
    s = sub.add_parser("sums")
    s.add_argument("files", nargs="+")
    s.add_argument("--out", default="SHA256SUMS")
    g = sub.add_parser("page")
    g.add_argument("--repo", required=True)
    g.add_argument("--tag", required=True)
    g.add_argument("--title", required=True)
    g.add_argument("--notes-file", required=True)
    g.add_argument("--asset", action="append", default=[])
    g.add_argument("--token-file", required=True)
    g.add_argument("--prerelease", action="store_true")
    g.add_argument("--dry-run", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--repo", required=True)
    v.add_argument("--tag", required=True)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.cmd == "sums":
            text = sums_text([Path(f) for f in args.files])
            Path(args.out).write_text(text)
            print(text, end="")
        elif args.cmd == "preflight":
            return 1 if preflight(args.repo_dir, args.tag, Forgejo(read_token(READ_TOKEN_FILE))) else 0
        elif args.cmd == "page":
            page(Forgejo(read_token(args.token_file)), args.repo, args.tag, args.title,
                 Path(args.notes_file).expanduser().read_text(), [Path(a) for a in args.asset],
                 args.prerelease, args.dry_run)
        elif args.cmd == "verify":
            verify(Forgejo(read_token(READ_TOKEN_FILE)), args.repo, args.tag)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    except urllib.error.HTTPError as e:
        print(f"Forgejo answered {e.code} for {e.url}: {e.read().decode(errors='replace')[:300]}",
              file=sys.stderr)
        return 2
    except urllib.error.URLError as e:
        print(f"cannot reach Forgejo at {API}: {e.reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
