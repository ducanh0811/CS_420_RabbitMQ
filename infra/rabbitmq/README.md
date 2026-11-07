# Broker configuration

~~~sh
uv run python -m ai_task_assistant.entrypoints.platform setup-topology --apply-policies
~~~

This declares the existing v1 durable exchanges and queues and applies policies.json through the management endpoint. Broker credentials come from the configured AMQP URL; the management URL defaults to the local management UI. The command does not purge, consume, or replay messages.

| Exchange | Queue | Routing |
|---|---|---|
| assistant.tasks | ai.text.q | task.ask.v1 and task.summarize.v1 |
| assistant.notifications | telegram.send.q | telegram.send.v1 |
| assistant.failed | assistant.failed.q | # |

The existing v1 work-queue x-dead-letter-exchange argument is retained for compatibility. The matching dead-letter policy has the same value. An existing hardcoded queue argument takes precedence over a policy; changing queue arguments requires an explicit queue migration, not a destructive redeclaration.

RabbitPublisher requires confirms and mandatory-return errors, publishes persistent reference-only envelopes, and checks positive broker acknowledgement. RabbitConsumer validates payload schema, expected message type, and routing key. Malformed deliveries are rejected without requeue. Callback failures or missing durable-completion decisions requeue with bounded transport backoff.

Publication and consumption use separate channels. Prefetch defaults to one. One sequential consumer processes one message at a time; multiple consumers allow concurrency and do not guarantee result completion order. Member B must return DeliveryDecision.COMMITTED only after its durable next state exists.

Tests use a generated test_ prefix and clean up their own queues/exchanges. Operational status does not consume messages. Explicit failed-message inspection fetches and requeues messages and can change delivery metadata; it never replays them to a work queue.

See [operations](../../docs/member-a-operations.md) and [platform interfaces](../../docs/member-a-platform-contracts.md).
