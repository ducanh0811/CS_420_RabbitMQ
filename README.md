# CS_420_RabbitMQ

Python foundation for a two-member Telegram AI task assistant using PostgreSQL and
RabbitMQ. Python 3.12 and the committed `uv.lock` give both developers the same
dependencies on Windows and Linux.

The intended bot accepts `/ask` and `/summarize`, reports task and delivery status
with `/status`, and lists recent tasks with `/history`. `/start` and `/help` explain
usage. These Telegram commands are planned; the current runnable demo uses fake AI
in one process.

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

## Intended processing flow

```text
Telegram -> gateway -> PostgreSQL task + outbox in one transaction
outbox -> dispatcher -> RabbitMQ -> worker -> saved result + notification intent
notification outbox -> dispatcher -> RabbitMQ -> notifier -> Telegram
```

This is the target flow. PostgreSQL will own durable state; RabbitMQ will transport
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

The shared fake features and health-only HTTP skeleton remain available. Member B's
admission and owned status/history application use cases now call the existing
platform interfaces and have offline caller tests. Execution and independent
notification orchestration now include bounded retries, saved budgets, fencing,
and persisted chunk progress; HTTP adapters support Gemini, OpenAI-compatible AI,
and Telegram. Runtime intake/wiring and full user-facing acceptance are the next
integration steps. A fake feature demonstration is not the production bot.

Follow the [step-by-step self-test guide](docs/self-test-guide.md) to start the platform and verify it yourself.

Start with [Member A operations](docs/member-a-operations.md) and the [additive platform interfaces](docs/member-a-platform-contracts.md). The integration tests exercise real SQL and broker behavior; the fake demo does not establish those guarantees.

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
| bootstrap/ | Shared settings, fake-demo composition, platform wiring and safe logging |
| entrypoints/ | Dispatcher and platform CLI, fake demo, and health-only HTTP app |
| tests/integration/ | Real platform behavior plus explicitly gated local outage checks |

Member B should implement callers against application/ports/platform.py and the original storage interfaces. Read [platform contracts](docs/member-a-platform-contracts.md) before writing the admission, execution, and delivery workflows. The in-memory fake remains a single-process demonstration and does not implement the complete durable platform interface.

## Local setup

Install [Python 3.12](https://www.python.org/downloads/),
[uv](https://docs.astral.sh/uv/getting-started/installation/), and Docker with Compose
if you need integration tests.

```sh
git clone https://github.com/ducanh0811/CS_420_RabbitMQ.git
cd CS_420_RabbitMQ
uv sync --locked
```

Copy `.env.example` to `.env` (`Copy-Item .env.example .env` in PowerShell,
`cp .env.example .env` in Bash). The checked-in credentials are for local development.
Do not commit tokens or real connection strings.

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

Run the HTTP skeleton:

```sh
uv run uvicorn ai_task_assistant.entrypoints.web:create_app --factory --reload
```

`GET /health/live` returns 200. `GET /health/ready` deliberately returns 503 until
the real gateway and its dependency readiness checks are implemented. No Telegram
webhook is active yet. `docker build -t cs420-assistant .` builds this same skeleton;
`docker run --rm -p 127.0.0.1:8000:8000 cs420-assistant` runs it.

## Two-member workflow

| Member | Main editing area | First independent task |
|---|---|---|
| A: `MEMBER_A` | PostgreSQL, RabbitMQ, outbox, migrations, infrastructure, dependencies | Maintain the implemented platform and review Member B integration |
| B: `MEMBER_B` | Task use cases, Telegram, AI features, worker/notifier orchestration | B2 execution/B4: connect handlers and commit results before acknowledgement |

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
