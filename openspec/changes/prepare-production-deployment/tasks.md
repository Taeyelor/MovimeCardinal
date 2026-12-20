# Tasks

## 1. Linux release images

- [x] 1.1 Build Cardinal from a wheel with pinned inputs, its admin extras, and an explicit build context allowlist. Verify the built image runs the CLI and includes feature modules, SQL migrations, templates and static assets without including local secrets or `var/`.
- [x] 1.2 Package FFmpeg, FFprobe, libass, libx265, Vazirmatn and a pinned Linux Telegram Bot API build for the documented architecture. Verify filter and encoder availability, font discovery, and the Bot API executable on the target architecture; document input versions and asset provenance.

## 2. Production runtime

- [x] 2.1 Add the production Compose configuration with PostgreSQL readiness, a one-shot migration gate and supervised bot, worker, admin and Bot API services. Provide a secret-free settings example and first-start instructions; validate the resolved configuration and verify that an unsuccessful migration prevents application startup in staging.
- [x] 2.2 Configure Bot API bind and client endpoint settings for the production network while preserving the existing loopback defaults. Verify the client accepts the configured internal endpoint, rejects unexpected plain HTTP endpoints, and that the API and database have no published ports.
- [x] 2.3 Configure persistent mounts, stable absolute media paths, service identities and file permissions. Document host provisioning and verify the worker and Bot API see the same output while service recreation preserves data and inbox remains read-only to the app.
- [ ] 2.4 Wire up private HTTPS with an explicitly trusted proxy peer and retained panel access controls. Document certificate, operator bootstrap and host interface setup; verify panel login and a CSRF-protected action through the proxy and confirm no panel access from outside the private network.
  Remaining: verify rejection from an untrusted network against the actual deployment boundary; local HTTPS and CSRF checks passed. The private host port is configurable to avoid the existing Coolify proxy's port 443.

## 3. Health and release operations

- [x] 3.1 Add checks for database and panel readiness, Telegram polling and worker lane progress, plus failed or overdue work. Document collection, thresholds, log access and recovery actions; verify a stalled component is reported separately from a healthy database and that an idle worker is not falsely flagged.
- [x] 3.2 Document and exercise an isolated backup and restore of PostgreSQL and matching files, including Bot API state handling and secret provisioning. Verify recovered catalog and subscription records, cover and inbox files, and files referenced by pending jobs.
- [ ] 3.3 Write the startup, pilot cutover, upgrade and rollback procedures, with a compatible-image rollback path and an incompatible-schema restore path. Rehearse both in staging, recording the recovery point and how to reconcile Telegram side effects.
  Remaining: rehearse upgrades and both rollback paths with distinct application releases, live Bot API state, and Telegram reconciliation. A local isolated rehearsal exercised tagged images of the same application, compatible and incompatible synthetic schema changes, and matching database and file restoration.

## 4. Release acceptance

- [ ] 4.1 Start the release on a clean Linux Docker host using the runbook, separate Telegram staging credentials and sales off. Ingest a permitted clip, run translation and render, approve and publish both renditions, and verify playable Persian subtitles, selected-quality delivery and scheduled deletion. Include a valid media file above the cloud upload limit and verify private admin access.
  Remaining: repeat release acceptance on a clean Linux Docker host; the Docker Desktop exercise, recipient-side playback and synthetic 51 MB upload passed locally. The inspected Coolify host has existing workloads and is below the documented resource target.
- [x] 4.2 Recreate services with queued work, verify recovery without a second polling instance, and confirm test delivery from the restored staging installation. Record the release identifiers, checks and outcomes before declaring deployment readiness.
