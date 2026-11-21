# Member A platform interfaces

The platform implementation extends the shared base without changing v1 broker envelopes or existing routing keys. This is the coordination record for Member B; peer review is still required before merging.

## Public interfaces under test

- PostgreSQL unit of work and repositories: explicit commit/rollback, ownership lookup, concurrent claims, delayed work, and stale-token fencing. Live tests establish PostgreSQL behavior; in-memory fakes do not.
- Rabbit publisher and consumer: mandatory confirmed publication, schema/type/route validation, malformed-message dead-lettering, and explicit durable acknowledgement decisions. A valid consumer callback owns the application transaction.
- Dispatcher and lease recovery: committed outbox publication, stable IDs across uncertain publication, expired-lease reconciliation, and independent task/notification outcomes. These do not implement Telegram intake or inference.

## Compatibility and ownership

The original application/ports/storage.py remains intact. The additive interfaces and immutable persistence records live in application/ports/platform.py. application/ports/delivery.py adds DeliveryDecision.COMMITTED and RETRY_LATER. The application layer still imports no concrete adapters, features, or bootstrap. Member A is the sole editor of these additions in this change.

Notification gains an optional lease_until field and pure claim/outcome methods. Existing pending notification construction is unchanged. Pure expiry transitions live in domain/recovery.py so reconciliation and future callers share the same rules. Task computation and notification delivery retain separate budgets and outcomes.

## Admission and transaction rules for Member B

Reserve a Telegram update with updates.reserve before creating a candidate task. The compound key serializes concurrent admissions. A False result means the update already exists; find returns its original task ID. contains distinguishes an already processed no-task update from an absent update. Roll back any candidate writes before returning the original admission. The task foreign key is deferred until commit so a reservation can precede its task insert.

One admission transaction writes the reservation, task, accepted notification, and relevant outbox intents. Individual repository writes flush but never commit. Exiting a unit of work rolls back all uncommitted work. Use a new unit-of-work instance per transaction and per concurrent coroutine.

## Claims and outcomes

Claims require a current generation, due time, and an available attempt budget. The first claim freezes its attempt limit in storage. Each task claim records a started attempt. save_claimed checks the current stored lease and reconstructs the permitted outcome from the current locked snapshot; a stale snapshot cannot alter task identity or replace newer work. Pass a fresh aware UTC now for each operation.

For delayed retries, pass the same available_at to save_claimed and the next outbox intent. Commit both together before acknowledging the old broker delivery. Do not hold a transaction during AI, Telegram, or RabbitMQ publication.

Notification claims serialize per task and wait for all earlier ordinals to settle. Prepare deterministic chunks before sending. After each successful send, persist its Telegram message ID in a short committed transaction. Known successful chunks survive retries. Complete delivery only after every saved chunk has an ID. Reconciliation recognizes already saved successful chunks; ambiguous HTTP outcomes can still duplicate a reply.

## Recovery and transport

Recovery uses stored attempt limits. An expired worker either advances to a new generation with a delayed job, or fails with a failure envelope and a separate user-notification intent. Expired send leases recover independently. Active leases are left alone. Outbox claims become eligible automatically after expiry; republishing preserves message_id.

Consumer callbacks return COMMITTED only after the durable next state exists, including a verified terminal duplicate or a durably scheduled retry. RETRY_LATER leaves the original delivery recoverable and the transport backs off. Missing or incorrect callback decisions do not acknowledge. Invalid payloads are rejected without requeue to the configured failed exchange.

## Shared sending controls

controls.acquire_rate checks all named gates in one transaction. Returning now reserves all requested intervals; returning a later time reserves none. Commit a successful reservation before the send. controls.heartbeat and controls.status expose process liveness and payload-free operational counts. Gateway readiness remains a Member B integration task.

These platform interfaces are implemented and exercised independently of the unfinished Member B bot workflows. Do not describe their tests as a completed production Telegram assistant.

## Member B retry-budget handoff

Task and notification snapshots now expose optional `attempt_limit`, matching the
existing nullable PostgreSQL columns. First claim freezes the limit; subsequent
application retries and expiry transitions use that saved budget even if runtime
configuration changes. Dataclass-based SQL snapshot conversion maps the existing
field directly; this is not a schema revision or v1 broker-envelope change.

Member B is the sole editor of the snapshot addition in this milestone. Offline
regressions cover configuration changes and refusing AI calls after an expired
claim commit. Real SQL/broker acceptance and teammate review remain separate gates.
