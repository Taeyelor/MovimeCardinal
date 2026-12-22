# Cardinal remote worker

A single executable that claims render jobs from a Cardinal server over HTTPS, encodes the
1080p and 720p renditions on the local machine and uploads them back. The server keeps the
queue, the media, the panel and the publication pipeline.

## Build

```sh
./remote-worker/fetch-assets.sh
cd remote-worker && go build -o ../dist/cardinal-worker-darwin-arm64 .
```

The result is one self-contained file: FFmpeg, FFprobe and the Vazirmatn font are embedded.

## Run

Store the token the server issued in `~/.cardinal-worker/token`, then:

```sh
./dist/cardinal-worker-darwin-arm64
```

Useful options:

- `-server` — worker API base URL, defaults to `https://vdd.helium.cloudtouch.ir/worker-api`.
- `-token-file` — defaults to `~/.cardinal-worker/token`; `-token` or
  `CARDINAL_REMOTE_WORKER_TOKEN` overrides it.
- `-encoder videotoolbox` — use the Apple Silicon media engine instead of `libx265`.
- `-preset slow`, `-threads 8` — override the values the panel sends for the server.
- `-workdir` — where sources, subtitles and renditions are staged; defaults to the user cache.
- `-once` — process at most one job and exit.

While the worker runs it renews the job lease every 20 seconds, writes progress to the panel
and resumes an interrupted source download from the byte it already has. Interrupting the
worker with `Ctrl+C` returns the job to the queue immediately.

## How jobs move

1. The worker calls `POST /worker-api/claim`; the server leases one pending render job for 60
   seconds.
2. It downloads the episode source with HTTP range requests and the proofread subtitle.
3. It renders 1080p with the hardsub filter, derives 720p from that output and validates both
   files locally.
4. It uploads each rendition with a SHA-256 check and calls `POST /job/{id}/complete`, which
   validates the files on the server, records the renditions and moves the episode to review.

If anything fails the worker reports the error and the job returns to the queue with the same
backoff rules the in-cluster worker uses.
