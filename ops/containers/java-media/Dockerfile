# ai/java-media: the apps' Java runtime plus the media tools two of them run as programs
# (docs/Container_Hosts_Plan.md, phase 4). music-maker runs ffmpeg and ffprobe.
# Jib can't install packages, so this image is built with Docker on a container host and pushed;
# build-logic's app conventions build the apps on it (containerBaseImage). build.sh does both.
#
# The base is the same image, by the same digest, as build-logic's default containerBaseImage
# (eclipse-temurin:27-jre-resolute as of 2026-12-02). Change both together.
FROM eclipse-temurin:27-jre-resolute@sha256:76868e7c0f4a3fe21d1a86c2736fc2d0cf0e486b5164a0ca05e2c7044f9bbcab
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*
