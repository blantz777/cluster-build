#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Checks www.blantz.net's front door from outside (cluster-build#42; ops/apache/demo.conf):
#   1. no app's /actuator answers (403 expected on every public path);
#   2. the public pages answer;
#   3. with --flood: the per-address limit (mod_qos) refuses. Sends up to 700 HEAD requests to
#      /music/ from this address, stops at the first 429 and says how many it took. Run it from a
#      machine that is not the home network, or the address counted is the home's own.
#
#   check-front-door.sh [--flood]       exit 1 if any check fails
set -uo pipefail
SITE=${SITE:-https://www.blantz.net}
CURL=/usr/bin/curl
rc=0
code() { "$CURL" -s -o /dev/null -w '%{http_code}' --max-time 15 "$@"; }

for app in music posters spot trivia wordsearch mazes bible verse demo/music demo/posters; do
  for page in health info prometheus; do
    got=$(code "$SITE/$app/actuator/$page")
    # 403 refused by Apache; 404 is fine too (the path isn't proxied at all)
    if [[ $got == 403 || $got == 404 ]]; then echo "ok    $app/actuator/$page $got"
    else echo "FAIL  $app/actuator/$page answered $got"; rc=1; fi
  done
done
for page in music/ posters/ spot/ trivia/ wordsearch/ mazes/ verse/ demo/music/ demo/posters/; do
  got=$(code "$SITE/$page")
  if [[ $got == 200 ]]; then echo "ok    $page 200"; else echo "FAIL  $page answered $got"; rc=1; fi
done

if [[ ${1:-} == --flood ]]; then
  n=0 got=200
  while [[ $n -lt 700 && $got != 429 ]]; do
    n=$((n + 1))
    got=$(code -I "$SITE/music/")
  done
  if [[ $got == 429 ]]; then echo "ok    the limit refused after $n requests (429)"
  else echo "FAIL  700 requests in a row, none refused (last answer $got): mod_qos is not limiting"; rc=1; fi
fi
exit $rc
