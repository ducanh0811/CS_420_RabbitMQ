# Self-test guide

For ordinary chat with memory, attached file summaries and five-article BBC news,
follow [the feature examples and limits](conversation-files-news.md). After the
automated checks, test in a private Telegram chat: introduce your name, ask a
follow-up, upload a small TXT/PDF with `/summarize` caption, then `/news technology`.
Check the stored result and separate notification delivery in the dashboard.

This guide checks PostgreSQL storage, RabbitMQ transport, transactional outbox, dispatcher, lease recovery, and connected bot workflow tests. The bot runtime is implemented; see [bot operations](member-b-operations.md) for Telegram startup and commands. Real polling/Gemini `/ask` replies were verified on 21 November 2026 with saved results and delivered chunk IDs.

Run the commands in **PowerShell**, from the project folder. You need Python 3.12, uv, Docker Desktop, and your existing .env file. The platform and fake-provider workflow checks below do not call paid AI or send Telegram messages. Starting the bot runtime in the operations guide does use Telegram.

## 1. Install dependencies and start the platform

~~~powershell
Set-Location D:\CS_420_RabbitMQ
uv sync --locked
docker compose --profile platform up -d --build --wait dispatcher
~~~

Open Docker Desktop first if it is not running. The first build can take several minutes. Compose starts PostgreSQL and RabbitMQ, runs the database migration, and starts the dispatcher.

Keep your existing .env; do not copy .env.example over it. The Docker profile uses the local Compose database and broker accounts automatically. Commands run on the host, including integration tests, use the connection URLs in .env. For this local Compose setup, those URLs are:

~~~dotenv
ASSISTANT_DATABASE_URL=postgresql+asyncpg://assistant:assistant@127.0.0.1:5432/assistant
ASSISTANT_RABBITMQ_URL=amqp://assistant:assistant@127.0.0.1:5672/
~~~

The assistant credentials above are for this local development stack. Leave any separate tokens and keys private.

## 2. Check that all services are healthy

~~~powershell
docker compose ps -a
docker compose exec dispatcher uv run --no-sync python -m ai_task_assistant.entrypoints.platform status --require-dispatcher
~~~

Expected results:

- postgres, rabbitmq, and dispatcher are running and healthy.
- migrate has exited with code 0; it is a one-time migration job.
- The JSON status has healthy: true, postgres: reachable, rabbitmq: reachable, and dispatcher in active_roles.

On a fresh database, tasks and notifications are empty, pending_outbox is 0, and queue depths are 0. **Zero consumers is expected with this platform-only startup**: the dispatcher publishes work. Start the implemented worker and notifier using [bot operations](member-b-operations.md) to consume application work.

To inspect recent dispatcher events:

~~~powershell
docker compose logs --tail 20 dispatcher
~~~

## 3. Run the offline checks

~~~powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest -m "not integration"
~~~

All three commands should exit successfully. The recorded handoff result is
**246 offline tests passed**, including seven bot workflow cases. These cover domain
rules, validation, configuration, commands, ownership, duplicates, retries,
partial delivery, readiness, and module boundaries. They work without Docker.
Serial caller fakes do not establish SQL isolation, crash recovery, or real
external API behavior.

## 4. Run the real database and RabbitMQ tests

With the Docker services still running:

~~~powershell
uv run pytest tests/integration --run-integration -v
~~~

The last verified baseline was **22 passed, 2 skipped**. The two skipped tests deliberately require the additional outage flag in step 6. Counts may increase as the project grows; the important result is no failures or errors.

These tests create unique PostgreSQL test schemas and prefixed RabbitMQ queues/exchanges, then clean them up. They do not clear the application's tables or queues. Tests publish and consume synthetic reference messages, so the normal application queues can remain empty afterward.

To investigate a specific area, run its test file:

| Area | Command after uv run pytest | What it checks |
|---|---|---|
| PostgreSQL | tests/integration/test_postgres_storage.py --run-integration -v | Rollback, duplicate admission, concurrent claims, stale tokens, and saved reply chunks |
| RabbitMQ | tests/integration/test_broker_transport.py --run-integration -v | Routing, publisher confirms, malformed messages, and redelivery |
| Dispatch and recovery | tests/integration/test_dispatch_recovery.py --run-integration -v | Database-to-queue publication, expired claims, duplicate publication identity, and independent notification recovery |
| Migrations | tests/integration/test_migrations.py --run-integration -v | Upgrade/downgrade/re-upgrade and schema consistency in an isolated schema |

For example:

~~~powershell
uv run pytest tests/integration/test_dispatch_recovery.py --run-integration -v
~~~

Also run the production gateway, worker, notifier, dispatcher, and consumer path
with real PostgreSQL/RabbitMQ and deterministic AI/Telegram providers:

~~~powershell
uv run pytest tests/e2e/test_durable_bot_workflow.py --run-integration -v
~~~

The recorded result is **2 passed**, one `/ask` and one `/summarize` case. These
verify saved results and successful chunk IDs before acknowledgement, duplicate
update/task delivery, and accepted/final ordering. They do not contact Telegram or
a real AI provider. Follow bot operations for that separate manual smoke test.

## 5. Inspect the database and queues yourself

Check the migration and model consistency:

~~~powershell
uv run alembic current
uv run alembic check
docker compose exec -T postgres psql -U assistant -d assistant -c "\dt"
~~~

Expected migration revision: 313615b784fa (head). The model check should report no new upgrade operations. The database has these eight application tables, plus alembic_version:

- tasks and processed_updates
- task_attempts
- notifications and notification_chunks
- outbox
- role_heartbeats and rate_gates

Open [RabbitMQ Management](http://localhost:15672) and sign in with username assistant and password assistant. Under **Queues and Streams**, look for:

| Queue | Purpose |
|---|---|
| ai.text.q | AI task execution references |
| telegram.send.q | Notification delivery references |
| assistant.failed.q | Failed or rejected messages |

View queue depths and connections. A queue staying empty after the tests is normal because tests use separate temporary resources. The dispatcher heartbeat and health result are better indicators than expecting a permanent test message in an application queue.

## 6. Optional: test actual service outages

Run this separately, while nobody is using the local stack and no other integration tests are running. It briefly stops and restarts this project's PostgreSQL and RabbitMQ containers.

~~~powershell
uv run pytest tests/integration/test_service_outages.py --run-integration --run-fault-injection -v
~~~

Expected result: **2 passed**. The scenarios verify that an admission interrupted before commit rolls back, and a committed outbox item publishes after RabbitMQ returns. The tests attempt to restart services in their cleanup blocks.

Afterward, check health again:

~~~powershell
docker compose exec dispatcher uv run --no-sync python -m ai_task_assistant.entrypoints.platform status --require-dispatcher
~~~

If you manually interrupt the outage tests, restore the stack using the startup command from step 1, then check health. Recovery can take a short time while connections reconnect.

## 7. Finish your session

~~~powershell
docker compose --profile platform stop
~~~

This stops the services and retains database and broker data. Start them again with the command in step 1. Do not remove volumes as a routine restart step.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Docker cannot connect to the engine | Open Docker Desktop, wait until its engine is running, then retry startup. |
| A host command cannot connect, but container status works | Check the .env URLs: host commands use 127.0.0.1 and the published ports; containers use postgres and rabbitmq as hostnames. |
| Port 5432, 5672, or 15672 is already in use | Check whether another local database or broker is using that port before starting this stack. |
| Missing tables or a migration error | Inspect docker compose logs migrate; rerun the step 1 startup command after resolving the error. |
| Dispatcher heartbeat is missing | Check docker compose ps and docker compose logs --tail 20 dispatcher; start the platform profile and allow a cycle to register its heartbeat. |
| Two integration tests are skipped | Expected without --run-fault-injection. |
| HTTP returns 503 from /health/ready | Default create_app has no live dependencies. Use create_live_app in webhook mode; check database/broker access and dispatcher, worker, and notifier heartbeats. |
| Sending /ask in Telegram gets no reply | Platform-only startup does not start intake, worker, or notifier. Follow bot operations, confirm token identity, all four roles, provider settings, and /status delivery state. |
| Configuration rejects AI_PROVIDER | ASSISTANT_AI_PROVIDER is the name fake, gemini, or openai. Store the key separately in ASSISTANT_AI_API_KEY; a real provider also needs ASSISTANT_AI_MODEL. |

When reporting a failure, share the command, failing test name, and sanitized error output. Keep .env, tokens, connection credentials, and private message content out of screenshots and commits.

For operational details and recovery limits, see [Member A operations](member-a-operations.md). For bot startup and feature extension, see [Member B operations](member-b-operations.md). For implementation and review status, see [the task distribution](team-task-distribution.md).
