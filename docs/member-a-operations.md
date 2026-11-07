# Member A platform operations

The PostgreSQL and RabbitMQ platform is implemented. Telegram admission, command handling, AI execution, and notifier orchestration are Member B's next integration work. The dispatcher publishes references and recovers abandoned leases; it does not call an AI provider or send Telegram messages.

Read [platform interfaces](member-a-platform-contracts.md) before connecting Member B's workflows. All commands below run from the repository root.

## Run on the host

~~~sh
uv sync --locked
docker compose up -d --wait
uv run alembic upgrade head
uv run python -m ai_task_assistant.entrypoints.platform setup-topology --apply-policies
uv run python -m ai_task_assistant.entrypoints.dispatcher --once
uv run python -m ai_task_assistant.entrypoints.platform status
~~~

Run the long-lived dispatcher in its own terminal:

~~~sh
uv run python -m ai_task_assistant.entrypoints.dispatcher
~~~

Ctrl+C requests shutdown. Short SQL transactions finish separately from network publication. A publication interrupted before its outcome is recorded stays recoverable after the outbox lease expires. The next publication uses the same message ID.

Platform commands use PlatformSettings. They do not require an AI key or a Telegram token, and they do not validate the separate AI provider selection. ASSISTANT_AI_PROVIDER is a provider name, currently fake, rather than a credential. Leave real provider implementation and credential mapping to Member B.

The gateway skeleton still returns 503 readiness until Member B connects durable admission and its dependency checks. Platform status is not a declaration that the complete bot is ready.

## Run the dispatcher in Docker

~~~sh
docker compose --profile platform up -d --build --wait dispatcher
docker compose logs --tail 20 dispatcher
docker compose exec dispatcher uv run --no-sync python -m ai_task_assistant.entrypoints.platform status --require-dispatcher
~~~

The platform profile adds a one-shot migration service and a dispatcher. PostgreSQL and RabbitMQ start first; migrations must complete successfully before dispatch starts. The image includes migrations and broker policy files. The original image default remains the HTTP skeleton so Member B can add the gateway separately.

The local Compose profile deliberately uses its own assistant database/broker accounts and container DNS names. Host commands use the URLs in .env. Both modes retain data in the existing named volumes. Runtime secrets are read through env_file; .env is not copied into the image or committed.

Stop only the optional dispatcher when finished:

~~~sh
docker compose --profile platform stop dispatcher
~~~

Do not remove volumes as an ordinary restart or troubleshooting step.

## Configuration

Existing database and broker URLs remain secret settings. Operational defaults below work without editing .env.example or adding credentials.

| Environment variable | Default | Purpose |
|---|---|---|
| ASSISTANT_OUTBOX_LEASE_SECONDS | 30 | Publication claim lifetime |
| ASSISTANT_PUBLISH_TIMEOUT_SECONDS | 5 | Must be shorter than the publication lease |
| ASSISTANT_DISPATCHER_POLL_SECONDS | 1 | Idle cycle interval |
| ASSISTANT_DISPATCHER_BATCH_SIZE | 20 | Maximum publications per cycle; each message is claimed separately |
| ASSISTANT_RECOVERY_BATCH_SIZE | 100 | Expired task/send records reconciled per cycle |
| ASSISTANT_RECOVERY_RETRY_SECONDS | 5 | Delay before an abandoned task or send is retried |
| ASSISTANT_HEARTBEAT_STALE_SECONDS | 120 | Freshness window used by status |
| ASSISTANT_RABBITMQ_MANAGEMENT_URL | http://127.0.0.1:15672 | Management endpoint used only when applying policies |

The first processing/sending claim freezes its attempt budget in storage. Later configuration changes do not expand an already started item's budget. Normal provider retry decisions remain Member B's work; recovery uses the shared domain expiry rules.

## Inspect health and failures

~~~sh
uv run python -m ai_task_assistant.entrypoints.platform status
uv run python -m ai_task_assistant.entrypoints.platform status --require-dispatcher
uv run python -m ai_task_assistant.entrypoints.platform inspect-failed --limit 10
~~~

Status reports task and notification counts by state, pending outbox count, oldest due outbox age, queue depths, and fresh role heartbeats. It reads metadata without consuming messages. --require-dispatcher returns a nonzero status when no dispatcher heartbeat is fresh.

Failed inspection temporarily fetches distinct deliveries, prints envelope references and sizes, and requeues them. It never moves them back to a work queue, purges them, or prints prompt/result bodies. RabbitMQ basic.get is not a read-only peek: ordering and redelivery metadata may change. Ordinary status does not perform this inspection.

The failed exchange receives malformed/rejected transport deliveries and explicit exhausted-task failure envelopes. Task/notification state remains authoritative in PostgreSQL even if diagnostic dead-letter forwarding fails. There is no automatic replay command; agree on a fresh-task replay workflow before introducing one.

Structured runtime logs contain event names, role, error class, and safe counters. They intentionally omit arbitrary exception text, connection strings, tokens, prompts, and results. Diagnose an event using its code path and health counts rather than enabling payload logging.

## Check changes

~~~sh
uv run ruff check .
uv run ruff format --check .
uv run pytest -m "not integration"
uv run pytest tests/integration --run-integration
uv run alembic check
~~~

Offline tests require no services. Live tests run migrations in unique test_platform UUID schemas and create prefixed broker queues/exchanges. They clean up only those test resources. They do not clear application tables or queues. Migration round trips and protocol tests cover SQL persistence rather than relying on the in-memory fake.

Explicit local outage tests are separate:

~~~sh
uv run pytest tests/integration/test_service_outages.py --run-integration --run-fault-injection
~~~

Run them before starting user traffic. They briefly stop this project's local Compose PostgreSQL or RabbitMQ service, verify rollback or recovery, and restart it in a finally block. They require the default loopback ports and do not run in ordinary CI or ordinary integration checks. Avoid running other integration tests concurrently with fault injection.

## What recovery establishes

- An uncommitted admission rolls back if PostgreSQL shuts down.
- A committed outbox record survives broker unavailability and publishes after recovery.
- A started task or notification with an expired lease is recovered using its saved budget.
- Replaced or expired tokens cannot overwrite current work.
- A task remains completed when its notification needs independent recovery.
- A known successful reply chunk is retained across attempts.
- Confirmed-but-unrecorded publication can produce duplicate deliveries with the same message ID.

The platform does not promise exactly-once AI calls or Telegram sends. The production bot workflow and full Telegram-to-result acceptance milestone remain Member B integration tasks.
