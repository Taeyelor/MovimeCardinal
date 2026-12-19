# Tasks

## 1. Cleanup and compatibility baseline

- [ ] 1.1 Remove the unused `timedelta` import from `trx_chain.py` and the unused `icon` import from `publication.html`; check Python parsing and Jinja template compilation and confirm other uses of both names remain.
- [ ] 1.2 Record the current CLI commands and flags, Flask URL map and permissions, Telegram callback formats, and worker job registrations as a before/after reference; verify the baseline without starting workers or using production credentials.

## 2. Catalog and localization

- [ ] 2.1 Move catalog writes, reads, covers, links, and deletion behind catalog entry functions. Replace scattered availability checks in Flask, the bot, publication and delivery through catalog-owned helpers; verify archived delivery buttons, panel access, and pending deletion behavior with fixtures, including a PostgreSQL check for the existing lock paths.
- [ ] 2.2 Group intake, translation, proofreading, rendering and rendition review under localization; verify intake deduplication and the translation-to-render handoffs with a fake model response, preserving the English synopsis fallback, ASS timing, and existing job payloads.

## 3. Publication and delivery

- [ ] 3.1 Move publication request and status queries out of Flask handlers; share the eligibility rule with execution while keeping execution-time revalidation. Verify that an unapproved episode cannot be sent and that an uncertain outcome cannot trigger a duplicate send.
- [ ] 3.2 Split archive upload, catalog post creation or refresh, and local cleanup into focused publication operations; verify with a fake Telegram client that retry resumes persisted work and refresh edits the same message ID.
- [ ] 3.3 Split bot callback decoding from catalog, delivery and purchase handlers; use a focused Telegram collaborator in the delivery use case. Verify old callbacks still route correctly and that confirmed rejection, unknown outcome, successful send and timed deletion preserve trial and job semantics.

## 4. Subscriptions and shared infrastructure

- [ ] 4.1 Move gift, sales and payment operations under subscriptions. Give expiry one owner while preserving the database clock and transaction boundaries; verify inactive and active expiry, replay, and concurrent gift/payment extensions with synthetic rows in isolated PostgreSQL.
- [ ] 4.2 Separate chain reading, wallet allocation and Telegram order presentation from subscription rules by passing focused collaborators; verify paused sales still block only new orders, review-required transfers do not auto-credit, and replay cannot credit twice, using fixtures and fake integrations.
- [ ] 4.3 Wire feature handlers at Flask, CLI, bot and worker entry points and update package discovery; verify imports and confirm common infrastructure has no dependency on feature internals and features do not import the top-level entry points.

## 5. Integration verification

- [ ] 5.1 Install a built wheel in an isolated environment and compare the CLI and Flask contracts against the baseline; verify templates, CSS, and migration assets are present and existing job kinds and payloads resolve to the expected handlers.
- [ ] 5.2 Run end-to-end smoke checks with isolated PostgreSQL and fake Telegram/model/wallet/chain collaborators across intake, publication, delivery, deletion and subscription; record differences against existing OpenSpec scenarios and resolve any regression caused by the refactor.
