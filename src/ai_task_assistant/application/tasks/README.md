# Member B: task use cases

Implement submit, execute, owned status, and history against `application/ports/`.
Admission must atomically write the task, processed update, accepted notification,
and both outbox intents. Keep attempts and result/notification writes atomic.
Do not import PostgreSQL, RabbitMQ, Telegram, or a concrete feature implementation.
The registry is injected; only bootstrap knows concrete implementations.
