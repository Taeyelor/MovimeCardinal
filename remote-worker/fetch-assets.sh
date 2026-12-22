#!/bin/sh
# Downloads the pinned FFmpeg binaries that assets.go embeds.
# The release files are large, so they stay out of git; run this once per checkout.
set -eu

root=$(cd "$(dirname "$0")" && pwd)
assets="$root/assets"
release=https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1
mkdir -p "$assets"

fetch() {
    name=$1
    checksum=$2
    archive="$assets/$name.gz"
    if [ -f "$archive" ] && printf '%s  %s\n' "$checksum" "$archive" | shasum -a 256 -c >/dev/null 2>&1; then
        echo "$name: cached"
        return
    fi
    echo "$name: downloading"
    curl -fsSL "$release/$name.gz" -o "$archive"
    printf '%s  %s\n' "$checksum" "$archive" | shasum -a 256 -c
}

fetch ffmpeg-darwin-arm64 8923876afa8db5585022d7860ec7e589af192f441c56793971276d450ed3bbfa
fetch ffprobe-darwin-arm64 d986a8ec7b030899fe66a8a288ed809a3543338705a3ce178cfb85869c5d80be
echo "assets ready in $assets"
