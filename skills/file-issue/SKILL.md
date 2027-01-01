---
name: file-issue
description: File a new issue on the cluster's Forgejo (the ai organization's to-do list) - pick the repo, check that it is not already filed, choose the labels, write the body in the house style, create it and tell the user to put it on the project board. Use when asked to file, open, create or log an issue, a bug, an enhancement, an idea, a loose end or a follow-up, or to "put it on the list" or "make a ticket".
metadata:
  author: Brian A Lantz
  version: "1.0"
allowed-tools: Bash Read Write
---

# File an issue

Open work for the cluster lives in **Forgejo issues** in the `ai` organization
(`http://synology.blantz.net:3000`), not in notes, memory files or TODO comments. GitHub holds only
mirrors: never file there. The script beside this file does the API calls, reads the token itself
(`~/.config/forgejo/issues-token`; never print or copy it) and refuses the usual mistakes:

```bash
python3 ~/.claude/skills/file-issue/scripts/issue.py --help
```

## When to file, and when not

- File when the user asks, or when they have agreed to a follow-up you proposed.
- Do **not** file unasked. Leftovers of work you are finishing go in that issue's closing comment;
  a new issue is opened only when the user wants one.
- More to say about something already filed is a **comment** on that issue, not a new issue.
- One issue per piece of work that could be done and closed on its own. A review with nine
  findings is nine issues (or a few grouped by what would be fixed together), not one.

## Steps

### 1. Pick the repo

The issue goes in the repo whose code would change. Anything cluster-wide, about operations, CI,
hosts, monitoring, or a thing that has no repo yet (a new app, tool, service or skill) goes in
`cluster-build`. `issue.py repos` lists the names; the router's repo is `Ai-router`.

### 2. Look for it first

```bash
python3 ~/.claude/skills/file-issue/scripts/issue.py find <two or three key words>
```

Search twice with different words: the search matches words, not meaning. It covers open and
closed issues in every repo of the organization.

- An **open** issue covers it: comment there (`issue.py comment`) and stop.
- A **closed** issue covers it: file a new one and name the old one in the body
  ("Follow-up to cluster-build#41"). Do not reopen.

### 3. Choose the labels

`issue.py labels` prints them with their meanings. Every issue gets exactly one kind:

| Kind | For |
|---|---|
| `bug` | Something works wrongly |
| `enhancement` | An improvement to something that exists |
| `new` | A new app, tool or service |
| `loose-end` | A smaller open item left from earlier work |

Add these when they apply:

| Label | When |
|---|---|
| `skill` | The thing to build is a Claude skill (with `new`) |
| `plan` | A plan document for it is in a repo; link it in the body |
| `needs-you` | It cannot move until the user does something (a decision, a setting, a manual step); say what in the body |
| `on-hold` | Parked on purpose; say why and what would take it off hold |
| `waits verification` | The work is done but a step can only be checked later |

**Priority** (since 2027-01-01) is one of three labels, and an issue carries at most one (they are
an exclusive group, so adding one replaces another):

| Label | Means |
|---|---|
| `priority/high` | Do next: the work to start before anything else |
| `priority/medium` | Worth doing soon, after the high ones |
| `priority/low` | Good to have: no hurry |

Add one when the user says how urgent the work is, or agrees to a ranking you proposed. Do not
guess one: an issue filed without is unranked, and the report says so. An `on-hold` issue carries
none; it gets one when it comes off hold. Forgejo has no priority field and cannot sort a list by
label, only filter by it (`labels=priority/high` on `/repos/issues/search`), so keep the high
group small enough to read at a glance.

Two labels start a program and are refused without `--queue`. Use them only when the user asked
for that:

- `git-agent` queues the issue for git-agent, which will change code and open a pull request. Such
  an issue must follow the repo's issue form (`cluster-build/ops/forgejo/issue_template/git-agent.yaml`:
  `### Tool`, `### Ref`, `### Description` sections).
- `auto` means a router job in `~/ai-env/router/jobs.yaml` watches the issue. The job has to exist.

The rest (`in-progress`, `pr-open`, `ci-failing`, `git-agent-review`, `dependencies`,
`mutation-testing`) are set by programs; the script refuses them.

### 4. Write it

**Title:** what is wrong or what is wanted, specific enough to tell it from its neighbours in a
list, under about 90 characters, no trailing full stop. Say the thing, not the area:
"Chunker cuts articles at 1,280 characters", not "Chunker problem". A prefix names the part when
it helps ("CI: ...", "Party Pack: ...").

**Body:** written for a reader who was not in this conversation and starts cold, months from now.

- Open with one or two sentences that say the whole thing.
- A bug: what happens, what should happen, how to see it (the command, the request, the log line),
  and where in the code if known (`File.java`, method; no line numbers, they drift).
- An enhancement or new thing: what it does for whoever uses it, what already exists that it builds
  on, what is new, and what is unproven or costly.
- Say what is known and what is guessed. "Not measured" and "not designed" are worth writing.
- Give numbers with units and dates in full (2027-01-01, not "yesterday").
- Refer to other issues as `repo#N` (`cluster-build#32`, `Ai-router#9`); within the same repo `#N`
  is enough. Forgejo links both.
- If it depends on another issue, say "Blocked by repo#N" on a line of its own.
- Plain Markdown: short paragraphs, lists for parallel items, a table for measurements, code
  fences for commands. Headings only when the body is long.
- **Never** put a secret in it (token, key, password), nor a private address a stranger could use.
  Several repos are mirrored publicly; treat every issue as readable by anyone.
- No sign-off, no "filed by Claude" line.

Write the body to a file in the scratchpad and read it once before sending.

### 5. File it

Try it first, then for real:

```bash
python3 ~/.claude/skills/file-issue/scripts/issue.py new --repo cluster-build \
  --title "Nightly scan misses the reranker's lockfile" \
  --label bug --body-file <scratchpad>/issue.md --dry-run
```

Drop `--dry-run` to create it. The script prints `ai/<repo>#<n>` and the link. It refuses an
unknown repo or label, an empty body, and a title an open issue in that repo already has.

### 6. The project board

The organization's board (Backlog / In progress / Done) has **no API** on this Forgejo, so a new
issue is not on it. After filing, tell the user which issues to add, as a list of `repo#N` with
their links. Do not try to add cards through the browser or by any other route.

(When `GET /orgs/ai/projects` stops answering 404, the board API has arrived: see
cluster-build#32, and update this skill.)

### 7. Report

Give the user, for each issue: `repo#N`, the title, the labels, the link. If you decided something
they might not expect (grouped findings, chose `cluster-build` for lack of a repo, found an older
issue and commented instead), say so in one line.

## Several at once

Draft them all, show the user the list of titles with repo and labels when there are more than
about five or when any is a judgment call, then file them one by one. File an issue that others
depend on first, so the later ones can name its number.

## Afterwards

The same script comments (`issue.py comment --repo R --number N --body-file F`). Closing is a
`PATCH /repos/ai/<repo>/issues/<n>` with `{"state":"closed"}`, done once the main work has shipped,
with the leftovers listed in the closing comment.

Changing an issue's labels later (a priority, taking it off hold) is not in the script. Add with
`POST /repos/ai/<repo>/issues/<n>/labels` and `{"labels":[<id>]}` (ids from `GET /orgs/ai/labels`).
To take one away, replace the whole set with `PUT` on the same address: `DELETE .../labels/<id>`
answers 422 "label does not exist" for an organization's label. When an issue comes off hold,
say so in a comment as well, since its description still says why it was parked.
