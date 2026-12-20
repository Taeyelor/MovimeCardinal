# Production Deployment

## Purpose

Give Cardinal operators a repeatable way to run the complete service on one Linux host, check its health, and recover its persistent state.

## ADDED Requirements

### Requirement: Repeatable startup
The production release SHALL start from versioned deployment inputs on a supported Linux host and gate application startup on a ready database and successful schema migration.

#### Scenario: Fresh installation
- **WHEN** an operator deploys the release on an empty host with valid settings and required external credentials
- **THEN** PostgreSQL, the bot, worker, authenticated panel and local Telegram Bot API become ready without using developer-machine binaries or manual shell sessions

#### Scenario: Migration fails
- **WHEN** the migration exits unsuccessfully
- **THEN** application services for that release do not start and the operator can identify the failed migration

### Requirement: Protected service access
The production release SHALL provide authenticated panel access over HTTPS, support a public Coolify hostname or a private network, keep PostgreSQL and the local Telegram Bot API off host-published ports, and obtain credentials at runtime.

#### Scenario: Network exposure and secret check
- **WHEN** an operator inspects the built images and sample settings and checks access from an untrusted network
- **THEN** credentials are absent from the artifacts, the panel requires authentication over HTTPS, and neither PostgreSQL nor the local Telegram Bot API has a published port

### Requirement: Media pipeline on Linux
The production release SHALL support ingest, Persian subtitle rendering and delivery of full episodes via the local Telegram Bot API.

#### Scenario: Render and deliver from the installed release
- **WHEN** an operator ingests and approves a permitted test clip in staging
- **THEN** the worker produces playable 720p and 1080p versions with readable Persian subtitles, publishes both to the test archive, and the bot delivers the selected version
- **AND** release verification includes a valid test video above the application's cloud upload limit and confirms its delivery and scheduled message deletion

### Requirement: Observable runtime health
The production release SHALL expose operator checks that distinguish healthy database access, panel readiness, active bot polling and progressing worker queues.

#### Scenario: Work stops while PostgreSQL remains available
- **WHEN** the polling loop or a worker queue stops making progress beyond its configured threshold
- **THEN** the affected component is reported degraded with a signal that can be collected by monitoring

### Requirement: Persistent state recovery
The production release SHALL preserve required state across service recreation and document how to back up and restore a consistent set of data.

#### Scenario: Restore to a replacement staging host
- **WHEN** an operator restores a backup to an empty compatible staging installation
- **THEN** PostgreSQL records, cover and inbox files, and media still referenced by pending work are available and a test delivery succeeds

### Requirement: Recoverable upgrades
The production release SHALL document how to retain the previous release and choose a rollback procedure based on database compatibility.

#### Scenario: Upgrade fails after an incompatible schema change
- **WHEN** the new release fails its checks and its schema cannot run the previous release
- **THEN** the operator has a verified procedure to restore pre-upgrade state and restart the previous release, with the recovery point documented
