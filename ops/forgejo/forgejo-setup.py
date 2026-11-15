#!/usr/bin/env python3
"""After the import: GitHub push mirrors (master only) and git-agent's forks. See CUTOVER.md.

  mirrors   For each repo in mapping.tsv whose checkout under ~/git has a `github` remote, add a
            Forgejo push mirror to that GitHub repo that pushes only `master` (--branch), on
            every push and every 8 h. Needs FORGEJO_TOKEN (brian) and GITHUB_TOKEN (a GitHub
            fine-grained token with Contents: read and write on those repos).
  forks     For each repo git-agent works on (--repo, repeatable; default: the ones in
            git-agent's application.properties), give the git-agent user read access and fork
            the repo into git-agent/<name>. Needs FORGEJO_TOKEN (brian) and
            GIT_AGENT_TOKEN (the git-agent user's token). Only useful once git-agent pushes its
            proposal branches to its fork (CUTOVER.md phase 3).

Both are dry runs unless --apply, and skip what already exists.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request


class Forgejo:
    def __init__(self, url, token):
        self.base = url.rstrip("/") + "/api/v1"
        self.token = token

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", "token " + self.token)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw) if raw else None
            except ValueError:
                return e.code, {"message": raw.decode(errors="replace")[:300]}


def load_mapping(path):
    with open(path) as f:
        next(f)
        return [line.rstrip("\n").split("\t")[1] for line in f if "\t" in line]


def github_remotes(root):
    """Forgejo repo name (lower case) → GitHub https URL, from checkouts' `github` remotes."""
    found = {}
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {"node_modules", "build", ".gradle", ".ua"}]
        if ".git" in dirs or ".git" in files:
            out = subprocess.run(["git", "-C", dirpath, "remote", "get-url", "github"],
                                 capture_output=True, text=True)
            origin = subprocess.run(["git", "-C", dirpath, "remote", "get-url", "origin"],
                                    capture_output=True, text=True).stdout.strip()
            if out.returncode == 0 and origin:
                m = re.search(r"github\.com[:/](.+?)(?:\.git)?/?$", out.stdout.strip())
                name = re.sub(r"\.git$", "", origin.rstrip("/").rsplit("/", 1)[-1]).lower()
                if m:
                    found[name] = f"https://github.com/{m.group(1)}.git"
            dirs[:] = [d for d in dirs if d != ".git"]
    return found


def mirrors(a):
    fj = Forgejo(a.forgejo_url, need("FORGEJO_TOKEN"))
    gh_token = need("GITHUB_TOKEN") if a.apply else os.environ.get("GITHUB_TOKEN", "")
    targets = github_remotes(a.root)
    for full in load_mapping(a.mapping):
        gh = targets.get(full.split("/", 1)[1].lower())
        if not gh:
            continue
        status, existing = fj.call("GET", f"/repos/{full}/push_mirrors")
        if status == 200 and any(m.get("remote_address", "").rstrip("/") == gh.rstrip("/")
                                 for m in existing or []):
            print(f"  skip   {full} → {gh} (mirror exists)")
            continue
        print(f"  {'add  ' if a.apply else 'would'} {full} → {gh} (branch {a.branch})")
        if a.apply:
            status, answer = fj.call("POST", f"/repos/{full}/push_mirrors", {
                "remote_address": gh,
                "remote_username": a.github_user,
                "remote_password": gh_token,
                "interval": "8h0m0s",
                "sync_on_commit": True,
                "branch_filter": a.branch,
            })
            if status not in (200, 201):
                print(f"  FAILED {full} ({status}): {answer}")


def agent_repos(props_path):
    names = []
    with open(props_path) as f:
        for line in f:
            m = re.match(r"^git-agent\.repos\.([^=]+)=", line.strip())
            if m:
                names.append(m.group(1))
    return names


def forks(a):
    admin = Forgejo(a.forgejo_url, need("FORGEJO_TOKEN"))
    agent = Forgejo(a.forgejo_url, need("GIT_AGENT_TOKEN")) if a.apply else None
    wanted = {n.lower() for n in (a.repo or agent_repos(a.git_agent_properties))}
    for full in load_mapping(a.mapping):
        owner, name = full.split("/", 1)
        if name.lower() not in wanted:
            continue
        status, _ = admin.call("GET", f"/repos/{a.agent_user}/{name}")
        if status == 200:
            print(f"  skip   {a.agent_user}/{name} (fork exists)")
            continue
        print(f"  {'fork ' if a.apply else 'would'} {full} → {a.agent_user}/{name}")
        if a.apply:
            status, answer = admin.call("PUT", f"/repos/{full}/collaborators/{a.agent_user}",
                                        {"permission": "read"})
            if status not in (204, 200):
                print(f"  FAILED read access on {full} ({status}): {answer}")
                continue
            status, answer = agent.call("POST", f"/repos/{full}/forks", {})
            if status != 202:
                print(f"  FAILED fork {full} ({status}): {answer}")


def need(var):
    value = os.environ.get(var)
    if not value:
        sys.exit(f"Set {var}.")
    return value


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["mirrors", "forks"])
    p.add_argument("--mapping", default="mapping.tsv")
    p.add_argument("--forgejo-url", default="http://synology.blantz.net:3000",
                   help="plain HTTP on the LAN: Python rejects the self-signed HTTPS certificate on :3443")
    p.add_argument("--root", default=os.path.expanduser("~/git"))
    p.add_argument("--branch", default="master", help="mirrors: the branch filter (comma separated)")
    p.add_argument("--github-user", default="blantz777")
    p.add_argument("--agent-user", default="git-agent")
    p.add_argument("--repo", action="append", help="forks: limit to these repo names (repeatable)")
    p.add_argument("--git-agent-properties", default=os.path.expanduser(
        "~/git/ai/git-agent/src/main/resources/application.properties"))
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    {"mirrors": mirrors, "forks": forks}[a.command](a)


if __name__ == "__main__":
    main()
