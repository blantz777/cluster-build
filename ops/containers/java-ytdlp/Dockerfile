# ai/java-ytdlp: ai/java-media (the Java runtime and ffmpeg) plus yt-dlp, which mealie-helper runs
# as a program to fetch the videos behind a recipe link (docs/Container_Hosts_Plan.md, phase 7).
# Built with Docker on a container host and pushed, like ai/java-media: build.sh does both.
#
# yt-dlp is the project's stand-alone Linux build (Python inside), the latest release at build
# time. Sites change and yt-dlp with them: rebuild with build.sh and deploy mealie-helper when a
# video import stops working ("yt-dlp failed" in its log).
FROM synology.blantz.net:3443/ai/java-media@sha256:e7e0fae94b2321b65bc2b385337a36c9d34b34f4ec5bf0fed063fc859e8e7009
ADD --chmod=755 https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux /usr/local/bin/yt-dlp
