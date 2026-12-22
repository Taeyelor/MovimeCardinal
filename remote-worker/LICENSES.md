# Bundled components

The single-file worker embeds three third-party assets.

**FFmpeg** — `assets/ffmpeg-darwin-arm64.gz` and `assets/ffprobe-darwin-arm64.gz` are the
`b6.1.1` macOS Apple Silicon builds published by the `eugeneware/ffmpeg-static` project.
That build is configured with `--enable-gpl --enable-nonfree` and therefore may not be
redistributed. Keep these archives and the resulting binary for private use, or replace them
with a build that matches the licence you need.

**Vazirmatn** — `assets/Vazirmatn-Regular.ttf` is Vazirmatn v33.003 by Saber Rastikerdar,
distributed under the SIL Open Font License 1.1.
