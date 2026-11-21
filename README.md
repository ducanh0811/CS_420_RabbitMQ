# CS_420_RabbitMQ

Python foundation for a two-member Telegram AI task assistant using PostgreSQL and
RabbitMQ. Python 3.12 and the committed `uv.lock` give both developers the same
dependencies on Windows and Linux.

The bot accepts ordinary chat with persisted conversation memory, attached
TXT/MD/PDF summaries through `/summarize`, and five sourced BBC article summaries
through `/news <topic>`. `/ask` remains compatible. It reports task and delivery status
with `/status`, and lists recent tasks with `/history`. `/start` and `/help` explain
usage. Telegram intake, AI execution, and independent reply delivery run locally
as one process or separate roles. The original in-process fake demo remains available.

See [chat, files and BBC news](docs/conversation-files-news.md) for examples,
memory/document limits and the migration/restart sequence.

## Agent starting point

Use this root README as the project entry point. Repository instructions live in
[AGENTS.md](AGENTS.md); read it before editing code.

1. Read [CONTRIBUTING.md](CONTRIBUTING.md) for file ownership and the branch/review
   workflow, then [the shared contracts](docs/development-contracts.md) for interface
   behavior and implementation limits.
2. Run `git status --short --branch` and inspect the relevant source and tests.
   Preserve existing work and distinguish implemented behavior from the target design.
3. Select a task from [the two-person plan](docs/team-task-distribution.md). Use its
   task ID in the branch and PR. Agree on shared port/schema changes before changing
   either member's implementation.
4. Follow [Local setup](#local-setup) and [Checks](#checks). Finish with a summary of
   changed behavior, checks actually run, and remaining work. Keep the design and
   implementation-status documentation consistent with the change.

Read additional context when the task needs it:

| Task | Reference |
|---|---|
| Understand the complete request lifecycle, transactions, retries, and recovery | [System design](docs/system-design.md) |
| Locate planned modules and check dependency direction | [Module tree](docs/module-tree.md) |
| Change broker setup or queue arguments | [RabbitMQ guide](infra/rabbitmq/README.md) |
| Add database models or schema revisions | [Migration guide](migrations/README.md) |

## Processing flow

```text
Telegram -> gateway -> PostgreSQL task + outbox in one transaction
outbox -> dispatcher -> RabbitMQ -> worker -> saved result + notification intent
notification outbox -> dispatcher -> RabbitMQ -> notifier -> Telegram
```

This flow is implemented. PostgreSQL owns durable state; RabbitMQ transports
references to work. Computation and reply delivery have separate outcomes and retry
budgets. A completed AI task can still have a pending or failed Telegram reply.
The shared contracts document defines commit, acknowledgement, and lease rules.

## What works now

Member A's platform now includes:

- PostgreSQL models, Alembic migrations, explicit unit-of-work transactions, update deduplication, atomic claims, attempt history, and fenced outcome writes.
- Durable notification intents, ordered claims, saved delivery chunks, shared rate gates, and process heartbeats.
- Persistent, mandatory, confirmed RabbitMQ publication and validated consumption with explicit durable acknowledgement decisions.
- Transactional outbox dispatch and independent task/notification lease recovery.
- Dispatcher process, payload-free health/status and failed-message inspection, and an optional Docker Compose platform profile.
- Offline checks plus real PostgreSQL/RabbitMQ persistence, concurrency, and failure tests.

Member B now includes private-chat commands, polling and secret-checked webhook
intake, task execution, independent notification delivery with saved chunks,
Gemini/OpenAI-compatible AI adapters, and local role composition. Real SQL/RabbitMQ
end-to-end tests exercise `/ask` and `/summarize` using fake AI and Telegram
providers. Offline scenarios cover commands, ownership, duplicate updates, retries,
and partial delivery. On 21 November 2026, real `/ask` requests through
`@hpt420Bot` and Gemini `gemini-3.5-flash-lite` saved completed results and delivered
both accepted/final replies; the user confirmed receiving the result. Human peer
review remains pending.

Start with [bot operations](docs/member-b-operations.md) to configure and run the
bot, or the [step-by-step self-test guide](docs/self-test-guide.md) to check the
platform. [Member A operations](docs/member-a-operations.md) and the
[platform interfaces](docs/member-a-platform-contracts.md) describe persistence,
transport, and recovery guarantees. Serial memory fakes do not establish SQL
concurrency or crash recovery.

## Source navigation

Paths below are relative to `src/ai_task_assistant/`, except the test paths.

| Path | Current contents and editing boundary |
|---|---|
| `domain/` | Immutable task snapshots, states, ownership, leases, and notification types; standard library only |
| `contracts/messages.py` | Pydantic v1 broker envelopes, routing keys, and message parser; shared review |
| `application/ports/` | Async storage/UoW, AI, publisher, and sender interfaces; shared review |
| application/policies/ | Pure provider retry decisions; Member B owns normal provider retry orchestration |
| application/tasks/ and application/notifications/ | Atomic admission, owned queries, fenced execution and independent chunked delivery |
| application/outbox/ | Dispatcher and expired task/send recovery |
| features/ | Existing ask/summarize handlers receive the AI port |
| adapters/outbound/postgres/ | Models, repositories, unit of work, operational controls |
| adapters/outbound/rabbitmq/ | Topology, connections, confirmed publisher, validated consumer |
| bootstrap/ | Shared settings, bot/provider composition, platform wiring and safe logging |
| entrypoints/ | Bot/polling/worker/notifier roles, dispatcher, platform CLI, fake demo, and live webhook app |
| tests/integration/ | Real platform behavior plus explicitly gated local outage checks |

Bot workflows call application/ports/platform.py and the original storage interfaces. Read [platform contracts](docs/member-a-platform-contracts.md) before extending them. The in-memory workflow fake supports serial caller tests; real SQL/broker tests establish persistence and transport behavior.

## Local setup

Install [Python 3.12](https://www.python.org/downloads/),
[uv](https://docs.astral.sh/uv/getting-started/installation/), and Docker with Compose
if you need integration tests.

```sh
git clone https://github.com/ducanh0811/CS_420_RabbitMQ.git
cd CS_420_RabbitMQ
uv sync --locked
```

Keep an existing `.env`. Only on a new checkout without one, copy `.env.example`
to `.env` and fill in private settings. The checked-in service credentials are for
local development. Do not commit tokens or real connection strings.

```sh
uv run assistant-check
uv run assistant-demo ask "What does RabbitMQ do?"
uv run assistant-demo summarize "A long piece of text goes here."
```

The demo runs in one process using fake output, without Telegram, Docker, or an AI key.

## Checks

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest -m "not integration"
uv run pytest -m "not integration" --cov --cov-report=term-missing
```

Unit tests need no external services. `uv run pytest` also collects integration
tests but skips them unless explicitly enabled. Markers are validated strictly.

For real dependency and platform tests:

```sh
docker compose up -d --wait
uv run alembic upgrade head
uv run pytest tests/integration --run-integration
uv run python -m ai_task_assistant.adapters.outbound.rabbitmq.topology
docker compose stop
```

PostgreSQL listens on localhost:5432, RabbitMQ on localhost:5672, and the RabbitMQ
management UI at <http://localhost:15672> (local username/password: `assistant`).
The service tests apply real migrations in isolated schemas and verify transaction,
concurrency, publication, acknowledgement, and recovery behavior. Explicit service
shutdown tests require an additional --run-fault-injection flag and are documented
in [operations](docs/member-a-operations.md). Named volumes retain application data.

Run the Telegram bot from PowerShell after configuring the existing `.env`:

```powershell
docker compose up -d --wait postgres rabbitmq
uv run alembic upgrade head
uv run python -m ai_task_assistant.entrypoints.bot
```

This starts polling, dispatcher/recovery, worker, and notifier locally. Set
`ASSISTANT_TELEGRAM_BOT_TOKEN`, `ASSISTANT_AI_PROVIDER` (`gemini`, `openai`, or
`fake`), and, for a real provider, `ASSISTANT_AI_API_KEY` and `ASSISTANT_AI_MODEL`.
The provider name and API key are separate settings. See
[bot operations](docs/member-b-operations.md) for separate processes, webhook
setup, all command examples, bounds, and restart behavior.

The live webhook factory is `ai_task_assistant.entrypoints.web:create_live_app`;
it requires webhook mode, a secret, and separate dispatcher/worker/notifier roles.
Never run polling concurrently with webhook intake. The injectable `create_app`
factory reports readiness 503 without live dependencies. The existing Docker image
still starts that default factory; use the host bot commands above for the full
local flow.

## Local admin frontend

Run the read-only dashboard alongside the bot:

```powershell
uv run python -m ai_task_assistant.entrypoints.dashboard --port 8080
```

Open <http://127.0.0.1:8080>. **History** lists all users/chats with search,
filters and task details. **Workflow realtime** combines stored task/attempt/outbox
events, process heartbeats and RabbitMQ queue metrics, streamed over SSE.
It reads existing `.env` platform settings and needs migrated PostgreSQL plus the
RabbitMQ Management API. It runs independently from bot polling and does not consume
queue messages. See [dashboard operations](docs/dashboard-operations.md) for setup,
data limits and verification.

## Two-member workflow

| Member | Main editing area | First independent task |
|---|---|---|
| A: `MEMBER_A` | PostgreSQL, RabbitMQ, outbox, migrations, infrastructure, dependencies | Maintain the implemented platform and review Member B integration |
| B: `MEMBER_B` | Task use cases, Telegram, AI features, worker/notifier orchestration | B1-B8 implemented; real polling/Gemini smoke verified; human peer review pending |

Use one branch per task (`feat/a2-postgres`, `feat/b2-submit-task`), one editor per
shared file per PR, and peer review before merging. Update from `main` before
opening a PR. CI runs lint/format/unit checks and real service smoke tests.
No workflow can guarantee zero merge conflicts; these boundaries reduce overlap.

The GitHub usernames in `.github/CODEOWNERS` are commented placeholders, so
automatic review requests are not active yet. Replace them and enable the patterns
when the member names are known. Recommended GitHub branch-protection settings
are documented in [CONTRIBUTING.md](CONTRIBUTING.md); they are not enabled merely
by committing these files.

Dependency changes go through Member A: `uv add <package>` or `uv add --dev <package>`
and commit `pyproject.toml` plus `uv.lock` together. Do not hand-merge lockfiles;
resolve the dependency list first, then run `uv lock` and the checks.
