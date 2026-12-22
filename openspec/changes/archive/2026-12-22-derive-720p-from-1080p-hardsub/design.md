# Design

## Context

See proposal.md - Why. Today `render_video` in
`cardinal/features/localization/render.py` iterates `PROFILES` (`{720, 1080}`)
and, for each height, scales/pads the raw source, applies the `ass` filter, and
encodes with `libx265`. Both renditions are therefore hard-subtitled
independently, and the 720p pass re-runs libass on the source.

`PROFILES` maps height to `(width, crf_default, audio_rate)` and is also used by
`validate()` (width check) and `review()` (rendition set check). Progress is
reported as `(index + fraction) * 50` per profile, so dict order drives both
render order and progress.

## Goals / Non-Goals

**Goals:**
- Hard-subtitle the 1080p rendition from the source, then derive 720p from that
  finished 1080p file with no second `ass` pass.
- Keep the 720p audio identical to the 1080p audio (single AAC generation).
- Keep both renditions passing the existing `validate()` checks and review flow.

**Non-Goals:**
- Changing CRF/preset/threads settings, the `render_settings` model, or the
  admin UI.
- Changing the delivery, publication, or archive pipeline.
- Re-encoding or downmixing audio.

## Decisions

### Render 1080p first, derive 720p from it
- Iterate the profiles in 1080p-then-720p order. The 1080p pass keeps the
  current `scale=1920:1080:...pad...,setsar=1,ass=...` filter chain.
- The 720p pass takes `work/1080.mp4` as input and uses
  `scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1`
  with **no** `ass` filter. The 1080p output is already exactly 1920x1080, so
  the scale is a clean downscale; `lanczos` is used as the scaler flag.
- The work directory already holds `1080.mp4` until both files are moved to the
  destination at the end, so no extra temp file or second encode path is needed.

### Copy the 1080p audio into 720p
- The 720p pass maps `0:a:0` from `1080.mp4` and uses `-c:a copy`, so the 720p
  file carries the 1080p AAC stream (128k) with no second lossy encode.
- `validate()` only checks that the audio codec is `aac`, which still holds.
- Alternatives rejected: re-encoding 1080p audio to 96k (double lossy
  generation), or pulling 96k audio from the original source as a second input
  (more complex, and the user chose the copy approach).

### Ordering and progress
- Reorder the `PROFILES` literal to `{1080: ..., 720: ...}` so iteration and
  `index * 50` progress follow the 1080p-then-720p sequence. Width lookups in
  `validate()` are keyed by height and unaffected.
- Keep the equal 50/50 progress split; it is approximate but acceptable, since
  the 720p pass is faster than the 1080p pass.

## Risks / Trade-offs

- **Generation loss for 720p** → 720p is a second-generation encode from lossy
  HEVC 1080p. Accepted; CRF settings are unchanged and subtitles scale
  proportionally, which is the intended consistency win.
- **720p audio bitrate is 128k, not the PRD's 96k** → Accepted in exchange for a
  single AAC generation; note the change in README/PRD if desired.
- **Progress split is approximate** → Equal 50/50 split overstates 720p time;
  cosmetic only, no functional impact.
- **Source smaller than 1080p** → The 1080p pass already upscales today; the
  derived 720p inherits that behavior unchanged.

## Migration Plan

No schema or data migration. Deploy by updating `render.py`; rollback by
reverting that change. Existing episodes already rendered are unaffected.
