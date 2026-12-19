# Design

## Context

See [proposal.md](proposal.md) for motivation. The CLI currently wires the worker registry and runs commands; Flask blueprints own web routes; `bot.dispatch` owns callback parsing and calls several capabilities directly. PostgreSQL transactions, row and advisory locks, and durable jobs are part of current behavior. Existing OpenSpec scenarios and README acceptance notes provide the regression baseline; no automated suite was found in the application source.

## Goals / Non-Goals

**Goals:** Organize behavior by use case, give shared rules named owners, and separate entry-point concerns from operations and their I/O. Keep database operations local to the feature that owns them.

**Non-Goals:** No rewrite into global controller/service/repository layers, new framework or DI container, new database schema, or new product behavior. Preserve operational interfaces, including reconciliation commands and legacy synopsis handling.

## Decisions

1. **Use feature packages with explicit entry functions.** Use `cardinal.features` with catalog (metadata, covers, links and deletion), localization (intake, subtitle extraction, translation, proofreading, rendering and review), publication (request, execution, refresh and reconciliation), delivery (browse endpoints delegate to catalog; deliver, reconcile and delete timed messages), and subscriptions (grants, access expiry, sales, orders and TRX monitoring/review). Separate mixed concerns such as catalog writes currently in intake and Telegram order presentation currently in TRX orders where the move clarifies ownership. Keep entry adapters as small Flask decorators/request handling, Telegram callback decoding and response formatting, CLI argument handling, or worker registration. Shared infrastructure such as migration runner and job executor stays common and does not import features. This puts code that changes together nearby and avoids a second directory hierarchy organized by technical layer.

2. **Let catalog own availability, with separate read and guarded operation helpers.** Move the existing availability rules out of consumers; expose named list/lookup queries or a feature-owned predicate for list filtering and separate guards for mutations or external sends. Reuse existing transaction and locking scope, including the delivery advisory lock and deletion/publication coordination. Keep pending deletion distinct from a missing title where callers need that distinction. A generic lock or repository wrapper would obscure these differences and risks changing concurrency.

3. **Let publication own request and execution eligibility.** Move blueprint SQL and the decisions about job creation into the publication use case. Distinguish request-time checks from execution-time revalidation using the same underlying rules; a render or destination can change after enqueue. Keep explicit operator audit and execution outcomes, uncertainty/reconciliation, and stable message identity on refresh. Separate archive upload, catalog post update, and local cleanup into focused operations under the same publication flow; preserve ordering and recorded checkpoints. Keeping the rules in the blueprint would leave CLI and worker callers with a separate authority.

4. **Share expiry calculation, retain source-specific writes.** Give the subscriptions feature one expiry rule: add duration to the later of database time and current expiry. Keep the database clock and interval semantics; preserve gift-only date range validation, locking, confirmation IDs and audit, and payment-only review, credited-order uniqueness and notification. Pass the existing transaction to this rule, with no extra commit or race-prone read before updating. Share neither the full gift nor payment lifecycle.

5. **Pass collaborators at the boundary.** Build production clients and connection factories at entry points or composition functions. Use small callables or structural contracts only where a substitution is useful (model request, Telegram send/edit/copy/delete operations, wallet allocation, chain reader). Keep feature SQL and PostgreSQL transaction ownership clear. Preserve Telegram rejected/uncertain outcomes across real adapters and doubles. Keep protocol-wide adapters shared without creating interfaces for each SQL query or changing external integrations.

6. **Move incrementally and check packaging.** Keep the `cardinal` console script, Python module startup, Flask template/static lookup, and worker registry compatibility. If introducing subpackages, update the explicit setuptools package configuration so wheels include them. Preserve persisted job names and payload fields so running workers can pick up queued jobs after restart.

## Risks / Trade-offs

- Concurrent deletion, delivery, or publication could pass stale checks → verify active state under the existing locks and exercise the competing paths on an isolated PostgreSQL database.
- Payment or grant might extend twice or lose an extension → preserve atomic writes and assert replay and interleaving behavior with fixture rows, without live payments.
- A move can break dynamic dispatch or installed assets without failing a source-tree import → check an installed wheel, render representative templates, and resolve previously persisted job payloads.
- Shared code can hide different policies → centralize only the parts with the same rule and keep request, execution, and presentation decisions explicit.

## Migration Plan

Apply in small steps: remove the confirmed dead imports, establish a regression baseline, then move one feature at a time and verify the packaged application. No database migration or job rewrite is planned. Roll back by redeploying the previous package; persisted jobs and data remain compatible.
