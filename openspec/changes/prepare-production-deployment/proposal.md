# Proposal

## Why

Cardinal's Compose file runs only PostgreSQL; the pilot instructions start the application processes manually and rely on local media tools and a developer machine's Telegram Bot API binary. Operators need a repeatable Linux release that can start from a clean host and recover service and data after an interruption.

## What Changes

- Provide a single-host production Compose stack for PostgreSQL, a one-shot migration, bot, worker, authenticated admin panel, and local Telegram Bot API. Package the application, Linux media dependencies, and Persian font reproducibly.
- Define service networking, HTTPS panel access through a private proxy or the public Coolify proxy, persistent storage and shared media paths, and per-service configuration without shipping secrets.
- Add operational checks and a runbook for first install, pilot cutover, restart, upgrade, rollback, backups, and restore.
- Qualify the release on a clean Linux Docker host with real rendering and test Telegram delivery. Keep TRX sales off by default; payment infrastructure and high availability are outside this change.

## Capabilities

### New Capabilities

- `production-deployment`: Repeatable installation, authenticated HTTPS panel access, runtime health, and release and state recovery for Cardinal on a single Linux host.

### Modified Capabilities

## Impact

Adds production images, Compose configuration, a settings example and operational documentation. Touches app startup and endpoint configuration where container networking and health checks require it. Preserves existing pilot commands, business rules, and PostgreSQL data.
