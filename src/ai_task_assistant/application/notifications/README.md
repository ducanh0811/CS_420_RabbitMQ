# Member B: notification orchestration

`DeliverNotification` implements independent claims, accepted-before-final ordering,
saved successful chunk IDs, and bounded retries through the existing platform
interfaces. Deterministic chunking is injected by bootstrap; already saved chunk
boundaries are reused. Each successful chunk ID commits before the next send.

Shared bot-wide and per-chat rate gates commit before network calls. Telegram
retry hints schedule a new generation via outbox, without holding a transaction
during the request or a rate wait. The saved first-claim attempt limit controls
exhaustion. Delivery completion requires every chunk ID to be saved.

No AI port is invoked while delivering or retrying a saved reply. Offline tests
exercise caller behavior; use real SQL/broker tests for persistence evidence.
