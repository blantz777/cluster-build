#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Files an issue on the cluster's Forgejo, the way the file-issue skill describes.

    issue.py repos                         the ai organization's repos
    issue.py labels                        the organization's labels, with what each means
    issue.py find <words...>               open and closed issues that match, across the org
    issue.py new --repo R --title T --label L [--label L2] --body-file F [--dry-run] [--queue]
    issue.py comment --repo R --number N --body-file F [--dry-run]

--body-file - reads the text from standard input. `new` refuses a repo or label that does not
exist, a title that an open issue in that repo already has, and the labels that start a machine
(git-agent, auto) unless --queue is given. --dry-run reads Forgejo and prints what it would send.

The token is read from ~/.config/forgejo/issues-token and never printed.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = os.environ.get("ISSUE_FORGEJO_API", "http://synology.blantz.net:3000/api/v1")
OWNER = os.environ.get("ISSUE_FORGEJO_OWNER", "ai")
TOKEN_FILE = os.environ.get("ISSUE_TOKEN_FILE", "~/.config/forgejo/issues-token")

# Labels that make a program act on the issue; see SKILL.md.
QUEUE_LABELS = {"git-agent", "auto"}
# Labels that programs set themselves; an issue is never filed with one.
MACHINE_LABELS = {"in-progress", "pr-open", "ci-failing", "git-agent-review", "dependencies",
                  "mutation-testing"}


class Refused(Exception):
    """The request is wrong in a way the caller can fix; the message says how."""


class Forgejo:
    def __init__(self, token, opener=urllib.request.urlopen):
        self.token = token
        self.opener = opener

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(API + path, data=data, method=method)
        req.add_header("Authorization", "token " + self.token)
        req.add_header("Content-Type", "application/json")
        with self.opener(req, timeout=30) as resp:
            raw = resp.read()
        return json.loads(raw) if raw else {}

    def pages(self, path):
        """Every item of a listed resource (Forgejo pages at 50)."""
        out, page = [], 1
        sep = "&" if "?" in path else "?"
        while True:
            got = self.call("GET", f"{path}{sep}limit=50&page={page}")
            out.extend(got)
            if len(got) < 50:
                return out
            page += 1

    def repos(self):
        return sorted(r["name"] for r in self.pages(f"/orgs/{OWNER}/repos"))

    def labels(self):
        return sorted(self.pages(f"/orgs/{OWNER}/labels"), key=lambda l: l["name"])

    def find(self, words, state="all"):
        q = urllib.parse.urlencode({"q": words, "owner": OWNER, "state": state, "type": "issues"})
        return self.pages("/repos/issues/search?" + q)

    def open_titles(self, repo):
        return {i["title"].strip().lower(): i
                for i in self.pages(f"/repos/{OWNER}/{repo}/issues?state=open&type=issues")}


def line(issue):
    repo = issue.get("repository", {}).get("name", "?")
    labels = ",".join(l["name"] for l in issue.get("labels") or [])
    return f"{OWNER}/{repo}#{issue['number']} [{issue['state']}] {issue['title']}" + (
        f" ({labels})" if labels else "") + f"\n    {issue['html_url']}"


def real_repo(forgejo, name):
    """The repo's name as Forgejo spells it (Ai-router, not ai-router)."""
    repos = forgejo.repos()
    for r in repos:
        if r.lower() == name.lower():
            return r
    raise Refused(f"no repo {OWNER}/{name}; the repos are: {' '.join(repos)}")


def label_ids(forgejo, names, queue):
    known = {l["name"]: l["id"] for l in forgejo.labels()}
    if not names:
        raise Refused("an issue needs at least one label; see `issue.py labels`")
    ids = []
    for name in names:
        if name not in known:
            raise Refused(f"no label '{name}'; the labels are: {' '.join(sorted(known))}")
        if name in MACHINE_LABELS:
            raise Refused(f"label '{name}' is set by a program, not when filing")
        if name in QUEUE_LABELS and not queue:
            raise Refused(f"label '{name}' starts a program on this issue; add --queue only when "
                          "the user asked for that")
        ids.append(known[name])
    return ids


def new_issue(forgejo, repo, title, labels, body, queue=False, dry_run=False, out=print):
    title = title.strip()
    if not title:
        raise Refused("the title is empty")
    if not body.strip():
        raise Refused("the body is empty")
    repo = real_repo(forgejo, repo)
    ids = label_ids(forgejo, labels, queue)
    same = forgejo.open_titles(repo).get(title.lower())
    if same:
        raise Refused(f"{OWNER}/{repo}#{same['number']} is open with this title: "
                      f"{same['html_url']}\ncomment on it instead (issue.py comment)")
    if dry_run:
        out(f"would file in {OWNER}/{repo}: {title}")
        out(f"labels: {', '.join(labels)}")
        out(body.rstrip())
        return None
    made = forgejo.call("POST", f"/repos/{OWNER}/{repo}/issues",
                        {"title": title, "body": body, "labels": ids})
    out(f"filed {OWNER}/{repo}#{made['number']}: {title}")
    out(made["html_url"])
    out("Not on the project board yet: tell the user to add "
        f"{OWNER}/{repo}#{made['number']} to the board.")
    return made


def comment(forgejo, repo, number, body, dry_run=False, out=print):
    if not body.strip():
        raise Refused("the comment is empty")
    repo = real_repo(forgejo, repo)
    issue = forgejo.call("GET", f"/repos/{OWNER}/{repo}/issues/{number}")
    if dry_run:
        out(f"would comment on {OWNER}/{repo}#{number} ({issue['title']}):")
        out(body.rstrip())
        return None
    made = forgejo.call("POST", f"/repos/{OWNER}/{repo}/issues/{number}/comments", {"body": body})
    out(f"commented on {OWNER}/{repo}#{number} ({issue['title']})")
    out(made["html_url"])
    return made


def read_body(path, stdin=sys.stdin):
    return stdin.read() if path == "-" else Path(path).expanduser().read_text()


def parser():
    p = argparse.ArgumentParser(description="File an issue on the cluster's Forgejo.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("repos")
    sub.add_parser("labels")
    f = sub.add_parser("find")
    f.add_argument("words", nargs="+")
    f.add_argument("--open", action="store_true", help="open issues only")
    n = sub.add_parser("new")
    n.add_argument("--repo", required=True)
    n.add_argument("--title", required=True)
    n.add_argument("--label", action="append", default=[])
    n.add_argument("--body-file", required=True)
    n.add_argument("--queue", action="store_true")
    n.add_argument("--dry-run", action="store_true")
    c = sub.add_parser("comment")
    c.add_argument("--repo", required=True)
    c.add_argument("--number", required=True, type=int)
    c.add_argument("--body-file", required=True)
    c.add_argument("--dry-run", action="store_true")
    return p


def run(args, forgejo, out=print):
    if args.cmd == "repos":
        out(" ".join(forgejo.repos()))
    elif args.cmd == "labels":
        for l in forgejo.labels():
            note = " (--queue)" if l["name"] in QUEUE_LABELS else (
                " (set by a program)" if l["name"] in MACHINE_LABELS else "")
            out(f"{l['name']}{note}: {l.get('description', '')}")
    elif args.cmd == "find":
        found = forgejo.find(" ".join(args.words), "open" if args.open else "all")
        for issue in found:
            out(line(issue))
        if not found:
            out("no issue matches")
    elif args.cmd == "new":
        new_issue(forgejo, args.repo, args.title, args.label, read_body(args.body_file),
                  args.queue, args.dry_run, out)
    elif args.cmd == "comment":
        comment(forgejo, args.repo, args.number, read_body(args.body_file), args.dry_run, out)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        token = Path(TOKEN_FILE).expanduser().read_text().strip()
    except OSError as e:
        print(f"cannot read the token file {TOKEN_FILE}: {e.strerror}", file=sys.stderr)
        return 2
    try:
        run(args, Forgejo(token))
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
