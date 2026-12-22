# Proposal

## Why

The render pipeline currently hardsubs 720p and 1080p independently from the raw
source, so the subtitle layer is rendered twice and the two renditions can drift
in subtitle appearance. Deriving 720p from the already hard-subtitled 1080p
output yields a consistent subtitle layer and removes a redundant libass pass.

## What Changes

- Render 1080p first: scale/pad the source to 1920x1080 and burn in the reviewed
  Persian ASS subtitle (`ass` filter), then encode with `libx265` at `crf_1080`.
- Derive 720p from the finished 1080p file: scale/pad to 1280x720 with **no**
  `ass` filter (subtitles are already burned in), encode with `libx265` at
  `crf_720`.
- Copy the audio stream from the 1080p rendition (`-c:a copy`) into the 720p
  output instead of re-encoding it, avoiding a second lossy AAC generation.
- Align render ordering and progress reporting with the new 1080p-then-720p
  sequence.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `episode-localization`: The "Dual hard-subtitled renditions" requirement now
  specifies that the 720p rendition is derived from the hard-subtitled 1080p
  output (not independently hard-subtitled from the source) and inherits its
  audio stream.

## Impact

- `cardinal/features/localization/render.py` (`render_video`, profile ordering,
  progress mapping).
- `openspec/specs/episode-localization/spec.md` (delta in this change).
- No schema, API, or dependency changes.
