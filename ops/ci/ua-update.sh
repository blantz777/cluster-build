#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Refreshes one repo's understand-anything knowledge graph (.ua) after a green push to master,
# with Claude Code headless running the plugin's own incremental update
# (hooks/auto-update-prompt.md: unchanged structure costs no tokens; only files whose classes,
# functions or imports changed are re-analysed). Run by ua-worker.sh (queued by ci-check.sh after a
# green push to master), outside the CI runner.
#   ua-update.sh <repo>
# Works in $CI_ROOT/<repo>: ua-worker.sh sets CI_ROOT to its own clones (~/ai-env/ci/ua/<repo>, on
# origin/master), never the CI check's copy (~/ai-env/ci/ai), whose commit the next check may be
# switching. That clone's .ua (ignored by git since 2026-11-15) persists between runs; the first run
# seeds it from ~/git/ai/<repo>/.ua. The result is copied to ~/git/ai/<repo>/.ua, where the router's
# code search and Claude read it. A graph in ~/git/ai/<repo>/.ua analysed more recently than the
# clone's (a /understand you ran by hand) replaces the clone's first. Claude's output goes to
# $CI_ROOT/../ua-logs/<repo>.log (~/ai-env/ci/ua-logs/<repo>.log).
# Exit 0: up to date or updated; 3: skipped (no graph, no token, no plugin); 5: Claude Code refused
# the run at its usage limit (the worker tries again later); 4: the plugin wants a
# full rebuild (/understand --full in ~/git/ai/<repo>); 1: the update failed.
# Needs a Claude Code token for headless use: `claude setup-token`, saved (mode 600) as
# ~/.config/claude/ci-oauth-token. Without it the update is skipped.
set -uo pipefail

repo=${1:?usage: ua-update.sh <repo>}
CI_ROOT=${CI_ROOT:-$HOME/ai-env/ci/ai}
LIVE=$HOME/git/ai/$repo/.ua
TOKEN_FILE=${UA_TOKEN_FILE:-$HOME/.config/claude/ci-oauth-token}
CLAUDE=${CLAUDE_BIN:-/opt/homebrew/bin/claude}
d=$CI_ROOT/$repo
HERE=$(cd "$(dirname "$0")" && pwd)
log() { echo "ua-update: $repo: $*"; }

# Each run's outcome, for node exporter's textfile collector (cluster-build#25):
# ua_update_*{repo, outcome}, outcome ok (0), skipped (3), full-needed (4), limit (5) or failed (other), so
# Grafana alerts when a repo's graph stops updating (Ai-router's and git-agent's went stale for
# weeks behind "run /understand --full" log lines).
outcome_of() { case $1 in 0) echo ok ;; 3) echo skipped ;; 4) echo full-needed ;; 5) echo limit ;; *) echo failed ;; esac; }
# shellcheck disable=SC2154 # rc_ is set inside the trap itself
trap 'rc_=$?; python3 "$HERE/../monitoring/textfile_event.py" ua_update "repo=$repo" "$(outcome_of "$rc_")" >/dev/null 2>&1 || true' EXIT

# Same filter as the plugin's update: only these files can change the graph's structure.
SOURCE='\.(ts|tsx|js|jsx|mjs|py|go|rs|java|rb|cpp|c|h|cs|swift|kt|php)$'

analysed_at() { # lastAnalyzedAt of a .ua dir, or "" (ISO 8601 UTC, so it sorts as text)
  python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("lastAnalyzedAt",""))
except Exception: print("")' "$1/meta.json"
}
if [[ -f $LIVE/knowledge-graph.json && -f $LIVE/meta.json ]]; then
  live_at=$(analysed_at "$LIVE")
  ci_at=$(analysed_at "$d/.ua")
  if [[ ! -f $d/.ua/knowledge-graph.json || $live_at > $ci_at ]]; then
    rm -rf "$d/.ua"
    mkdir -p "$d/.ua"
    cp -R "$LIVE"/. "$d/.ua"/
    rm -rf "$d/.ua/intermediate" "$d"/.ua/.trash-*
    log "took the graph from $LIVE (analysed ${live_at:-?}; CI's was ${ci_at:-none})"
  fi
fi
if [[ ! -f $d/.ua/knowledge-graph.json || ! -f $d/.ua/meta.json ]]; then
  log "no knowledge graph yet (run /understand in ~/git/ai/$repo once); skipped"
  exit 3
fi

head=$(git -C "$d" rev-parse HEAD)
last=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("gitCommitHash",""))' "$d/.ua/meta.json")

sync_live() {
  mkdir -p "$LIVE"
  rsync -a --delete --exclude intermediate/ --exclude tmp/ --exclude ".trash-*/" --exclude diff-overlay.json "$d/.ua"/ "$LIVE"/
}
set_meta_commit() { # set_meta_commit <commit>: meta.json's and the graph's own commit
  python3 - "$d/.ua" "$1" <<'PY'
import json, sys
ua, commit = sys.argv[1], sys.argv[2]
for name, key in (("meta.json", None), ("knowledge-graph.json", "project")):
    p = f"{ua}/{name}"
    data = json.load(open(p))
    (data.setdefault(key, {}) if key else data)["gitCommitHash"] = commit
    json.dump(data, open(p, "w"), indent=2)
PY
}
graph_commit() { # the commit the graph itself says it was analysed at
  python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("project",{}).get("gitCommitHash",""))
except Exception: print("")' "$d/.ua/knowledge-graph.json"
}

# The plugin (2.9.8+) refuses an update when the graph's own commit isn't meta.json's ("Previous
# graph commit does not match the requested base"). Graphs written by older plugin versions, and
# this script's no-source move before 2026-11-28, advanced meta.json alone (reranker#2). Start from
# the graph's commit instead: the update then covers every source file changed since what the graph
# really holds.
gc=$(graph_commit)
if [[ -n $gc && $gc != "$last" ]] && git -C "$d" cat-file -e "${gc}^{commit}" 2>/dev/null; then
  log "the graph is at ${gc:0:7} but meta.json says ${last:0:7}; updating from ${gc:0:7}"
  last=$gc
  set_meta_commit "$last"
fi

# Fingerprints from an older plugin hold some files' imports as bare strings; 2.9.8 expects
# {source, specifiers} and crashes on them ("i.specifiers is not iterable"), which left
# frontend-protocols' graph stuck from 2026-11-22. Rewrite each as {source, specifiers: []}: the
# plugin then sees those files' imports as changed and analyses them again.
if healed=$(python3 - "$d/.ua/fingerprints.json" <<'PY'
import json, sys
p = sys.argv[1]
try:
    store = json.load(open(p))
except Exception:
    sys.exit(1)
files = store.get("files", store) if isinstance(store, dict) else {}
fixed = []
for path, fp in files.items():
    imports = fp.get("imports") if isinstance(fp, dict) else None
    if isinstance(imports, list) and any(isinstance(i, str) for i in imports):
        fp["imports"] = [{"source": i, "specifiers": []} if isinstance(i, str) else i for i in imports]
        fixed.append(path)
if not fixed:
    sys.exit(1)
json.dump(store, open(p, "w"), indent=2)
print(len(fixed))
PY
); then
  log "rewrote old-format imports in $healed file fingerprint(s); those files are analysed again"
fi

if [[ $last == "$head" ]]; then
  log "up to date at ${head:0:7}"
  sync_live
  exit 0
fi
if [[ -z $last ]] || ! git -C "$d" cat-file -e "${last}^{commit}" 2>/dev/null; then
  log "the graph's commit '${last:0:7}' isn't in this repo's history; run /understand once in ~/git/ai/$repo"
  exit 3
fi
changed=$(git -C "$d" diff --name-only "$last..$head" | grep -E "$SOURCE" || true)
if [[ -z $changed ]]; then
  set_meta_commit "$head"
  sync_live
  log "no source files changed since ${last:0:7}; moved to ${head:0:7}"
  exit 0
fi

if [[ ! -s $TOKEN_FILE ]]; then
  log "$(wc -l <<<"$changed" | tr -d ' ') source files changed, but no token at $TOKEN_FILE; skipped"
  exit 3
fi
# The plugin version pinned in understand-anything.version (Renovate proposes bumps), installed and
# built by install-ua-plugin.sh when it isn't ready yet (cluster-build#25).
plugin=$HOME/.claude/plugins/cache/understand-anything/understand-anything/$(tr -d '[:space:]' <"$HERE/understand-anything.version")
if [[ ! -f $plugin/packages/core/dist/index.js ]] && ! "$HERE/install-ua-plugin.sh"; then
  log "the pinned understand-anything plugin isn't ready (install-ua-plugin.sh failed)"
  exit 1
fi
# The plugin's scripts run on Node: the newest one Gradle downloaded for the frontends.
node_bin=$(ls -d "$HOME"/.gradle/nodejs/node-v*/bin 2>/dev/null | sort -V | tail -1)
if [[ -z $node_bin ]]; then
  log "no Node under ~/.gradle/nodejs (built by Spock's or mealie-helper's build); skipped"
  exit 3
fi
export PATH=$node_bin:$PATH

log "$(wc -l <<<"$changed" | tr -d ' ') source files changed since ${last:0:7}; updating with Claude Code"
start=$(date +%s)
LOGDIR=$CI_ROOT/../ua-logs
mkdir -p "$LOGDIR"
OUT=$LOGDIR/$repo.log
CLAUDE_CODE_OAUTH_TOKEN=$(cat "$TOKEN_FILE")
export CLAUDE_CODE_OAUTH_TOKEN
export CLAUDE_PLUGIN_ROOT=$plugin
plan_action() { # the action of the plugin's last incremental plan, or ""
  python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("action",""))
except Exception: print("")' "$d/.ua/intermediate/incremental-plan.json"
}
# The same rules as --allowedTools below, as settings: --allowedTools covers only the main session,
# so the plugin's file-analyzer subagents were denied `node` (2026-12-03, Ai-router#37). They also
# wrote their input files with compound shell commands (`cd … && cat > file <<EOF`) that no rule
# allows (nor Claude Code's sandbox, tried the same day), so the prompt below has the main session
# write those files with the Write tool and the subagents run only `node`. Node is allowed by its
# full path too: an analyzer told to use absolute paths ran it as $node_bin/node and was refused
# (music-maker, 2026-12-17).
UA_SETTINGS=$(python3 -c 'import json,sys; d,p,n=sys.argv[1:]; print(json.dumps({"permissions":{"allow":[
  "Read","Write","Edit","Glob","Grep","Agent","Bash(git diff:*)","Bash(git rev-parse:*)",
  "Bash(git log:*)","Bash(git ls-files:*)","Bash(node:*)","Bash(%s/node:*)" % n,
  "Bash(python3:*)","Bash(mkdir:*)",
  "Bash(ls:*)","Bash(cat:*)","Bash(rm -rf %s/.ua/intermediate)" % d,"Bash(rm -rf .ua/intermediate)"],
  "additionalDirectories":[p]}}))' "$d" "$plugin" "$node_bin")
run_update() { # one headless incremental update; Claude's output to $OUT
  rm -f "$d/.ua/intermediate/incremental-plan.json" # a plan left by an earlier run isn't this one's
(
  cd "$d" &&
    "$CLAUDE" -p "Read the file $plugin/hooks/auto-update-prompt.md and carry out its instructions in \
this repository ($d). The plugin root (CLAUDE_PLUGIN_ROOT) is $plugin. Work only inside $d. \
Do not ask for confirmation. Shell commands here may only be single plain commands (node, python3, \
git, ls, cat, mkdir), with no heredocs, redirection to files, or variable assignments: write every \
file with the Write tool. Before you dispatch a file-analyzer, write its input JSON \
($d/.ua/tmp/ua-file-analyzer-input-<batchIndex>.json) yourself with the Write tool, and tell the \
analyzer that the file is already there and that its only shell command is the node extraction \
command with absolute paths." \
      --settings "$UA_SETTINGS" \
      --permission-mode acceptEdits --add-dir "$plugin" \
      --allowedTools "Read" "Write" "Edit" "Glob" "Grep" "Agent" \
      "Bash(git diff:*)" "Bash(git rev-parse:*)" "Bash(git log:*)" "Bash(git ls-files:*)" \
      "Bash(node:*)" "Bash($node_bin/node:*)" \
      "Bash(python3:*)" "Bash(mkdir:*)" "Bash(ls:*)" "Bash(cat:*)" \
      "Bash(rm -rf $d/.ua/intermediate)" "Bash(rm -rf .ua/intermediate)" \
      >"$OUT" 2>&1
)
}
updated() { # did the last run publish a valid graph at $head?
  now=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("gitCommitHash",""))' "$d/.ua/meta.json" 2>/dev/null)
  [[ $rc -eq 0 ]] && python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$d/.ua/knowledge-graph.json" &&
    [[ $now == "$head" ]]
}
run_update
rc=$?
tail -5 "$OUT"
# The symbol-loss gate can't verify some Java symbols (an overload added, a method removed): drop
# those old nodes from the baseline and retry once, so they are analysed as new (Ai-router#30).
if ! updated && cp "$d/.ua/knowledge-graph.json" "$d/.ua/knowledge-graph.before-drop" &&
  dropped=$(python3 "$HERE/ua-drop-unverified.py" "$d/.ua" "$head"); then
  mv "$OUT" "$OUT.first"
  rm -rf "$d/.ua/intermediate" # the plugin's one-retry state belongs to the first attempt
  log "the symbol check couldn't verify $dropped old symbol(s); dropped them and retrying once"
  run_update
  rc=$?
  tail -5 "$OUT"
  if ! updated; then
    mv "$d/.ua/knowledge-graph.before-drop" "$d/.ua/knowledge-graph.json"
  fi
fi
rm -f "$d/.ua/knowledge-graph.before-drop"
unset CLAUDE_CODE_OAUTH_TOKEN

if updated; then
  sync_live
  log "updated to ${head:0:7} in $(($(date +%s) - start))s"
  exit 0
fi
# Only the plugin's own plan says a full rebuild is needed: Claude's prose names "--full" as an
# option when the update merely crashes, which reported frontend-protocols' crash as full-needed.
if [[ $(plan_action) == FULL_UPDATE ]]; then
  log "too much changed for an incremental update; run /understand --full in ~/git/ai/$repo (the next green push picks it up)"
  exit 4
fi
# Claude Code refuses a run at the account's usage limit ("You've hit your monthly spend limit",
# "your 5-hour limit resets 4:40pm") in a second or two. That is no fault of the graph: on
# 2026-12-15 it reported four repos as failed and raised three alerts that cleared themselves.
if [[ $rc -ne 0 ]] && grep -qiE "hit your .*limit|limit resets|usage limit" "$OUT"; then
  log "Claude Code is at its usage limit ($(grep -iE -m1 'limit' "$OUT" | cut -c1-120)); ~/git/ai/$repo/.ua left as it was, to be tried again"
  exit 5
fi
log "update FAILED (claude rc=$rc, graph at ${now:0:7}, want ${head:0:7}); ~/git/ai/$repo/.ua left as it was"
exit 1
