# Proposed module tree

Status: base scaffold implemented; full application modules remain planned. Updated 7 November 2026.

The user authorized the shared base. The tree below remains the target structure;
see [README.md](../README.md) and [development-contracts.md](development-contracts.md)
for implemented interfaces, tests, and remaining work. The scaffold includes only
working foundation code and explicit ownership notes for unfinished areas.

## Recommended foundation

Use one Python package, one dependency lock, and four runtime roles: gateway, dispatcher, worker, and notifier. The gateway supports either local long polling or an HTTPS webhook, never both for the same bot. PostgreSQL owns task state. RabbitMQ transports jobs and notifications. An AI provider is selected through an adapter; credentials and a provider choice are not needed to approve this structure.

Proposed libraries: FastAPI for the webhook and health routes, aio-pika for explicit RabbitMQ interactions, SQLAlchemy and Alembic for PostgreSQL, Pydantic for boundary contracts, and pytest for validation. Exact compatible versions will be pinned during implementation. Start with an HTTP Telegram adapter so a bot framework does not dictate application structure.

## Planned tree

```text
CS_420_RabbitMQ/
|-- README.md
|-- pyproject.toml
|-- uv.lock
|-- .env.example
|-- .gitignore
|-- compose.yaml
|-- Dockerfile
|-- src/ai_task_assistant/
|   |-- __init__.py
|   |-- bootstrap/                 # Settings, logging, dependency wiring
|   |-- entrypoints/               # Thin executable process entry points
|   |   |-- web.py                 # Gateway with HTTPS webhook routes
|   |   |-- polling.py             # Alternative gateway for local development
|   |   |-- dispatcher.py          # Publishes committed outbox records
|   |   |-- worker.py              # Consumes and executes AI jobs
|   |   |-- notifier.py            # Consumes and delivers Telegram replies
|   |-- domain/                    # Framework-free entities and state rules
|   |   |-- tasks.py
|   |   |-- notifications.py
|   |   |-- errors.py
|   |-- application/               # Use cases and dependency interfaces
|   |   |-- tasks/                 # Submit, execute, status, history
|   |   |-- notifications/         # Deliver replies and record outcomes
|   |   |-- outbox/                # Dispatch and recover scheduled work
|   |   |-- ports/                 # Repository, AI, broker, sender interfaces
|   |   |-- policies/              # Retry budgets, timeouts, input limits
|   |-- features/                  # Extensible task implementations
|   |   |-- registry.py
|   |   |-- ask/                   # Handler and versioned prompts
|   |   |-- summarize/             # Handler and versioned prompts
|   |-- contracts/                 # Versioned broker and transport schemas
|   |   |-- messages.py
|   |-- adapters/
|       |-- inbound/telegram/      # Commands, webhook, polling, normalization
|       |-- outbound/
|           |-- postgres/          # Models, repositories, transactions
|           |-- rabbitmq/          # Topology, publish confirms, consumers
|           |-- llm/               # Selected provider and deterministic fake
|           |-- telegram/          # HTTP client, chunking, formatting
|-- migrations/                    # Alembic schema history
|-- infra/rabbitmq/                # Definitions and environment policies
|-- scripts/                       # Explicit developer and recovery tools
|-- tests/
|   |-- unit/                      # State rules, handlers, retry decisions
|   |-- integration/               # Real PostgreSQL and RabbitMQ behavior
|   |-- e2e/                       # Commands through jobs to fake Telegram
|   |-- fakes/                     # Deterministic AI and Telegram substitutes
|-- docs/
    |-- module-tree.md
    |-- system-design.md
    |-- decisions/                 # Architecture decisions added when accepted
    |-- diagrams/                  # Editable Mermaid diagram sources
```

Each package will contain the necessary __init__.py files; they are omitted above for readability. Empty future feature folders will not be generated.

## Rules that preserve these boundaries

1. Domain code imports only the standard library. It has no RabbitMQ, SQLAlchemy, FastAPI, or AI SDK dependency.
2. Application code owns use cases and ports. Features implement a handler interface owned by application/ports; execute receives a handler registry through dependency injection.
3. Feature handlers depend on the AI port, not a provider SDK. A new task type supplies a handler and prompts, registers at bootstrap, and adds its contract and tests.
4. Adapters implement ports. Telegram commands translate user input into use-case calls. They never invoke an AI model directly.
5. Bootstrap is the composition root. It may import all layers to wire them together. Entrypoints contain no business rules.
6. Workers own task execution; the notifier owns Telegram delivery. A failed send does not trigger another AI request.
7. All database writes go through repositories and a unit of work. Queue schemas and database models are different representations.
8. Task status and history are database reads scoped to the Telegram user and chat. They do not wait for an AI worker.

## Extension examples

| Future feature | Principal changes | Additional infrastructure only when needed |
|---|---|---|
| Translate text | Add features/translate, register handler and task kind | Reuse text queue initially |
| Summarize PDFs | Add document ingestion and a document task handler | File storage and dedicated document queue |
| Transcribe voice | Add audio input adapter and transcription handler | Media storage and dedicated audio workers |
| Add a web frontend | Add an HTTP input adapter using existing use cases | Frontend and an appropriate user authentication mechanism |
| Change AI provider | Implement another outbound/llm adapter | Provider credentials and limits |
| Track usage | Persist token usage returned through the AI port | Aggregation later if justified |

## Implementation status

The Python foundation, dependency lock, pytest setup, shared domain/ports/contracts,
fake features, topology declarations, health skeleton, Docker services, and CI have
been created. Durable repositories and migrations, runtime processing roles, and
real Telegram/AI adapters remain implementation tasks. The AI provider and hosting
destination remain open decisions. See [CONTRIBUTING.md](../CONTRIBUTING.md) for ownership.
