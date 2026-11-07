# Outbox and recovery workflows

Dispatcher claims one due outbox row in a short committed transaction, publishes outside SQL, and records positive confirmation using its still-valid token. Failed or uncertain publication remains recoverable with the original message ID. Publication retries have bounded backoff; a stale publisher cannot mark a replaced claim complete.

LeaseRecovery reconciles expired processing/sending snapshots and commits their next outbox intents together. It uses shared domain expiry transitions and persisted attempt limits. Notification failure does not change a completed task's status. Known successful chunks can settle an expired notification without another external send.

Bootstrap and entrypoints own concrete wiring. These application modules import only ports, contracts, domain, and standard library. Member B's normal execution and delivery flows must similarly commit their next state and intent before returning a durable acknowledgement decision.
