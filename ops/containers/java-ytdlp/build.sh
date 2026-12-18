#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Brian Lantz

# Builds ai/java-ytdlp (ai/java-media plus yt-dlp) on a container host (it has Docker; defiant doesn't) and pushes it to the
# ai organization's registry on Forgejo. Run from defiant:
#   ops/containers/java-ytdlp/build.sh [host]        host: 10.0.1.252 (mini1) by default
# The hosts' own registry login can only pull, so the push uses CI's token (forgejoMavenUser /
# forgejoMavenToken in ~/.gradle/gradle.properties), sent over ssh on standard input into a
# throwaway Docker config that is deleted afterwards; it is never written to the host's disk
# outside that folder, never printed. Prints the pushed image with its digest: put that in the
# app's build.gradle (appConventions { containerBaseImage = '...' }). It reads ai/java-media from
# the registry (the base in the Dockerfile), so that must be pushed first.
# The image is for linux/amd64 only (the hosts' architecture), so an app built on it sets
# containerPlatforms = ['amd64'].
set -euo pipefail
host=${1:-10.0.1.252}
here="$(cd "$(dirname "$0")" && pwd)"
registry=synology.blantz.net:3443
image=$registry/ai/java-ytdlp
tag=$(date +%Y%m%d)
prop() { sed -n "s/^$1=//p" "$HOME/.gradle/gradle.properties" | head -1; }
user=$(prop forgejoMavenUser)
[[ -n $user && -n $(prop forgejoMavenToken) ]] || { echo "build.sh: no forgejoMavenUser/Token in ~/.gradle/gradle.properties" >&2; exit 1; }

work=$(ssh -o BatchMode=yes "brian@$host" 'mktemp -d')
trap 'ssh -o BatchMode=yes "brian@$host" "rm -rf $work"' EXIT
scp -q -o BatchMode=yes "$here/Dockerfile" "brian@$host:$work/Dockerfile"
ssh -o BatchMode=yes "brian@$host" "docker build -q -t $image:$tag -t $image:latest $work"
prop forgejoMavenToken | ssh -o BatchMode=yes "brian@$host" \
  "docker --config $work/login login -u $user --password-stdin $registry >/dev/null 2>&1 && echo 'logged in'"
ssh -o BatchMode=yes "brian@$host" "docker --config $work/login push -q $image:$tag &&
  docker --config $work/login push -q $image:latest &&
  docker image inspect --format '{{index .RepoDigests 0}}' $image:$tag"
