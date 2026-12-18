#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""After the import: GitHub push mirrors (master only) and git-agent's forks. See CUTOVER.md.

  mirrors   For each repo in mapping.tsv whose checkout under ~/git has a `github` remote, add a
            Forgejo push mirror to that GitHub repo that pushes only `master` (--branch), on
            every push and every 8 h. Needs FORGEJO_TOKEN (brian) and GITHUB_TOKEN (a GitHub
            fine-grained token with Contents: read and write on those repos).
  forks     For each repo git-agent works on (--repo, repeatable; default: the ones in
            git-agent's application.properties), fork the repo into git-agent/<name> as the
            git-agent user. Its access comes from the ai org's git-agent team (Write on all
            repositories, PULL_REQUESTS.md phase A step 3). Uses git-agent's token: GIT_AGENT_TOKEN,
            else the file --git-agent-token-file (default ~/ai-env/git-agent/forgejo-token).
  labels    Create the ai organization's labels git-agent's PR flow uses (PULL_REQUESTS.md
            phase A step 7). Uses a token with write:organization: FORGEJO_ISSUES_TOKEN, else the
            file --issues-token-file (default ~/.config/forgejo/issues-token).
  protect   On every repo of the ai organization that has the check workflow, protect master (phase A step 8): merging a PR
            needs the check --context to pass; direct pushes stay allowed for --push-user (and so
            the GitHub mirror is unaffected). A master already protected with another required
            check gets --context instead (the check's name changed with the workflow's event,
            cluster-build#43). Needs a repo-admin token: FORGEJO_TOKEN, else the file
            --admin-token-file (default ~/.config/forgejo/admin-token).

All are dry runs unless --apply, and skip what already exists.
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
    agent = Forgejo(a.forgejo_url, token_from("GIT_AGENT_TOKEN", a.git_agent_token_file))
    wanted = {n.lower() for n in (a.repo or agent_repos(a.git_agent_properties))}
    for full in load_mapping(a.mapping):
        owner, name = full.split("/", 1)
        if name.lower() not in wanted:
            continue
        status, _ = agent.call("GET", f"/repos/{a.agent_user}/{name}")
        if status == 200:
            print(f"  skip   {a.agent_user}/{name} (fork exists)")
            continue
        print(f"  {'fork ' if a.apply else 'would'} {full} → {a.agent_user}/{name}")
        if a.apply:
            status, answer = agent.call("POST", f"/repos/{full}/forks", {})
            if status != 202:
                print(f"  FAILED fork {full} ({status}): {answer}")


def token_from(var, path):
    """A token from the environment, else from a file (mode 600); never printed."""
    value = os.environ.get(var)
    if not value and path and os.path.isfile(os.path.expanduser(path)):
        with open(os.path.expanduser(path)) as f:
            value = f.read().strip()
    if not value:
        sys.exit(f"Set {var} or put the token in {path}.")
    return value


# The labels git-agent's PR flow reads and sets: name → (colour, description).
LABELS = {
    "git-agent": ("0e8a16", "Work for git-agent: an issue it should do (add when ready), or a PR it opened"),
    "in-progress": ("1d76db", "git-agent is working on this issue now"),
    "pr-open": ("5319e7", "git-agent opened a pull request for this issue"),
    "ci-failing": ("b60205", "The pull request's newest check failed"),
    "needs-you": ("fbca04", "Waiting on Brian (a setting, a decision, a manual step)"),
}


def labels(a):
    fj = Forgejo(a.forgejo_url, token_from("FORGEJO_ISSUES_TOKEN", a.issues_token_file))
    status, existing = fj.call("GET", f"/orgs/{a.org}/labels?limit=100")
    if status != 200:
        sys.exit(f"Cannot list {a.org}'s labels ({status}): {existing}")
    have = {label["name"] for label in existing}
    for name, (color, description) in LABELS.items():
        if name in have:
            print(f"  skip   {name} (exists)")
            continue
        print(f"  {'create' if a.apply else 'would '} {name}")
        if a.apply:
            status, answer = fj.call("POST", f"/orgs/{a.org}/labels",
                                     {"name": name, "color": color, "description": description})
            if status != 201:
                print(f"  FAILED {name} ({status}): {answer}")


def protect(a):
    fj = Forgejo(a.forgejo_url, token_from("FORGEJO_TOKEN", a.admin_token_file))
    rule = {
        "rule_name": a.protected_branch,
        "enable_status_check": True,
        "status_check_contexts": [a.context],
        "enable_push": True,
        "enable_push_whitelist": True,
        "push_whitelist_usernames": [a.push_user],
    }
    status, repos = fj.call("GET", f"/orgs/{a.org}/repos?limit=100")
    if status != 200:
        sys.exit(f"Cannot list the {a.org} organization's repos ({status}): {repos}")
    for full in sorted(r["full_name"] for r in repos if not r.get("archived")):
        # A repo without the check workflow would never get the status it is made to wait for.
        status, _ = fj.call("GET", f"/repos/{full}/contents/.forgejo/workflows/check.yml")
        if status != 200:
            print(f"  skip   {full} (no .forgejo/workflows/check.yml)")
            continue
        status, existing = fj.call("GET", f"/repos/{full}/branch_protections")
        if status != 200:
            print(f"  FAILED {full}: cannot read its branch protections ({status}): {existing}")
            continue
        action, body = protect_step(existing, a.protected_branch, a.context, rule)
        if action == "skip":
            print(f"  skip   {full} ({a.protected_branch} is protected, needs {a.context})")
            continue
        if action == "update":
            print(f"  {'update ' if a.apply else 'would  '} {full}:{a.protected_branch} "
                  f"needs {a.context} (was {body['was']})")
            if a.apply:
                status, answer = fj.call(
                    "PATCH", f"/repos/{full}/branch_protections/{a.protected_branch}",
                    {"enable_status_check": True, "status_check_contexts": [a.context]})
                if status != 200:
                    print(f"  FAILED {full} ({status}): {answer}")
            continue
        print(f"  {'protect' if a.apply else 'would  '} {full}:{a.protected_branch}")
        if a.apply:
            status, answer = fj.call("POST", f"/repos/{full}/branch_protections", rule)
            if status != 201:
                print(f"  FAILED {full} ({status}): {answer}")


def protect_step(existing, branch, context, rule):
    """What a repo needs: ("skip", None) when the branch's rule already requires just this check,
    ("update", {"was": ...}) when it requires something else, ("create", rule) with no rule."""
    for p in existing or []:
        if p.get("rule_name") == branch:
            was = p.get("status_check_contexts") or []
            if p.get("enable_status_check") and was == [context]:
                return "skip", None
            return "update", {"was": ", ".join(was) or "no check"}
    return "create", rule


def need(var):
    value = os.environ.get(var)
    if not value:
        sys.exit(f"Set {var}.")
    return value


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["mirrors", "forks", "labels", "protect"])
    p.add_argument("--mapping", default="mapping.tsv")
    p.add_argument("--forgejo-url", default="http://synology.blantz.net:3000",
                   help="plain HTTP on the LAN: Python rejects the self-signed HTTPS certificate on :3443")
    p.add_argument("--root", default=os.path.expanduser("~/git"))
    p.add_argument("--branch", default="master", help="mirrors: the branch filter (comma separated)")
    p.add_argument("--github-user", default="blantz777")
    p.add_argument("--agent-user", default="git-agent")
    p.add_argument("--git-agent-token-file", default="~/ai-env/git-agent/forgejo-token")
    p.add_argument("--issues-token-file", default="~/.config/forgejo/issues-token")
    p.add_argument("--org", default="ai")
    p.add_argument("--admin-token-file", default="~/.config/forgejo/admin-token")
    p.add_argument("--protected-branch", default="master")
    p.add_argument("--context", default="check / check (pull_request_target)",
                   help="protect: the status check a PR must pass")
    p.add_argument("--push-user", default="brian", help="protect: who may still push directly")
    p.add_argument("--repo", action="append", help="forks: limit to these repo names (repeatable)")
    p.add_argument("--git-agent-properties", default=os.path.expanduser(
        "~/git/ai/git-agent/src/main/resources/application.properties"))
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    {"mirrors": mirrors, "forks": forks, "labels": labels, "protect": protect}[a.command](a)


if __name__ == "__main__":
    main()
