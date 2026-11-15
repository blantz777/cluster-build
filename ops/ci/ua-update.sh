#!/bin/bash
# Refreshes one repo's understand-anything knowledge graph (.ua) after a green push to master,
# with Claude Code headless running the plugin's own incremental update
# (hooks/auto-update-prompt.md: unchanged structure costs no tokens; only files whose classes,
# functions or imports changed are re-analysed). Called by ci-check.sh; never fails the CI job.
#   ua-update.sh <repo>
# Works in CI's copy ($CI_ROOT/<repo>, at the pushed commit), whose .ua (ignored by git since
# 2026-11-15) persists between runs; the first run seeds it from ~/git/ai/<repo>/.ua. The result is
# copied to ~/git/ai/<repo>/.ua, where the router's code search and Claude read it.
# Needs a Claude Code token for headless use: `claude setup-token`, saved (mode 600) as
# ~/.config/claude/ci-oauth-token. Without it the update is skipped.
set -uo pipefail

repo=${1:?usage: ua-update.sh <repo>}
CI_ROOT=${CI_ROOT:-$HOME/ai-env/ci/ai}
LIVE=$HOME/git/ai/$repo/.ua
TOKEN_FILE=${UA_TOKEN_FILE:-$HOME/.config/claude/ci-oauth-token}
CLAUDE=${CLAUDE_BIN:-/opt/homebrew/bin/claude}
d=$CI_ROOT/$repo
log() { echo "ua-update: $repo: $*"; }

# Same filter as the plugin's update: only these files can change the graph's structure.
SOURCE='\.(ts|tsx|js|jsx|mjs|py|go|rs|java|rb|cpp|c|h|cs|swift|kt|php)$'

if [[ ! -f $d/.ua/knowledge-graph.json && -f $LIVE/knowledge-graph.json ]]; then
  mkdir -p "$d/.ua"
  cp -R "$LIVE"/. "$d/.ua"/
  rm -rf "$d/.ua/intermediate"
  log "seeded from $LIVE"
fi
if [[ ! -f $d/.ua/knowledge-graph.json || ! -f $d/.ua/meta.json ]]; then
  log "no knowledge graph yet (run /understand in ~/git/ai/$repo once); skipped"
  exit 0
fi

head=$(git -C "$d" rev-parse HEAD)
last=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("gitCommitHash",""))' "$d/.ua/meta.json")

sync_live() {
  mkdir -p "$LIVE"
  rsync -a --delete --exclude intermediate/ --exclude tmp/ --exclude ".trash-*/" --exclude diff-overlay.json "$d/.ua"/ "$LIVE"/
}
set_meta_commit() {
  python3 - "$d/.ua/meta.json" "$head" <<'PY'
import json, sys
p, head = sys.argv[1], sys.argv[2]
m = json.load(open(p))
m["gitCommitHash"] = head
json.dump(m, open(p, "w"), indent=2)
PY
}

if [[ $last == "$head" ]]; then
  log "up to date at ${head:0:7}"
  sync_live
  exit 0
fi
if ! git -C "$d" cat-file -e "${last}^{commit}" 2>/dev/null; then
  log "the graph's commit ${last:0:7} isn't in this repo's history; run /understand once"
  exit 0
fi
changed=$(git -C "$d" diff --name-only "$last..$head" | grep -E "$SOURCE" || true)
if [[ -z $changed ]]; then
  set_meta_commit
  sync_live
  log "no source files changed since ${last:0:7}; moved to ${head:0:7}"
  exit 0
fi

if [[ ! -s $TOKEN_FILE ]]; then
  log "$(wc -l <<<"$changed" | tr -d ' ') source files changed, but no token at $TOKEN_FILE; skipped"
  exit 0
fi
plugin=$(ls -d "$HOME"/.claude/plugins/cache/understand-anything/understand-anything/*/ 2>/dev/null |
  sort -V | tail -1)
if [[ -z $plugin ]]; then
  log "the understand-anything plugin isn't installed; skipped"
  exit 0
fi
plugin=${plugin%/}

log "$(wc -l <<<"$changed" | tr -d ' ') source files changed since ${last:0:7}; updating with Claude Code"
start=$(date +%s)
CLAUDE_CODE_OAUTH_TOKEN=$(cat "$TOKEN_FILE")
export CLAUDE_CODE_OAUTH_TOKEN
export CLAUDE_PLUGIN_ROOT=$plugin
(
  cd "$d" &&
    "$CLAUDE" -p "Read the file $plugin/hooks/auto-update-prompt.md and carry out its instructions in \
this repository ($d). The plugin root (CLAUDE_PLUGIN_ROOT) is $plugin. Work only inside $d. \
Do not ask for confirmation." \
      --permission-mode acceptEdits \
      --allowedTools "Read" "Write" "Edit" "Glob" "Grep" "Agent" \
      "Bash(git diff:*)" "Bash(git rev-parse:*)" "Bash(git log:*)" "Bash(git ls-files:*)" \
      "Bash(node:*)" "Bash(python3:*)" "Bash(mkdir:*)" "Bash(ls:*)" "Bash(cat:*)" \
      "Bash(rm -rf $d/.ua/intermediate)" "Bash(rm -rf .ua/intermediate)"
)
rc=$?
unset CLAUDE_CODE_OAUTH_TOKEN

now=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("gitCommitHash",""))' "$d/.ua/meta.json" 2>/dev/null)
if [[ $rc -eq 0 ]] && python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$d/.ua/knowledge-graph.json" &&
  [[ $now == "$head" ]]; then
  sync_live
  log "updated to ${head:0:7} in $(($(date +%s) - start))s"
  exit 0
fi
log "update FAILED (claude rc=$rc, graph at ${now:0:7}, want ${head:0:7}); ~/git/ai/$repo/.ua left as it was"
exit 1
