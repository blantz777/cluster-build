#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Checks that a deployed service does its job, not only that it answers. Run by activate.sh after
# every deploy and rollback; exits non-zero naming the first check that failed.
#
#   smoke.sh router|git-agent|spock|mealie-helper|music-maker|poster-maker|word-search|maze-maker|bible|spot-the-difference|trivia-quiz|resume-tailor|java-tips|who-am-i|job-finder|code-quiz|ingest-watcher
#   smoke.sh <app> <host>     the same checks against a container host (mini1, 10.0.1.252, ...), for the
#                             apps that run as containers; the default host is this machine
#
# router          /api/status; a one-word chat on the fast model through /v1/chat/completions; its
#                 /mcp lists git-agent's tools (it lists them only when it connects).
# git-agent       /actuator/health UP with the ollama component UP; /mcp lists all 14 tools.
# spock           /actuator/health; the page; /api/repos lists repos (through the router and git-agent).
# mealie-helper   /actuator/health; the page; /api/config.
# music-maker     /actuator/health; the page; /api/choices lists the styles.
# poster-maker    /actuator/health; the page; /api/choices lists the styles.
# word-search     /actuator/health; the page; /api/choices lists the topics.
# maze-maker      /actuator/health; the page; /api/maze makes a maze.
# bible           /actuator/health; the page; /api/today has a verse; a reference is looked up; a
#                 question finds verses (Qdrant's `bible` and the reranker's /embed).
# spot-the-difference  /actuator/health; the page; /api/choices lists the scenes; /api/today answers.
# trivia-quiz     /actuator/health; the page; /api/quiz makes a Star Trek quiz (its questions file is there).
# resume-tailor   /actuator/health; the page; /api/styles lists the four styles.
# java-tips       /actuator/health; the page; /api/tips answers (the tips file is readable); a request
#                 that came through a proxy is refused.
# who-am-i        /actuator/health; the page; /api/round makes a Star Trek round (its riddles file is there).
# code-quiz       /actuator/health; the page; /api/choices lists the languages; /api/quiz makes a Java quiz
#                 (its questions file is there).
# job-finder      /actuator/health; the page; /api/boards lists the boards (its data folder is writable); a
#                 request that came through a proxy is refused.
# ingest-watcher  /ingest/status; /ingest/access ok (staging writable, i.e. Full Disk Access).
set -uo pipefail

svc=${1:?usage: smoke.sh <service> [host]}
# Where the service answers: this machine, or the container host it was deployed to
# (container-deploy.sh passes it). Only the apps that can run as containers take a host.
H=${2:-localhost}
OPS="$(cd "$(dirname "$0")" && pwd)"
CURL=/usr/bin/curl   # MacPorts curl is blocked by Local Network privacy for LAN hosts
FAST_MODEL=$(sed -n 's/^cluster\.model\.fast=//p' "$OPS/../config/cluster.properties")
GIT_AGENT_TOOLS="review_file document_file add_unit_tests fix_issue deep_code_review
generate_with_plan create_app enhance_app git_ls_tree git_cat_file git_apply_files
revise_pr git_list_pulls git_close_pull"

failed=0
pass() { echo "  ok    $1"; }
fail() { echo "  FAIL  $1" >&2; failed=1; }

# check <description> <command...>: the command's output is shown only when it fails.
check() {
  local what=$1 out; shift
  if out=$("$@" 2>&1); then pass "$what"; else fail "$what"; [[ -n $out ]] && echo "$out" | head -5 | sed 's/^/        /' >&2; fi
}

get() { $CURL -fsS --max-time "${2:-10}" "$1"; }
up() { grep -q '"status":"UP"' <<<"$(get "$1")"; }
has_tools() { # <mcp url> <names...>
  local listed; listed=$("$OPS/mcp-tools.py" "$1") || return 1; shift
  local missing=""
  for t in "$@"; do grep -qx "$t" <<<"$listed" || missing+=" $t"; done
  [[ -z $missing ]] || { echo "missing:$missing"; return 1; }
}
chat() {
  $CURL -fsS --max-time 60 http://localhost:8080/v1/chat/completions \
    -H 'Content-Type: application/json' -H 'Authorization: Bearer local' \
    -d "{\"model\":\"$FAST_MODEL\",\"stream\":false,\"max_tokens\":20,
         \"messages\":[{\"role\":\"user\",\"content\":\"Reply with the single word: pong\"}]}" |
    python3 -c 'import json,sys; c=json.load(sys.stdin)["choices"][0]["message"]["content"]; print(c); sys.exit(0 if c.strip() else 1)'
}
ollama_up() {
  get http://localhost:8082/actuator/health |
    python3 -c 'import json,sys; d=json.load(sys.stdin); o=d["components"]["ollama"]; print(o); sys.exit(0 if d["status"]=="UP" and o["status"]=="UP" else 1)'
}
access_ok() {
  get http://10.0.1.248:8081/ingest/access |
    python3 -c 'import json,sys; d=json.load(sys.stdin); [print(x["dir"], x["state"], x.get("detail","")) for x in d["dirs"] if x["state"]!="ok"]; sys.exit(0 if d["ok"] else 1)'
}

echo "smoke $svc:"
case $svc in
  router | ai-router | Ai-router)
    check "/api/status answers" get http://localhost:8080/api/status
    check "chat on the fast model ($FAST_MODEL)" chat
    # shellcheck disable=SC2086
    check "/mcp lists git-agent's tools" has_tools http://localhost:8080/mcp $GIT_AGENT_TOOLS
    ;;
  git-agent)
    check "health UP, Ollama endpoints and models present" ollama_up
    # shellcheck disable=SC2086
    check "/mcp lists all 14 tools" has_tools http://localhost:8082/mcp $GIT_AGENT_TOOLS
    ;;
  spock)
    check "health UP" up http://$H:8083/actuator/health
    check "page loads" get http://$H:8083/
    check "/api/repos lists repos (router + git-agent)" sh -c "$CURL -fsS --max-time 30 http://$H:8083/api/repos | grep -q '\"repos\":\\[\"'"
    ;;
  mealie-helper)
    check "health UP" up http://$H:8084/actuator/health
    check "page loads" get http://$H:8084/
    check "/api/config answers" get http://$H:8084/api/config
    ;;
  music-maker)
    check "health UP" up http://$H:8085/actuator/health
    check "page loads" get http://$H:8085/
    check "/api/choices lists the styles" sh -c "$CURL -fsS --max-time 10 http://$H:8085/api/choices | grep -q '\"styles\":\\['"
    ;;
  poster-maker)
    check "health UP" up http://$H:8087/actuator/health
    check "page loads" get http://$H:8087/
    check "/api/choices lists the styles" sh -c "$CURL -fsS --max-time 10 http://$H:8087/api/choices | grep -q '\"styles\":\\['"
    ;;
  word-search)
    check "health UP" up http://$H:8089/actuator/health
    check "page loads" get http://$H:8089/
    check "/api/choices lists the topics" sh -c "$CURL -fsS --max-time 10 http://$H:8089/api/choices | grep -q '\"topics\":\\['"
    ;;
  trivia-quiz)
    check "health UP" up http://$H:8098/actuator/health
    check "page loads" get http://$H:8098/
    check "/api/quiz makes a quiz" sh -c "$CURL -fsS --max-time 10 'http://$H:8098/api/quiz?topic=star-trek&level=easy&seed=1' | grep -q '\"items\":\\[{'"
    ;;
  code-quiz)
    check "health UP" up http://$H:8104/actuator/health
    check "page loads" get http://$H:8104/
    check "/api/choices lists the languages" sh -c "$CURL -fsS --max-time 10 http://$H:8104/api/choices | grep -q 'java'"
    check "/api/quiz makes a quiz" sh -c "$CURL -fsS --max-time 10 'http://$H:8104/api/quiz?language=java&version=21&level=easy&length=10&seed=1' | grep -q '\"items\":\\[{'"
    ;;
  resume-tailor)
    check "health UP" up http://$H:8099/actuator/health
    check "page loads" get http://$H:8099/
    check "/api/styles lists the styles" sh -c "$CURL -fsS --max-time 10 http://$H:8099/api/styles | grep -q '\"id\":\"classic\"'"
    ;;
  job-finder)
    check "health UP" up http://$H:8102/actuator/health
    check "page loads" get http://$H:8102/
    check "/api/boards lists the boards" sh -c "$CURL -fsS --max-time 10 http://$H:8102/api/boards | grep -q '\"boards\":\\['"
    check "a proxied request is refused" sh -c "[ \$($CURL -s -o /dev/null -w '%{http_code}' --max-time 10 -H 'X-Forwarded-For: 203.0.113.5' http://$H:8102/api/boards) = 403 ]"
    ;;
  who-am-i)
    check "health UP" up http://$H:8101/actuator/health
    check "page loads" get http://$H:8101/
    check "/api/round makes a round" sh -c "$CURL -fsS --max-time 10 'http://$H:8101/api/round?topic=star-trek&level=easy&seed=1' | grep -q '\"items\":\\[{'"
    ;;
  java-tips)
    check "health UP" up http://$H:8100/actuator/health
    check "page loads" get http://$H:8100/
    check "/api/tips answers" sh -c "$CURL -fsS --max-time 10 http://$H:8100/api/tips | grep -q '^\\['"
    check "a proxied request is refused" sh -c "[ \$($CURL -s -o /dev/null -w '%{http_code}' --max-time 10 -H 'X-Forwarded-For: 203.0.113.5' http://$H:8100/api/tips) = 403 ]"
    ;;
  maze-maker)
    check "health UP" up http://$H:8092/actuator/health
    check "page loads" get http://$H:8092/
    check "/api/maze makes a maze" sh -c "$CURL -fsS --max-time 10 'http://$H:8092/api/maze?level=easy&seed=1' | grep -q '\"solution\":\\['"
    ;;
  bible)
    check "health UP" up http://$H:8093/actuator/health
    check "page loads" get http://$H:8093/
    check "/api/today has a verse" sh -c "$CURL -fsS --max-time 20 http://$H:8093/api/today | grep -q '\"ref\":\"'"
    check "a reference is looked up" sh -c "$CURL -fsS --max-time 20 'http://$H:8093/api/search?q=John%203:16' | grep -q 'only begotten Son'"
    check "a question finds verses" sh -c "$CURL -fsS --max-time 30 'http://$H:8093/api/search?q=love%20thy%20neighbour' | grep -q '\"how\":\"words\"'"
    ;;
  spot-the-difference)
    check "health UP" up http://$H:8094/actuator/health
    check "page loads" get http://$H:8094/
    check "/api/choices lists the scenes" sh -c "$CURL -fsS --max-time 10 http://$H:8094/api/choices | grep -q '\"scenes\":\\['"
    check "/api/today answers" sh -c "$CURL -fsS --max-time 10 http://$H:8094/api/today | grep -q '\"stage\":\"'"
    ;;
  ingest-watcher)
    check "/ingest/status answers" get http://10.0.1.248:8081/ingest/status
    check "staging writable (/ingest/access)" access_ok
    ;;
  *) echo "smoke.sh: unknown service '$svc'" >&2; exit 2 ;;
esac
if (( failed )); then echo "smoke $svc: FAILED" >&2; exit 1; fi
echo "smoke $svc: passed"
