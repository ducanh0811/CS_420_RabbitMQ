# Member A: dispatch and reconciliation

Implement leased due-row claims, confirmed mandatory publication, and recovery of
expired task/notification/outbox leases. Work only against application ports.
An uncertain publish can repeat the same message ID; it cannot drop the intent.
Schedule retries with `available_at`; do not use immediate requeue loops.
