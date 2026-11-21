# Local administrator dashboard

The dashboard has two tabs: stored conversations for all users/chats and a live
workflow view. It runs as a separate, read-only process alongside the Telegram bot.
No frontend build step, external CDN, new dependency or database migration is needed.

## Start

Keep the existing `.env`; do not replace it. From the repository root:

```powershell
uv sync --locked
docker compose up -d --wait postgres rabbitmq
uv run alembic upgrade head
uv run python -m ai_task_assistant.entrypoints.dashboard --port 8080
```

Open <http://127.0.0.1:8080>. Start the bot in a separate terminal using
[bot operations](member-b-operations.md) to observe new requests. Closing the
dashboard process does not stop the bot. Use another port if 8080 is occupied;
the command always binds to `127.0.0.1`.

The process reads the existing `ASSISTANT_DATABASE_URL`, `ASSISTANT_RABBITMQ_URL`
and `ASSISTANT_RABBITMQ_MANAGEMENT_URL` settings. Management HTTP authentication
uses the AMQP URL's username/password and virtual host. The default local management
endpoint is `http://localhost:15672`. Credentials remain on the server.

This console gives the local operator access to every stored user's task input and
AI result. Host/client and same-origin checks restrict access to the local machine.
It has no login or remote-access deployment configuration.

## Read the two tabs

**Lịch sử hội thoại** groups tasks by both user ID and chat ID. Search matches
stored input/results and IDs; status and kind filters narrow the matching tasks.
Select a conversation to see its latest 50 tasks in chronological order, then load
older requests. The inspector shows attempts, independent notification delivery,
outbox publication metadata and recorded timeline events.

Only `/ask` and `/summarize` task input/results were persisted. Unsupported commands,
other Telegram messages, user display names and deleted records cannot be
reconstructed. An AI result in history does not establish successful Telegram delivery;
check each notification's status and saved chunk counts.

**Workflow realtime** shows current PostgreSQL counts, process heartbeats, three
application queues, broker rates, recent tasks and recorded events. One shared sampler
reads both sources approximately every two seconds and sends snapshots over SSE.
RabbitMQ Management statistics have their own sampling delay. The graph describes
processing stages; it does not trace each individual broker delivery.

Queue `ready`, `unacked`, `consumers` and rates come from RabbitMQ's HTTP API.
Database status counters describe durable application state and can differ from
queue depth. Heartbeats indicate recently active process instances; they do not prove
task completion. Attempts and publication timestamps come from saved records;
the UI does not invent missing notification delivery timestamps.

Unavailable sources show an alert and unknown values (`—`), independently of the
other source. Missing broker rate fields are unknown rather than assumed zero.
The dashboard never consumes/acknowledges messages, sends Telegram replies, invokes
AI, retries tasks or changes stored records.

## Verify and troubleshoot

```powershell
Invoke-RestMethod http://127.0.0.1:8080/health/live
Invoke-RestMethod http://127.0.0.1:8080/health/ready
uv run ruff check .
uv run ruff format --check .
uv run pytest -m "not integration"
uv run pytest tests/integration/test_dashboard_data.py --run-integration
node --check src/ai_task_assistant/adapters/inbound/dashboard/static/app.js
node --test tests/frontend/test_history.mjs
```

Readiness returns 503 if either source is unavailable. For database alerts,
check PostgreSQL, connection settings and migrations. For broker alerts,
check the Management plugin/HTTP endpoint and the AMQP user's permissions. All three
standard queues must exist; the bot/dispatcher normally declares the topology.
Do not purge queues to repair a dashboard connection error.

If the page appears but both history loading and tab navigation are inactive,
check `/static/app.js` in the browser Network panel. JavaScript modules require a
JavaScript content type. The dashboard explicitly serves `.js`/`.mjs` as
`text/javascript` and `.css` as `text/css`, regardless of Windows registry MIME
associations. Regression tests simulate a host reporting these files as plain text.
After updating/restarting the server, reload the page with Ctrl+F5.

For manual acceptance, open each tab, select a conversation, filter/search, open and
close an inspector, and check the layout at desktop and mobile widths. While the
bot is running, submit `/ask` or `/summarize` in Telegram and observe the saved task,
result and separate notification status update without reloading. Quick tasks may
finish between snapshots; use the recorded timeline for historical evidence.
No paid provider call is required for automated checks.

Automated validation covers API bounds, bigint IDs, query escaping, partial source
failures, SSE serialization and read-only broker requests. SQL integration tests use
isolated migrated schemas. Static assets are included in the wheel. On 21 November
2026 the project owner initially confirmed both tabs, then reported empty history
and inactive navigation. Live HTTP inspection found `app.js` served as `text/plain`;
the explicit MIME mapping above fixes the module-loading cause. API health/history
checks alone had missed this frontend delivery failure.
Automated browser visual checks were unavailable: Computer Use stopped because it
could not determine Chrome's current URL confidently enough to enforce policy.
Responsive rules are implemented; mobile-width visual acceptance is not recorded.
