# Tasks

## 1. Schema and worker image

- [x] 1.1 Add a PostgreSQL migration with nullable `animes` columns (`rss_url`, `release_day`, `rss_pattern`, `rss_sample_title`, `rss_pattern_state`) and `episodes` columns (`source_origin` defaulting to `manual`, `download_state`, `download_error`, `download_dir`), backfilling existing episodes to `manual`; verify the migration applies cleanly on a populated database and existing rows read `source_origin='manual'`.
- [x] 1.2 Install `aria2c` in the worker image and define the download root under `CARDINAL_MEDIA_DIR`; verify `aria2c --version` runs in the built worker image and the download root resolves inside the mounted media path.

## 2. RSS parsing and pattern onboarding

- [x] 2.1 Implement RSS 2.0 parsing that extracts each item's title, Nyaa `infoHash`, and `.torrent` enclosure/link, building a magnet from the infohash with a `.torrent` fallback; verify against sample feed fixtures including a missing-infohash item.
- [x] 2.2 Implement model pattern generation that sends the selected sample title to `model_request`, parses a regex with a named `episode` group, validates that it compiles and matches the sample, and previews matches with extracted episode numbers over the current feed; verify tests for valid, invalid, and manually edited patterns.
- [x] 2.3 Persist the pattern as `draft`/`active` and add panel endpoints to fetch the feed list, generate the pattern, preview matches, and confirm/edit to activate; verify the panel flow activates only after operator confirmation and that polling never calls the model.

## 3. Scheduler and automatic download

- [x] 3.1 Add a background poller thread with an advisory lock that, every 10 minutes, selects anime whose active pattern has `release_day` in {today, yesterday} by Tehran weekday and enqueues a `timed`-lane `rss_check` job; the job applies the pattern, skips episodes already present by `(anime_id, episode_num)`, and enqueues `download` jobs for all new episodes in order. Verify tests for day selection, dedupe, and multi-episode catch-up.
- [x] 3.2 Add a `media`-lane `download` job that runs `aria2c` into a per-episode directory with `--seed-time=0`, an upload cap, and a stall timeout, reusing the job retry policy; on success it sets `source_path` and enqueues `intake`, and on exhausted attempts it records `download_state='failed'` and `download_error`. Verify tests for completion, stall/retry, and exhausted attempts.

## 4. Magnet intake and source cleanup

- [x] 4.1 Extend the `/intake` form and `register()` to accept a magnet link, inserting the episode with `source_origin='torrent'` and enqueuing a `download` job while keeping the existing local-file path as `source_origin='manual'`; verify tests for both paths and that embedded softsub extraction still runs after download.
- [x] 4.2 In `render.review`'s approve branch, delete the episode's download directory only when `source_origin='torrent'`; verify tests that an approved torrent source is removed, a manual source is retained, and a rejected render keeps its source for redo.
- [x] 4.3 Extend the anime deletion cleanup to remove per-episode download directories; verify a deletion test leaves no downloaded media for the deleted anime.

## 5. Visibility and documentation

- [x] 5.1 Show download state and error on the episode page alongside the existing pipeline status; verify the panel renders a failed download with its error and hides publication actions.
- [x] 5.2 Document RSS onboarding, release-day scheduling, magnet intake, and the `aria2c` worker requirement in `README.md`; verify the documented steps match the implemented panel flow.

## 6. Integration verification

- [x] 6.1 Exercise an end-to-end run with a sample feed: poll → download (stubbed `aria2c`) → intake with embedded softsub → translate/proofread/render → approve deletes the downloaded source; verify each stage hands off and no source file remains after approval.
