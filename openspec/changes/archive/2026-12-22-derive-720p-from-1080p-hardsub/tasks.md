# Tasks

## 1. Render pipeline

- [x] 1.1 Reorder the `PROFILES` literal in `cardinal/features/localization/render.py` to `{1080: ..., 720: ...}` so iteration and `index * 50` progress follow 1080p-then-720p; verify `list(PROFILES)` is `[1080, 720]` and `validate()` width lookups still resolve by height.
- [x] 1.2 Update `render_video` so the 1080p pass keeps the `ass` hardsub filter and the 720p pass reads the finished `work/1080.mp4`, scales/pads to 1280x720 with `lanczos` and no `ass` filter, and maps audio with `-c:a copy`; verify by rendering a short sample clip and probing both outputs with `ffprobe`.
- [x] 1.3 Confirm `validate()` passes for both outputs (1920x1080 and 1280x720, hevc, yuv420p, aac audio, duration > 0) and that the 720p audio stream matches the 1080p audio (copied, single AAC generation).

## 2. Documentation

- [x] 2.1 Update `README.md` (and `PRD.md` if needed) to note that 720p is derived from the hard-subtitled 1080p output with copied audio; verify the described behavior matches the implemented pipeline.

## Workflow follow-up

- Archive the change after the project's review requirements are satisfied.
