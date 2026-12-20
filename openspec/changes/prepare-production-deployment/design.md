# Design

## Context

See [proposal.md](proposal.md) for motivation. The CLI already has separate bot, worker, admin, local API and migration commands. PostgreSQL migrations take an advisory lock, and the bot guards polling with a database lock. Today `--check` only exercises PostgreSQL. Both the panel and managed Bot API listen on loopback; the Telegram client also rejects plain HTTP outside loopback. Local video uploads pass an absolute file URI to the Bot API.

## Goals / Non-Goals

**Goals:** Make a clean Linux host sufficient for the full workload, keep the host's private interfaces deliberate, and give operators a release and recovery procedure with verifiable results.

**Non-Goals:** Kubernetes, replicas or automatic failover, a new CI provider, a new wallet stack, or changes to application workflows.

## Decisions

- **Keep production Compose separate from the pilot configuration.** Use versioned release images and Compose commands for bot, worker, admin and the one-shot migration. Build the app as a wheel, including feature modules, SQL migrations, templates and static assets; package the Linux media tools and a verified Vazirmatn asset. Pin build inputs and the official Bot API source or binary for the documented Linux architecture. This gives operators one release definition without requiring host Python, FFmpeg or developer artifacts.
- **Use container networks and an HTTPS reverse proxy.** Preserve existing loopback defaults for pilot use; production explicitly configures bind addresses and authorizes only the configured internal HTTP Bot API endpoint. Keep the Bot API on a network shared with its required clients only, with outbound Telegram access and no host-published port. Support the private HTTPS proxy and a Coolify deployment where the existing edge proxy terminates public HTTPS and routes to a dedicated internal panel proxy. The dedicated proxy replaces forwarded scheme headers, and the panel trusts only that proxy peer. Keep PostgreSQL unpublished. Prefer service DNS and independent restarts to sharing a network namespace between services.
- **Mount data by role.** Give PostgreSQL and Bot API dedicated persistent storage. Keep inbox, working media and covers at stable absolute paths. Mount published media at the same absolute path in the worker and Bot API, read-only for the latter. Share covers with their readers, keep inbox read-only to app consumers, and make the Bot API state directory owner-only. Set explicit service identities and pass only the configuration each service uses; exclude local env files and `var/` from build context.
- **Separate boot readiness from runtime progress.** Gate application startup on PostgreSQL readiness and migration success. Check the local Bot API before starting its clients. Use a timestamp after a successful poll, including empty responses, and per-lane worker progress or lease signals with thresholds that allow long renders and idle queues. Surface failed and overdue work separately from DB connectivity. Let Compose restart exited processes, and document how alerts and operator remediation handle a running but unhealthy process. Retain the existing single-poller guard and test shutdown during queued work.
- **Treat recovery as part of the release.** Record image versions and a matching database and file backup. Quiesce writers while taking the logical PostgreSQL backup and file snapshot. Include covers, inbox and media referenced by pending work, and preserve Bot API state according to the documented cutover/restore procedure. Store restricted backups encrypted off-host, manage secrets separately, and check restore on an isolated host before accepting the release.

## Risks / Trade-offs

- Long renders can fill the disk or delay work → test representative load and set disk and queue age alerts using the PRD sizing as a starting point.
- Bot API and worker can look healthy while file ownership blocks publication → verify mounted paths and permissions with an upload above the cloud limit.
- Restoring an older database may leave Telegram messages created after the recovery point → stop writers and reconcile publication, delivery and pending work before resuming.

## Migration Plan

1. Check architecture, storage, HTTPS access and external credentials; qualify the release with a dedicated test bot and channels. Leave sales off.
2. For a pilot cutover, stop legacy bot, worker and panel writers, capture the DB and file snapshot, and preserve or relocate referenced paths. If changing from the cloud API, follow the documented Telegram transition; avoid concurrent polling and verify channel permissions before enabling service.
3. Start the new release, run migrations, bootstrap the panel operator where needed, and check both media delivery and runtime signals.
4. Roll back image versions only when the schema is compatible. Otherwise stop writers, restore the recorded pre-upgrade database and matching files, restart the previous release, and reconcile any Telegram effects after the recovery point.
