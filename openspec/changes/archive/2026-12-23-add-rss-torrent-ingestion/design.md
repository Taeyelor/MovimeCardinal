# Design

## Context

See [proposal.md](proposal.md) for motivation and the specs for behavior. Cardinal is a Python 3.13 / PostgreSQL service. Work runs through a `jobs` table with lanes `media`, `timed` and `publication` (`cardinal/jobs.py`), claimed by worker threads in `run_workers`; long-running pollers use a background thread plus an advisory lock (see `features/subscriptions/worker.py` and `cardinal/coordination.py`). The episode pipeline today is manual: an operator drops a video in the inbox and submits `/intake` (`cardinal/admin_content.py`), which calls `register()` (`features/localization/intake.py`) and enqueues `intake → translate → proofread → render → review → publish`. `episodes` already has a unique `(anime_id, episode_num)` constraint, a `source_path`, and `render_status`; `render.review` re-renders a rejected episode from `source_path` and marks an approved one `ready`. The model client `model_request` (`features/localization/localize.py`) already talks to an OpenAI-compatible endpoint via `CARDINAL_MODEL_*`. The worker image installs FFmpeg/fontconfig but has no torrent client. All incoming videos carry an embedded softsub stream.

## Goals / Non-Goals

**Goals:**
- Bring a source video into the existing pipeline automatically from an RSS feed or from an operator-supplied magnet, without changing the translate/render/publish stages.
- Keep the operator in control of feed matching via a confirmed, pinned pattern.
- Download without seeding and free the downloaded source once the render is approved.

**Non-Goals:**
- Seeding, ratio management or acting as a torrent provider.
- Batch/season torrents, sidecar subtitle files, or non-RSS discovery sources.
- Changing the existing manual-file intake path or the localization/delivery stages.
- Retrying or re-generating the pattern at poll time (the model is only used during onboarding).

## Decisions

- **Download engine: `aria2c`.** It handles magnet links and `.torrent` files, needs no daemon, and exposes `--seed-time=0` to stop seeding the moment a download completes, `--max-overall-upload-limit` to cap upload during download, and `--bt-stop-timeout` to abort stalled transfers. Alternatives (`transmission`/`qbittorrent-nox`) add a daemon and seeding-oriented configuration; `libtorrent` adds a heavy build. `aria2c` is installed in the worker image.
- **Download is a `media`-lane job.** A new `download` job kind runs `aria2c` into a per-episode directory under `CARDINAL_MEDIA_DIR`, reusing the existing lease, `MAX_ATTEMPTS` retry and backoff. On success it writes `source_path` and enqueues `intake`; on exhausted attempts it records a failure state. This reuses the queue instead of adding a second execution path.
- **RSS polling is a background thread plus a `timed`-lane check job.** A poller started from `worker.run` (like `subscription_worker.monitor`) wakes every 10 minutes, takes an advisory lock so only one process runs it, computes the Tehran weekday, and for each anime whose active pattern has `release_day` in {today, yesterday} enqueues an `rss_check` job. The job fetches the feed, applies the pattern, extracts episode numbers, dedupes against `episodes`, and enqueues `download` jobs. Polling on the day after release absorbs the JST/Tehran offset and late tracker uploads; the unique constraint keeps it idempotent.
- **Pattern onboarding is a one-time, confirmed step.** The panel fetches the feed and lists items; the operator picks one sample; the sample title goes to `model_request` with a prompt that returns a regex containing a named `episode` capture group. The system validates that the regex compiles and matches the sample, previews it over the whole current feed with extracted episode numbers, and stores it as a draft until the operator confirms or edits it. The confirmed pattern is pinned; polling never calls the model again.
- **Torrent source from the feed item.** Build `magnet:?xt=urn:btih:<infohash>&dn=<name>` from the item's Nyaa `infoHash`; fall back to the `.torrent` enclosure/link when no hash is present. Parsing uses the standard library XML parser (RSS 2.0), avoiding a new dependency.
- **Magnet intake extends the existing intake path.** The `/intake` form and `register()` accept a magnet link; when present the episode is inserted with `source_origin='torrent'` and a `download` job is enqueued instead of requiring a local file. Local-file intake keeps working and is recorded as `source_origin='manual'`. Subtitle extraction reuses the existing embedded-stream path in `intake.extract`.
- **Source cleanup on approval.** In `render.review`'s approve branch, when `source_origin='torrent'`, delete the episode's download directory (source plus aria2 control files). Manual sources are never deleted. Rejected renders keep the source so `redo` still works.
- **Schema additions are nullable and additive.** New `animes` columns: `rss_url`, `release_day` (smallint weekday), `rss_pattern`, `rss_sample_title`, `rss_pattern_state` (`draft`/`active`). New `episodes` columns: `source_origin` (default `manual`), `download_state` (`pending`/`running`/`ready`/`failed`), `download_error`, `download_dir`. Existing rows backfill to `manual`, so cleanup never touches operator files.
- **Anime deletion covers downloads.** The existing deletion cleanup (`features/catalog/deletion.py`) also removes any per-episode download directories so deleted anime do not leave torrents behind.

## Risks / Trade-offs

- Model-generated regex may over-match, under-match or backtrack badly → validate compile and sample match, preview over the full feed, cap match time, allow manual edit, and pin the confirmed pattern.
- BitTorrent is tit-for-tat; upload cannot be fully zero during download → cap with `--max-overall-upload-limit`; guarantee zero upload after completion via `--seed-time=0`.
- Day-boundary and timezone drift between Japan airing and Tehran → poll release day plus the next day; dedupe by `(anime_id, episode_num)`.
- A stalled or zombie `aria2c` could hold the media lane → run with a stall timeout and bounded runtime, kill on timeout, and let the job retry policy take over.
- Downloaded media can fill the disk → per-episode directories, delete on approval, and clean up during anime deletion.
- Feed format variance (Atom, missing infohash) → support RSS 2.0 with infohash→magnet and `.torrent` fallback; surface unreadable feeds as a tracking error rather than failing silently.

## Migration Plan

1. Add a PostgreSQL migration with the nullable `animes` and `episodes` columns and the `manual` default backfill; deploy with the new code.
2. Install `aria2c` in the worker image and set the download root under `CARDINAL_MEDIA_DIR`.
3. Existing anime and episodes keep working through the manual path; RSS fields stay empty until an operator configures them.
4. Rollback: revert code and drop the added columns; no existing data is rewritten, and downloaded-source cleanup only applies to `source_origin='torrent'` rows created by this change.
