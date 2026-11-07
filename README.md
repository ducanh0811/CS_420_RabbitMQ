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

- Framework-free task transitions, ownership checks, processing tokens, and retry budgets.
- Validated v1 broker envelopes for tasks, notifications, and failure events.
- Async storage, AI, publisher, and Telegram interfaces for parallel development.
- Ask/summarize feature handlers with an inspectable fake AI provider.
- Deterministic Telegram text chunking and in-memory test doubles.
- Pytest unit tests, import-boundary tests, an in-process fake feature demonstration,
  and opt-in real PostgreSQL/RabbitMQ smoke checks.
- A health-only HTTP skeleton, local infrastructure, and GitHub Actions CI.

This is the shared base, not the completed bot. PostgreSQL models/migrations,
transactional outbox workflows, broker publisher/consumer adapters, real Telegram
intake/sending, worker/notifier/dispatcher processes, and a real AI provider remain
implementation tasks. The fake demonstration does not prove durable recovery or
the M1 acceptance milestone in the design.

## Source navigation

Paths below are relative to `src/ai_task_assistant/`, except the test paths.

| Path | Current contents and editing boundary |
|---|---|
| `domain/` | Immutable task snapshots, states, ownership, leases, and notification types; standard library only |
| `contracts/messages.py` | Pydantic v1 broker envelopes, routing keys, and message parser; shared review |
| `application/ports/` | Async storage/UoW, AI, publisher, and sender interfaces; shared review |
| `application/policies/` | Pure retry decisions; durable scheduling remains to be implemented |
| `application/tasks/`, `application/notifications/`, `application/outbox/` | Ownership notes for future use cases; see the task plan |
| `features/` | Ask/summarize handlers and registry; handlers receive the AI port |
| `adapters/` | Fake AI, text chunking, and broker topology; PostgreSQL/Telegram packages await implementation |
| `bootstrap/` | Settings validation and fake-demo composition; production wiring remains open |
| `entrypoints/` | Fake CLI demo and health-only HTTP app; other process roles remain open |
| `tests/unit/`, `tests/fakes/` | Behavior/import checks and single-process storage/Telegram doubles |
| `tests/integration/`, `tests/e2e/` | Live service smoke checks and an explicitly fake in-process feature slice |

Start Member A's database work from `application/ports/storage.py`,
`domain/tasks.py`, and `tests/unit/test_storage_contract.py`. Start Member B's use
cases against those interfaces with `tests/fakes/storage.py`. The in-memory fake
demonstrates the interface; SQL isolation and concurrent claims need real database
tests. Extend unfinished storage operations jointly as described in the shared contracts.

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

For real dependency smoke tests:

```sh
docker compose up -d --wait
uv run pytest tests/integration --run-integration
uv run python -m ai_task_assistant.adapters.outbound.rabbitmq.topology
docker compose stop
```

PostgreSQL listens on localhost:5432, RabbitMQ on localhost:5672, and the RabbitMQ
management UI at <http://localhost:15672> (local username/password: `assistant`).
The service tests verify a database connection, broker topology, and confirmed
message round trip using an isolated temporary queue. They do not test unfinished
application persistence or recovery. Named volumes retain data across restarts.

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
| A: `MEMBER_A` | PostgreSQL, RabbitMQ, outbox, migrations, infrastructure, dependencies | A2: initial SQLAlchemy models/migration against shared storage interfaces |
| B: `MEMBER_B` | Task use cases, Telegram, AI features, worker/notifier orchestration | B2: admission/status/history using the in-memory unit of work |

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
