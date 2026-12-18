#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

"""Copy every GitBlit repository into Forgejo, from GitBlit's folder on the NAS (no network clone).

Runs on defiant (Python 3 standard library only). It:
  1. lists GitBlit's repositories over ssh (find + cat of each repo's config and projects.conf);
     no git is needed on the NAS;
  2. maps each one to a Forgejo owner/name: a GitBlit project folder becomes an organization,
     a top-level or personal (~user) repo goes to --root-owner;
  3. creates the organizations, then imports each repo with Forgejo's migrate API from the
     read-only /gitblit mount (all branches and tags, full history);
  4. writes mapping.tsv (GitBlit path → owner/name) for the cutover scripts;
  5. `verify` compares every branch and tag on GitBlit (ssh :29418) with Forgejo.

It never writes to GitBlit. Re-running skips repos that already exist in Forgejo; --replace
deletes and re-imports them (the final sync at cutover).

Usage (FORGEJO_TOKEN: an admin token, see MIGRATION.md step 4):
  export FORGEJO_TOKEN=...
  ./migrate-gitblit.py --gitblit-root /volume1/.../gitblit/data/git list
  ./migrate-gitblit.py --gitblit-root ... migrate --only spock      # one repo first
  ./migrate-gitblit.py --gitblit-root ... migrate                   # the rest
  ./migrate-gitblit.py --gitblit-root ... verify
"""

import argparse
import base64
import fnmatch
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

# Names Forgejo reserves for its own pages; a GitBlit project with one of them gets a suffix.
RESERVED = {
    "admin", "api", "assets", "attachments", "avatar", "avatars", "captcha", "commits", "debug",
    "error", "explore", "favicon.ico", "ghost", "issues", "login", "metrics", "milestones", "new",
    "notifications", "org", "pulls", "raw", "repo", "repo-avatars", "robots.txt", "search",
    "serviceworker.js", "ssh_info", "swagger.v1.json", "user", "v2", ".well-known",
}
PRIVATE_RESTRICTIONS = {"VIEW", "CLONE"}  # GitBlit accessRestriction values that hide a repo


# ── GitBlit side ────────────────────────────────────────────────────────────────────────────


def ssh_listing(nas, root, projects_conf):
    """One ssh call: every *.git folder under root with its config, then projects.conf."""
    script = (
        "set -e; cd {root}; "
        "find . -type d -name '*.git' -prune -print | sort | while IFS= read -r d; do "
        "printf '@@REPO %s\\n' \"$d\"; cat \"$d/config\" 2>/dev/null || true; done; "
        "printf '@@PROJECTS\\n'; cat {conf} 2>/dev/null || true"
    ).format(root=shell_quote(root), conf=shell_quote(projects_conf))
    out = subprocess.run(["ssh", nas, script], capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"ssh {nas} failed ({out.returncode}): {out.stderr.strip()}")
    return out.stdout


def shell_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def parse_gitconfig(text):
    """A git config file → {section: {key: value}}; 'section "sub"' kept as one name."""
    sections, current = {}, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        m = re.match(r'^\[\s*([^\]\s"]+)(?:\s+"([^"]*)")?\s*\]$', line)
        if m:
            current = m.group(1).lower() + (f' "{m.group(2)}"' if m.group(2) is not None else "")
            sections.setdefault(current, {})
            continue
        if current is None:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1].replace('\\"', '"')
        sections[current][key.strip().lower()] = value
    return sections


def parse_listing(text):
    """Listing text → (repos [{path, config}], projects {name: {title, description}})."""
    repos, projects_text, buf, path, in_projects = [], [], [], None, False
    for line in text.splitlines():
        if line.startswith("@@REPO "):
            if path is not None:
                repos.append({"path": path, "config": parse_gitconfig("\n".join(buf))})
            path, buf = line[7:].strip(), []
        elif line == "@@PROJECTS":
            if path is not None:
                repos.append({"path": path, "config": parse_gitconfig("\n".join(buf))})
            path, in_projects = None, True
        elif in_projects:
            projects_text.append(line)
        else:
            buf.append(line)
    projects = {}
    for section, values in parse_gitconfig("\n".join(projects_text)).items():
        m = re.match(r'^project "(.*)"$', section)
        if m:
            projects[m.group(1)] = values
    return repos, projects


# ── Mapping ─────────────────────────────────────────────────────────────────────────────────


def clean(name):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip(".-")
    return s or "unnamed"


def org_name(project):
    o = clean(project)
    return o + "-repos" if o.lower() in RESERVED else o


def gitblit_key(path):
    """A GitBlit path as given on the command line → its listing form (no ./, with .git)."""
    p = path[2:] if path.startswith("./") else path
    return (p if p.endswith(".git") else p + ".git").lower()


def plan(repos, projects, root_owner, keep_visibility, personal_owner=None, renames=None, skips=()):
    """Each GitBlit repo → {gitblit, owner, name, private, description, org (or None)}.

    personal_owner: owner of ~user repos (default root_owner; any other name becomes an
    organization). renames: {gitblit path: "owner/name" or "name"}. skips: GitBlit paths to leave out.
    """
    personal_owner = personal_owner or root_owner
    renames = {gitblit_key(k): v for k, v in (renames or {}).items()}
    skips = {gitblit_key(s) for s in skips}
    out, seen = [], {}
    for r in repos:
        rel = r["path"][2:] if r["path"].startswith("./") else r["path"]
        if rel.lower() in skips:
            continue
        parts = rel[: -len(".git")].split("/")
        gb = r["config"].get("gitblit", {})
        if parts[0].startswith("~"):
            owner, name_parts = personal_owner, parts[1:]
            org = None if owner == root_owner else owner
        elif len(parts) == 1:
            owner, org, name_parts = root_owner, None, parts
        else:
            owner = org = org_name(parts[0])
            name_parts = parts[1:]
        name = clean("-".join(name_parts))
        target = renames.pop(rel.lower(), None)
        if target:
            if "/" in target:
                owner, name = (clean(x) for x in target.split("/", 1))
                org = None if owner == root_owner else owner
            else:
                name = clean(target)
        restriction = gb.get("accessrestriction", "VIEW").upper()
        entry = {
            "gitblit": rel,
            "owner": owner,
            "name": name,
            "org": org,
            "project": parts[0] if org else None,
            "private": (restriction in PRIVATE_RESTRICTIONS) if keep_visibility else True,
            "description": gb.get("description", ""),
            "lfs": "lfs" in r["config"],
        }
        key = f"{owner}/{name}".lower()
        if key in seen:
            sys.exit(f"Both {seen[key]} and {rel} would become {owner}/{name} (Forgejo names ignore "
                     f"case). Give one another name, e.g. --rename '{rel}={owner}/{name}-2', or leave "
                     f"it out with --skip '{rel}'.")
        seen[key] = rel
        out.append(entry)
    if renames:
        sys.exit(f"--rename names repos GitBlit doesn't have: {', '.join(sorted(renames))}")
    return out


# ── Forgejo side ────────────────────────────────────────────────────────────────────────────


class Forgejo:
    def __init__(self, url, token):
        self.base = url.rstrip("/") + "/api/v1"
        self.web = url.rstrip("/")
        self.token = token

    def call(self, method, path, body=None, timeout=60):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", "token " + self.token)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw) if raw else None
            except ValueError:
                return e.code, {"message": raw.decode(errors="replace")[:300]}

    def exists(self, path):
        status, _ = self.call("GET", path)
        return status == 200


def ensure_org(fj, entry, projects, dry):
    if fj.exists(f"/orgs/{entry['org']}"):
        return
    meta = projects.get(entry["project"], {}) if entry["project"] else {}
    body = {
        "username": entry["org"],
        "full_name": meta.get("title", entry["project"] or entry["org"]),
        "description": meta.get("description", ""),
        "visibility": "private",
    }
    print(f"  create organization {entry['org']}" + (" (dry run)" if dry else ""))
    if not dry:
        status, answer = fj.call("POST", "/orgs", body)
        if status != 201:
            sys.exit(f"Creating organization {entry['org']} failed ({status}): {answer}")


def migrate_one(fj, entry, container_root, replace, dry):
    full = f"{entry['owner']}/{entry['name']}"
    status, existing = fj.call("GET", f"/repos/{full}")
    if status == 200:
        # A failed import leaves an empty repo behind; treat it as not imported yet.
        failed_before = bool((existing or {}).get("empty"))
        if not replace and not failed_before:
            print(f"  skip   {full} (already in Forgejo)")
            return "skipped"
        why = "--replace" if replace else "empty: an earlier import failed"
        print(f"  delete {full} ({why})" + (" (dry run)" if dry else ""))
        if not dry:
            status, answer = fj.call("DELETE", f"/repos/{full}")
            if status != 204:
                print(f"  FAILED deleting {full} ({status}): {answer}")
                return "failed"
    body = {
        "clone_addr": f"{container_root.rstrip('/')}/{entry['gitblit']}",
        "repo_owner": entry["owner"],
        "repo_name": entry["name"],
        "service": "git",
        "mirror": False,
        "private": entry["private"],
        "description": entry["description"][:2048],
    }
    print(f"  import {entry['gitblit']} → {full}" + (" (dry run)" if dry else ""))
    if dry:
        return "planned"
    status, answer = fj.call("POST", "/repos/migrate", body, timeout=3600)
    if status != 201:
        print(f"  FAILED {full} ({status}): {answer}")
        return "failed"
    return "imported"


# ── Verify ──────────────────────────────────────────────────────────────────────────────────


def refs(url, extra=()):
    out = subprocess.run(["git", *extra, "ls-remote", url], capture_output=True, text=True)
    if out.returncode != 0:
        return None, out.stderr.strip()
    found = {}
    for line in out.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith(("refs/heads/", "refs/tags/")):
            found[ref] = sha
    return found, None


def verify(fj, entries, gitblit_ssh, user):
    basic = base64.b64encode(f"{user}:{fj.token}".encode()).decode()
    header = ("-c", f"http.extraHeader=Authorization: Basic {basic}")
    bad = 0
    for e in entries:
        full = f"{e['owner']}/{e['name']}"
        old, err_old = refs(f"{gitblit_ssh.rstrip('/')}/{e['gitblit']}")
        new, err_new = refs(f"{fj.web}/{full}.git", header)
        if old is None or new is None:
            print(f"  ERROR  {full}: {err_old or err_new}")
            bad += 1
        elif old != new:
            missing = sorted(set(old) - set(new))
            extra = sorted(set(new) - set(old))
            differ = sorted(r for r in set(old) & set(new) if old[r] != new[r])
            print(f"  DIFF   {full}: missing {missing} extra {extra} different {differ}")
            bad += 1
        else:
            print(f"  ok     {full} ({len(old)} branches and tags)")
    print(f"\n{len(entries) - bad} match, {bad} differ or failed")
    return bad


# ── Main ────────────────────────────────────────────────────────────────────────────────────


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["list", "migrate", "verify"])
    p.add_argument("--nas", default="brian@synology.blantz.net", help="ssh target for the NAS (DSM ssh, port 22)")
    p.add_argument("--gitblit-root", required=True, help="GitBlit's repositories folder on the NAS")
    p.add_argument("--projects-conf", help="GitBlit's projects.conf (default: <root>/../projects.conf)")
    p.add_argument("--container-root", default="/gitblit", help="the same folder inside the Forgejo container")
    p.add_argument("--forgejo-url", default="http://synology.blantz.net:3000")
    p.add_argument("--forgejo-user", default="brian", help="the admin the token belongs to (verify)")
    p.add_argument("--root-owner", default="brian", help="owner of top-level GitBlit repos (your Forgejo user)")
    p.add_argument("--personal-owner", help="owner of ~user GitBlit repos (default: --root-owner; another "
                   "name becomes an organization)")
    p.add_argument("--rename", action="append", default=[], metavar="PATH=OWNER/NAME",
                   help="give one GitBlit repo another Forgejo name (OWNER/ optional; repeatable)")
    p.add_argument("--skip", action="append", default=[], metavar="PATH",
                   help="leave a GitBlit repo out (repeatable)")
    p.add_argument("--gitblit-ssh", default="ssh://brian@synology.blantz.net:29418", help="GitBlit's ssh base (verify)")
    p.add_argument("--only", action="append", default=[],
                   help="limit to these repos: GitBlit path, owner/name or name; shell wildcards work, "
                   "e.g. 'nbcu/*' (quote it; repeatable)")
    p.add_argument("--replace", action="store_true", help="delete and re-import repos already in Forgejo")
    p.add_argument("--keep-visibility", action="store_true",
                   help="make repos GitBlit shows anonymously public (default: everything private)")
    p.add_argument("--dry-run", action="store_true", help="migrate: say what would happen, change nothing")
    p.add_argument("--mapping", default="mapping.tsv", help="where to write GitBlit path → owner/name")
    a = p.parse_args()

    projects_conf = a.projects_conf or os.path.normpath(a.gitblit_root.rstrip("/") + "/../projects.conf")
    repos, projects = parse_listing(ssh_listing(a.nas, a.gitblit_root, projects_conf))
    renames = {}
    for item in a.rename:
        path, sep, target = item.partition("=")
        if not sep or not target.strip():
            sys.exit(f"--rename wants PATH=OWNER/NAME or PATH=NAME, not {item!r}")
        renames[path.strip()] = target.strip()
    entries = plan(repos, projects, a.root_owner, a.keep_visibility,
                   a.personal_owner, renames, a.skip)
    write_mapping(a.mapping, entries)  # always every repo: the cutover scripts read it
    if a.only:
        entries = [e for e in entries if selected(e, a.only)]
    if not entries:
        sys.exit("No repositories matched.")

    if a.command == "list":
        print(f"{len(entries)} repositories, {len(projects)} GitBlit projects\n")
        for e in entries:
            flags = ("private" if e["private"] else "public") + (", LFS: copy separately" if e["lfs"] else "")
            print(f"  {e['gitblit']:<45} → {e['owner']}/{e['name']}  ({flags})")
        return

    token = os.environ.get("FORGEJO_TOKEN")
    if not token:
        sys.exit("Set FORGEJO_TOKEN to an admin access token (MIGRATION.md step 4).")
    fj = Forgejo(a.forgejo_url, token)
    status, me = fj.call("GET", "/user")
    if status != 200:
        sys.exit(f"Forgejo at {a.forgejo_url} refused the token ({status}): {me}")

    if a.command == "verify":
        sys.exit(1 if verify(fj, entries, a.gitblit_ssh, a.forgejo_user) else 0)

    if not me.get("is_admin"):
        sys.exit(f"{me.get('login')} is not a Forgejo admin; importing a local folder needs one.")
    counts = {}
    for e in entries:
        if e["org"]:
            ensure_org(fj, e, projects, a.dry_run)
        result = migrate_one(fj, e, a.container_root, a.replace, a.dry_run)
        counts[result] = counts.get(result, 0) + 1
        if e["lfs"]:
            print(f"  note   {e['gitblit']} uses LFS: its LFS objects are not copied by this script")
    print("\n" + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())))
    sys.exit(1 if counts.get("failed") else 0)


def selected(entry, patterns):
    """Whether --only patterns (exact names or shell wildcards like 'nbcu/*') pick this repo."""
    names = {
        entry["gitblit"].lower(),
        entry["gitblit"][: -len(".git")].lower(),
        f"{entry['owner']}/{entry['name']}".lower(),
        entry["name"].lower(),
    }
    return any(fnmatch.fnmatchcase(n, pat.lower()) for pat in patterns for n in names)


def write_mapping(path, entries):
    with open(path, "w") as f:
        f.write("gitblit\tforgejo\tprivate\tdescription\n")
        for e in entries:
            f.write(f"{e['gitblit']}\t{e['owner']}/{e['name']}\t{str(e['private']).lower()}\t"
                    f"{e['description'].replace(chr(9), ' ')}\n")
    print(f"Wrote {path} ({len(entries)} repositories)\n")


if __name__ == "__main__":
    main()
