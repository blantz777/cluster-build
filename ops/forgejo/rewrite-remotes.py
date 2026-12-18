#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Point local clones at Forgejo instead of GitBlit, using migrate-gitblit.py's mapping.tsv.

Dry run by default (prints every change); --apply makes them. It changes:
  - every checkout under --root (default ~/git) whose remotes point at GitBlit
    (ssh://<user>@<host>:29418/<path>.git, or the `gitblit` ssh alias): the URL becomes
    ssh://git@<host>:2222/<owner>/<name>.git. Remote names stay (origin stays origin), so
    branches keep tracking what they tracked;
  - git-agent's bare caches and included-build clones under --git-agent-workspace (their
    `origin`), so its next fetch goes to Forgejo;
and prints the git-agent properties and ~/.ssh/config lines to update by hand.

A remote whose GitBlit path isn't in mapping.tsv is reported and left alone.

  ./rewrite-remotes.py --mapping mapping.tsv            # see what would change
  ./rewrite-remotes.py --mapping mapping.tsv --apply    # change it
"""

import argparse
import os
import re
import subprocess
import sys

SKIP_DIRS = {"node_modules", "build", ".gradle", ".ua", "dist", "target"}


def load_mapping(path):
    mapping = {}
    with open(path) as f:
        next(f)  # header
        for line in f:
            cols = line.rstrip("\n").split("\t")
            if len(cols) >= 2:
                mapping[cols[0].lower()] = cols[1]
    return mapping


def git(path, *args):
    out = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    return out.stdout if out.returncode == 0 else None


def checkouts(root):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".claude")]
        if ".git" in dirs or ".git" in files:
            yield dirpath
            dirs[:] = [d for d in dirs if d != ".git"]


def bare_repos(workspace):
    for sub in ("repos", "included"):
        base = os.path.join(workspace, sub)
        if os.path.isdir(base):
            for name in sorted(os.listdir(base)):
                yield os.path.join(base, name)


def new_url(url, gitblit_hosts, mapping, host, port):
    """The Forgejo URL for a GitBlit URL, (None, reason) when it isn't one or isn't mapped."""
    m = re.match(r"^ssh://(?:[^@/]+@)?([^:/]+):29418/(.+?)/?$", url)
    if m and m.group(1).lower() in gitblit_hosts:
        path = m.group(2)
    else:
        m = re.match(r"^(?:ssh://)?gitblit[:/](.+?)/?$", url)  # the `Host gitblit` alias
        if not m:
            return None, None
        path = m.group(1)
    if not path.endswith(".git"):
        path += ".git"
    target = mapping.get(path.lower())
    if not target:
        return None, f"{path} is not in the mapping"
    return f"ssh://git@{host}:{port}/{target}.git", None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mapping", required=True)
    p.add_argument("--root", default=os.path.expanduser("~/git"))
    p.add_argument("--git-agent-workspace", default=os.path.expanduser("~/ai-env/git-agent-workspace"))
    p.add_argument("--gitblit-host", action="append", default=["synology.blantz.net"],
                   help="host names GitBlit answered on (repeatable)")
    p.add_argument("--forgejo-host", default="synology.blantz.net")
    p.add_argument("--forgejo-ssh-port", default="2222")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()

    mapping = load_mapping(a.mapping)
    hosts = {h.lower() for h in a.gitblit_host}
    changed = unmapped = 0
    places = [(c, "checkout") for c in checkouts(a.root)]
    places += [(b, "git-agent") for b in bare_repos(a.git_agent_workspace)]
    agent_props = {}
    for path, kind in places:
        remotes = git(path, "remote")
        for remote in (remotes or "").split():
            url = (git(path, "remote", "get-url", remote) or "").strip()
            target, problem = new_url(url, hosts, mapping, a.forgejo_host, a.forgejo_ssh_port)
            if problem:
                print(f"  SKIP  {path} {remote}: {problem}")
                unmapped += 1
            if not target:
                continue
            print(f"  {'set ' if a.apply else 'would'} {path} {remote}: {url} → {target}")
            if kind == "git-agent" and os.path.basename(os.path.dirname(path)) == "repos":
                agent_props[os.path.basename(path)[: -len(".git")]] = target
            if a.apply:
                if git(path, "remote", "set-url", remote, target) is None:
                    sys.exit(f"git remote set-url failed in {path}")
            changed += 1

    print(f"\n{changed} remote(s) {'changed' if a.apply else 'to change'}, {unmapped} skipped")
    if agent_props:
        print("\ngit-agent: replace the git-agent.repos.* lines in "
              "git-agent/src/main/resources/application.properties with:")
        for name in sorted(agent_props, key=str.lower):
            print(f"  git-agent.repos.{name}={agent_props[name]}")
        print(f"  git-agent.new-repo-url-template=ssh://git@{a.forgejo_host}:{a.forgejo_ssh_port}/brian/{{name}}.git")
    print(f"""
~/.ssh/config: add (and drop `Host gitblit` once GitBlit is gone):
  Host forgejo
      Hostname {a.forgejo_host}
      Port {a.forgejo_ssh_port}
      User git
      IdentityFile ~/.ssh/id_ed25519""")


if __name__ == "__main__":
    main()
