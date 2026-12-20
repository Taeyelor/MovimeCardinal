# Deployment validation

## Local Docker Desktop exercise

- Date: 2026-12-20. Ran the production Compose stack under Docker Desktop on macOS, with amd64 images, a separate database and dedicated test Telegram settings. This does not establish acceptance on a clean Linux host.
- PostgreSQL, migration, admin, proxy, Telegram Bot API, bot, and worker started successfully. Bot and worker health checks passed, sales were off, and `telegram-check` succeeded.
- A five-second synthetic clip and two English subtitle lines passed intake, actual translation, proofreading and rendering. The output files were HEVC/AAC at 1280×720 and 1920×1080; a sampled 720p frame showed readable Persian subtitles.
- Approved and published the synthetic episode: both archive messages and the catalog message were recorded as sent. A separate valid synthetic MP4 padded with an MP4 free atom to 51,000,000 bytes was sent to the test archive through the local Bot API. This verifies the upload path, not a representative large-video encode or private delivery.
- A test user requested the 720p rendition; the delivery was recorded as sent and the scheduled `delete_delivery` job completed without an error approximately one minute later. The recipient confirmed receiving the video and its subsequent deletion; playback was not explicitly confirmed.
- Recreated the bot and worker containers after the queue drained; both returned to healthy status. This did not test recovery with queued work.
- HTTPS login and CSRF-protected logout through the local proxy succeeded; a POST without a CSRF token returned HTTP 400. The certificate was self-signed; access from an untrusted external network was not tested.
- Recipient-side playback was subsequently confirmed for the restored-installation delivery below; the complete Linux host acceptance exercise remains unverified.

## Local queue and restore exercise

- Recovery point: 2026-12-20T18:06:48Z. With the worker stopped, queued intake for a second synthetic episode; then stopped the remaining writers and backed up PostgreSQL and the matching inbox, media, covers, and actual test Bot API state.
- Restored the database into a separate empty PostgreSQL instance and extracted the matching file archive into a separate directory. Verified the test catalog title, two episode records, one recorded delivery, the pending intake job, its source and subtitle files, both existing renditions, and the presence of Bot API state files. The restored database had one user and no subscription records, and no cover fixture was verified.
- Supplied the restored installation with a separate local configuration file. The restored Bot API and bot were not started: the original test bot resumed polling, so activating the restored copy would risk concurrent polling or divergent Telegram state. A delivery from the restored installation is therefore still unverified.
- Recreated the original services with the queued intake. The intake, translation, proofreading, and render jobs completed on their first attempts; the second episode reached review, the worker health check passed, and one bot container was running. This covers pending work, not interruption during an active lease.
- The restored PostgreSQL container was stopped after inspection; its volume and the restricted local backup were retained. No production server or clean Linux Docker host was involved.

## Live local recovery and delivery

- Date: 2026-12-20. Docker Desktop on macOS ran the dedicated test installation using the `local-check` release. Recovery point: 2026-12-20T18:20:49Z.
- Killed the worker during a running render with an active lease, restarted it, and observed the same job complete on attempt two after its lease expired.
- Created a synthetic cover, catalog entry and subscription record, queued a new intake, stopped the writers and backed up PostgreSQL together with the matching inbox, covers, media and actual test Bot API state. Restored them to a new database and directory with separately provisioned configuration. Verified the synthetic subscription and cover, pending job and input files, catalog data, prior media, and Bot API state.
- Kept the original bot and Bot API stopped and started the restored installation; only one bot container was running. The restored pending intake, translation, proofreading and render jobs completed, and the episode reached review.
- The restored installation sent the previously published 1080p rendition to the test recipient via the application's delivery operation. Telegram returned success, the delivery record was marked sent, and the scheduled deletion job completed without error. The recipient's temporary one-hour test subscription was reverted immediately after sending. The rendition was sent again at the recipient's request, and the recipient confirmed it played correctly.
- Image IDs: app `sha256:13495b14ff239da6614fc57681bff0f1ed462bd64c6cb95f4c7b50776c64f7c8`, worker `sha256:9986a1752d483e386938da6833ba3ad7eded28d478b8fd9fbc1eb6a7c7748ddd`, Bot API `sha256:4064cdd5826fd9edb483823a60f9e7fe5c01dd7188f57b803588718f42a4ce17`, PostgreSQL `sha256:1b1eb5b6a5814539681da4115da7c68dba070af277f94e0a771b05d3b2ff4b3a`.
- The restored installation remains the active local test stack. Do not restart the original bot or Bot API in parallel; the original snapshot is older than the new delivery and must not be resumed without reconciling Telegram side effects. This was not a clean Linux host test.

## Worker image

- Built `cardinal-production-check:worker` for Linux amd64 on 2026-12-20.
- Within a network-disabled container, verified the FFmpeg `ass` filter and `libx265` encoder, FFprobe 7.1.6, and Vazirmatn font discovery. Setting `XDG_CACHE_HOME=/tmp` avoids fontconfig cache warnings for the unprivileged user.
- Rendered a one-frame synthetic ASS subtitle to HEVC and confirmed its codec with FFprobe. This was a functional smoke test, not a visual review or full-resolution production render.
- Built the pinned Telegram Bot API source for Linux amd64. In a network-disabled container, `--version` returned 10.5, `--help` included local mode, and `ldd` reported no missing libraries.
- The managed local API opened its port and shut down with synthetic API credentials and container networking disabled; this did not verify any Telegram account or delivery.
- The full release acceptance test still requires a clean Linux Docker host.

## Local rollback drill

- Date: 2026-12-20.
- Environment: temporary, isolated Compose projects using synthetic PostgreSQL data on Docker Desktop. This was not a clean Linux staging host.
- Application image: `cardinal-production-check:app`, image ID `sha256:546065004bcbb395b5ef3d607a82c125e981a9c08a7b019c14847e45edede34d`.
- Recovery point: database dump after inserting one test title, before either test migration. The restore drill finished at 2026-12-20T16:35:55Z.
- Compatible case: an additive test migration was applied; the prior application image could still insert a title.
- Incompatible case: a later test migration renamed the titles table; the prior application failed as expected. Restoring the pre-upgrade dump into a separate empty database recovered the original test title and allowed the prior migration command to run.
- Scope: these checks exercised schema compatibility and database restore only. They did not exercise a full release, matching file snapshots, Bot API state, or Telegram reconciliation. Those remain part of the staging rehearsal.

## Isolated local release rollback exercise

- Date: 2026-12-20. Restored the 2026-12-20T18:20:49Z test snapshot to a separate Docker Desktop project, using a separate PostgreSQL volume and extracted file tree. The live test installation remained running; no second bot or Bot API was started.
- Built two distinct application image IDs from the same application image, changing only image metadata. With a synthetic additive database change, started the newer tagged admin image, checked panel health and inserted a test title; returned to the prior tagged image, checked panel health and inserted another title. This tests image replacement mechanics, not an upgrade between different application versions.
- Renamed a database column in the isolated copy and confirmed that the prior application failed on the incompatible schema. Restored the original dump into a separate empty database and verified that the prior application could insert a title and read recovered catalog and pending-job records. The two post-snapshot test titles were intentionally absent from the restored database.
- Compared SHA-256 hashes of the restored cover, inbox video, media rendition and three Bot API state files with the matching file archive; all matched. The prior application could read the restored cover and inbox file. The copied Bot API state was not activated and no external effects or Telegram reconciliation were exercised.
- The isolated admin and database containers were stopped, with their data retained. A full upgrade and rollback of distinct releases, live Bot API state, and reconciliation of Telegram effects remain unverified.

## Coolify host inspection

- Date: 2026-12-20. Inspected the provided Linux host without deploying or modifying its services. It has two CPUs, 3.7 GiB RAM, no swap, and 24 GiB free disk space; existing Coolify and other services share these resources. This is below the documented production sizing target.
- The existing proxy listens on host ports 80 and 443. Made the Cardinal private host port configurable and checked the resolved Compose configuration for both the default port 443 and an explicitly configured loopback port 18443. Neither configuration was started on this host.
- The host firewall reported inactive, and a TCP connection from the workstation to the existing MongoDB port 27017 succeeded. This establishes external reachability from that workstation, not whether MongoDB allows authentication or data access. Restrict access using the appropriate provider and host controls without disrupting existing services.
- This host already runs other workloads, so it is not a clean Linux host. No Linux release acceptance, external private-panel test, distinct-release rollback, or Telegram reconciliation was performed here.
- The operator subsequently requested a publicly reachable HTTPS panel behind Coolify at `vdd.helium.cloudtouch.ir`; its DNS A record resolved to the inspected host.

## Coolify public panel preparation

- Built the dedicated amd64 panel-proxy image and validated its Nginx configuration. Resolved the Coolify Compose configuration with no published host ports for the proxy, PostgreSQL or Bot API.
- On a separate local Compose project, started only PostgreSQL, migration, admin and the public panel proxy. A request through the proxy redirected anonymous users to login; login with an isolated temporary operator succeeded and set a Secure session cookie. A login POST without a CSRF token and a request with an untrusted Host header returned HTTP 400. This tested the internal HTTP hop, not the public edge certificate.
- Created a Coolify service and assigned the requested hostname. An initial migration encountered a `postgres` DNS collision with another Coolify service and failed authentication; dedicated internal aliases fixed the collision and the migration then exited successfully.
- Cutover recovery point: 2026-12-20T19:47:47Z. Stopped the local bot, worker, admin and Bot API, then backed up PostgreSQL and matching files. Verified backup SHA-256 values after transfer, restored into the empty server database and data directory, and compared the content hashes of 21 restored files against the archive. There were no running or pending jobs at cutover.
- Started the restored services on the existing Linux host. PostgreSQL, admin, Bot API, bot and worker reported healthy; migration exited 0, the Telegram channel and bot database checks passed, and sales remained off. The source bot and Bot API remain stopped. This host has other workloads and does not satisfy the clean-host acceptance test.
- The public hostname redirected HTTP to HTTPS and a client validated its certificate. Anonymous access redirected to login; a real operator login, authenticated page, CSRF-protected logout and post-logout rejection succeeded. A login POST without CSRF returned 400. The server deployment has not yet been qualified with a new render or Telegram delivery.
- Added a panel-proxy health check against its local login endpoint; the deployed Coolify proxy reported healthy.
- Corrected the panel's `Referrer-Policy` to `same-origin`: the prior `no-referrer` policy prevented browsers from satisfying the HTTPS CSRF referrer check. After redeploying admin, verified the response header, a successful login and authenticated page, and rejection of a POST without a CSRF token.
