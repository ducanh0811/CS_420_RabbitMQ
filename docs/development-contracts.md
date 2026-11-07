# Shared base contract

Updated 7 November 2026. This file records the starting interfaces both members can
use immediately. The system design still describes the full intended application.

## Dependency boundaries

Domain uses standard-library immutable dataclasses and enums only. Contracts use
Pydantic to validate external messages. Application ports may refer to domain
entities and versioned message contracts; they never import adapters or features.
Features implement application interfaces. Bootstrap registers concrete adapters.
Pytest import-boundary checks enforce these rules.

## Task lifecycle

`Task.claim` accepts the current generation, time, lease duration, and attempt
budget and returns a processing snapshot with a new token. Attempts count started
calls. Completion/failure/retry requires the same token before lease expiry.
Retry clears the lease and increments the dispatch generation. Terminal tasks
cannot be claimed again. Ownership matches **both** user and chat.

These are pure snapshot rules, not database locks. A SQL repository must check the
stored state/generation atomically when claiming, and stored token/deadline when
saving. A pure method succeeding on an old snapshot does not authorize a database
write. Repository tests must cover concurrent claims and stale completions.

`RetryPolicy` returns base delays for transient errors within the attempt budget.
Jitter, provider retry hints, lifetime deadlines, and timeout cancellation in normal
AI/Telegram workflows remain Member B work. Member A now implements scheduled outbox
publication and expired-lease reconciliation through the additive platform seam.

## Async ports

See `src/ai_task_assistant/application/ports/` for executable signatures:

- `LanguageModel.generate` receives a prompt and saved `ExecutionConfig` and returns
  `GeneratedText`. Fake responses are deterministic and calls are recorded.
- `FeatureHandler` exposes `kind` and `handle`; registry rejects duplicate/missing handlers.
- `TaskRepository` supports add, owned lookup/history, conditional claim, and fenced save.
- `ProcessedUpdateRepository` uses the compound `(bot_id, update_id)` deduplication key.
- `UnitOfWork` groups task/update/outbox/notification writes and commits explicitly.
  Exiting without commit rolls back. Individual repository writes never commit.
- `MessagePublisher.publish` succeeds only after confirmation without a routing return.
- `TelegramSender.send_text` returns the successful chunk's Telegram message ID.

The initial storage seam is preserved. Additive interfaces in platform.py now cover
attempt records; due outbox leasing, publication results and recovery; notification
claims, ordering, chunks and expiry; rate gates; and no-task processed updates. Read
the platform contract record below before implementing callers or updating fakes.

## Broker envelopes

Every message has UUID `message_id` and `correlation_id`, `schema_version=1`, and an
aware timestamp. Task execution uses `event_type=task.execute`, `task_id`, `task_kind`,
and nonnegative `dispatch_generation`. Notification sends reference a notification
and its generation. Failure events reference a task and sanitized error code.

Routing: `task.ask.v1`, `task.summarize.v1`, `telegram.send.v1`, `task.failed.v1`.
The outbox message ID is reused when publication is uncertain. Messages contain
references, not prompt/result text. Extra fields, unsupported versions, malformed
JSON, unknown events, and invalid IDs must be rejected at the adapter boundary.
Transport code must dead-letter these deliveries without requeueing indefinitely.

Adding a task kind requires enum/contract/routing/handler/test changes in one
coordinated PR. Do not silently reinterpret an existing routing key or v1 field.

## What the tests establish

Unit tests cover lifecycle rules, ownership filtering, schema parsing, retry
decisions, injected feature behavior, settings, chunking, and architectural imports.
`tests/fakes/storage.py` demonstrates explicit commit/rollback and conditional
claims with in-process snapshots. It is single-process and does not prove SQL
isolation, thread safety, race safety, or durable recovery.

Integration tests require explicit opt-in and live PostgreSQL/RabbitMQ. They now
cover platform transactions, concurrent claims, real routing and acknowledgement,
and lease/outbox recovery. Local service shutdown checks require an additional
--run-fault-injection flag and are skipped in ordinary CI. The fake feature slice
under tests/e2e/ is still an in-process demonstration; complete Telegram-to-result
acceptance and the shared bot failure matrix remain Member B integration work.

## Member A platform implementation

The initial seam above is now implemented and extended by [platform contracts](member-a-platform-contracts.md). Existing storage.py methods and v1 message envelopes remain compatible. The additive platform.py interfaces cover due publication, attempts, notification leases/chunks, no-task update reservation, recovery, and shared rate gates. Real integration tests establish SQL and broker behavior. Durable Telegram/AI workflows and full user-facing acceptance remain Member B work.
