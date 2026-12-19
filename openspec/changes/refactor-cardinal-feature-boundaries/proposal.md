# Proposal

## Why

Cardinal already separates several capabilities, but changes to anime availability, publication, and subscription expiry still reach across unrelated entry points. Clear ownership of those rules will make changes easier to reason about and reduce the chance that the bot, admin panel, CLI, and worker disagree.

## What Changes

- Remove the unused `timedelta` import in `trx_chain.py` and the unused `icon` macro import from `publication.html`. The macro itself and other live imports stay.
- Group catalog and deletion, episode processing, publication, delivery, and subscriptions around their use cases. Keep Flask routes, Telegram callbacks, CLI commands, and worker registration as entry points into those use cases.
- Give catalog availability, publication eligibility, and subscription expiry one owner each. Preserve the transaction, locking, and retry behavior around each operation.
- Pass narrowly scoped dependencies into the flows that need them so behavior can be checked without real Telegram calls, model requests, or payments.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None. Existing OpenSpec scenarios remain the acceptance baseline; this change has no behavior delta.

## Impact

The Python package, entry points, package discovery if subpackages are added, and one Jinja import may change. Keep CLI commands and flags, Flask routes and permissions, Telegram callback values and links, job lanes/kinds/keys/payloads, migration files, and the database schema compatible. No new runtime dependencies, deployment services, or live side effects are required to validate the refactor.
