# CS_420_RabbitMQ

Python foundation for a two-member Telegram AI task assistant using PostgreSQL and
RabbitMQ. Python 3.12 and the committed `uv.lock` give both developers the same
dependencies on Windows and Linux.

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

- [Collaboration and review rules](CONTRIBUTING.md)
- [Shared interface contract and implementation limits](docs/development-contracts.md)
- [Full task split and milestones](docs/team-task-distribution.md)
- [System design](docs/system-design.md)
- [Module tree](docs/module-tree.md)

Dependency changes go through Member A: `uv add <package>` or `uv add --dev <package>`
and commit `pyproject.toml` plus `uv.lock` together. Do not hand-merge lockfiles;
resolve the dependency list first, then run `uv lock` and the checks.
