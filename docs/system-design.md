# Telegram AI Task Assistant System Design

Status: shared base authorized and scaffolded; full runtime design remains a target. Updated 7 November 2026, Asia/Saigon.

This design describes the first end-to-end version and the boundaries needed to add future AI features. The recommended decision is one modular Python codebase with separate gateway, dispatcher, worker, and notifier processes. The target source tree is in [module-tree.md](module-tree.md). Shared foundation code and tests now exist; the complete bot and durable runtime have not been implemented or deployed. See [development-contracts.md](development-contracts.md) for the implemented scope.

The content follows the twelve-section outline of the selected System Design reference. This Markdown file is a reviewable engineering companion; it is not a rendered Word artifact from that reference. Project ownership, hosting, AI provider, performance targets, and retention periods are not yet confirmed.

## 1 Abstract

Users submit standalone questions and text summarization jobs through Telegram. The gateway validates each update and commits a task with an outbox record. A dispatcher publishes that committed intent to RabbitMQ. Workers call an AI provider, save the result, and schedule a separate notification. A notifier sends the saved result through Telegram.

PostgreSQL is authoritative for task state and saved results. RabbitMQ transports work between processes and buffers pending deliveries. An outbox is a database table of messages to publish: writing it in the same transaction as the task avoids the gap where a saved task has no queued work after a crash. The dispatcher may publish duplicates after an uncertain outcome, so consumers must recognize existing work.

The initial deployment runs on one machine using Docker Compose. This is a teaching and development deployment, with no high-availability claim. Requests are independent tasks; multi-turn conversation memory, media ingestion, autonomous actions, and group monitoring are later extensions.

## 2 Goals and Non Goals

The first release must support the following user flows.

| Command or event | Behavior | Completion condition |
|---|---|---|
| /start and /help | Explain supported commands and task processing | Help reply delivered |
| /ask followed by text | Generate an answer to one standalone question | Result saved and delivery attempted |
| /summarize followed by text | Generate a summary of pasted text | Result saved and delivery attempted |
| /status followed by task ID | Return computation status and reply delivery status | Query restricted to the owning user and chat |
| /history | Return the latest ten tasks for the caller | Show ID, type, status, and creation time |
| Temporary dependency failure | Retry within a finite budget | Success or a recorded terminal outcome |
| Invalid or exhausted job | Preserve diagnostics and emit a failure record | Visible in the database and failed-message workflow |

Proposed acceptance criteria are functional rather than unmeasured scale promises: a duplicate Telegram update creates one task; restarting a worker recovers unfinished work; a failed Telegram send does not rerun a completed AI task; and adding a text feature does not require rewriting the gateway or execution engine.

Deferred scope includes PDF and audio processing, retrieval over documents, group-wide summaries, streaming tokens, multi-turn chat memory, billing, cancellation, a web dashboard, and production clustering. The architecture does not promise exactly-once external AI calls or Telegram sends.

## 3 Background and Problem Statement

AI requests can be slow and can fail independently of Telegram delivery. Handling all work inside the update handler couples intake, inference, and outbound delivery. The project needs a clear place to buffer work, limit how many model calls run concurrently, and recover after interrupted processing.

The system boundary begins at a Telegram update received by our bot backend and ends at a saved task outcome plus an independently tracked delivery outcome. Telegram, the AI provider, PostgreSQL, and RabbitMQ are separate dependencies. A message receipt, a completed model request, and a delivered Telegram reply are different events.

The design invariant is that a task or notification is acknowledged only after its durable next state has committed. AI output is persisted before notification is scheduled. A stable task ID connects user-visible status, attempts, broker deliveries, and logs.

## 4 Proposed Architecture

### Runtime roles

| Component | Responsibility | Persistent state | Failure behavior |
|---|---|---|---|
| Gateway | Authenticate incoming transport, normalize commands, authorize reads, admit jobs | Processed updates, tasks, notifications, outbox | A failed admission transaction does not acknowledge the update |
| Dispatcher | Claim due outbox records and publish with confirms; recover expired leases | Outbox and task or notification leases | Release or expire claim; retry publication after a bounded delay |
| Worker | Claim a task, invoke a registered feature, persist result or retry decision | Tasks and task attempts | Unacknowledged delivery can return; expired work is recovered using a new generation |
| Notifier | Deliver saved replies and record each successful chunk | Notifications and chunks | Retry delivery independently from AI computation |
| PostgreSQL | Own state transitions and atomic writes | All application state | Stop affected work rather than claim unsaved success |
| RabbitMQ | Route jobs and notifications and expose backlog | Persistent broker messages | Dispatcher resumes after reconnect; committed outbox intents remain recoverable |

### End to end architecture

```mermaid
flowchart TB
    U["Telegram user"] <-->|Commands and replies| T["Telegram Bot API"]
    subgraph APP["One Python codebase with four runtime roles"]
        G["Gateway role<br/>Webhook OR long polling<br/>Normalize and authorize commands"]
        A["Application use cases<br/>Submit task or read status and history"]
        D["Dispatcher role<br/>Publish due outbox records<br/>Recover expired processing leases"]
        W["Worker role<br/>Claim task and select feature handler"]
        F["Feature registry<br/>Ask and summarize"]
        N["Notifier role<br/>Claim reply and send chunks"]
    end
    subgraph DB["PostgreSQL persistent state"]
        I[("Processed Telegram updates")]
        J[("Tasks and attempts")]
        O[("Transactional outbox<br/>available_at controls retry delay")]
        R[("Notifications and delivery chunks")]
    end
    subgraph MQ["RabbitMQ"]
        X["assistant.tasks<br/>topic exchange"]
        Q[["ai.text.q<br/>ask.v1 and summarize.v1"]]
        E["assistant.notifications<br/>direct exchange"]
        EQ[["telegram.send.q"]]
        FX["assistant.failed<br/>topic exchange"]
        FQ[["assistant.failed.q<br/>manual inspection"]]
    end
    L["AI provider adapter<br/>Model API or deterministic fake"]
    T -->|Incoming update| G
    G --> A
    A -->|One transaction| I
    A -->|Task state| J
    A -->|Job and reply intents| O
    A -->|Reply records| R
    O -->|Due records| D
    D -->|Persistent publish and confirm| X
    X --> Q
    Q -->|Manual acknowledgement| W
    W --> F --> L
    W -->|Result or retry transaction| J
    W -->|Notification or retry intent| O
    W -->|Result reply record| R
    D --> E --> EQ --> N
    N -->|Read and update delivery state| R
    N -->|Send or retry Telegram request| T
    N -->|Scheduled delivery retry| O
    D -->|Exhausted task failure event| FX
    Q -.->|Reject malformed delivery through DLX| FX
    EQ -.->|Reject malformed delivery through DLX| FX
    FX --> FQ
    D -.->|Recover expired task and send leases| J
    D -.-> R
```

The initial Compose stack contains gateway, dispatcher, worker, notifier, PostgreSQL, and RabbitMQ with its management UI. Only the webhook ingress is public when webhooks are enabled. Management access and database ports remain local or private. Long polling is the default local transport to avoid requiring a public HTTPS endpoint during the first milestone.

Proposed implementation tools are Python, FastAPI, aio-pika, SQLAlchemy, Alembic, and pytest. These are design choices rather than existing project dependencies. Versions will be pinned and exercised together during implementation. FastAPI supplies the HTTP boundary; aio-pika supplies explicit asynchronous RabbitMQ primitives. [FastAPI documentation](https://fastapi.tiangolo.com/), [aio-pika documentation](https://docs.aio-pika.com/)

### Code dependencies

```mermaid
flowchart LR
    EP["entrypoints"] --> B["bootstrap<br/>composition root"]
    B --> AP["application<br/>use cases and ports"]
    B --> FT["features<br/>handlers and registry"]
    B --> AD["adapters<br/>Telegram, RabbitMQ, DB, AI"]
    EP --> AP
    EP --> AD
    AD --> AP
    AD --> CT["contracts<br/>validated boundary schemas"]
    AP --> DM["domain<br/>entities and state transitions"]
    FT --> AP
    FT --> DM
    CT --> DM
    Note["Arrows mean source imports target<br/>Domain has no infrastructure imports"]
```

Application owns the handler interface and receives a registry through dependency injection. Bootstrap registers ask and summarize handlers. The execution use case does not import concrete feature packages. Framework configuration stays in adapters and bootstrap. This gives future features a clear insertion point without introducing a separate service for every command.

### RabbitMQ topology

| Exchange | Type | Binding key | Queue | Consumer |
|---|---|---|---|---|
| assistant.tasks | topic | task.ask.v1 and task.summarize.v1 | ai.text.q | Text workers |
| assistant.notifications | direct | telegram.send.v1 | telegram.send.q | Notifier |
| assistant.failed | topic | # | assistant.failed.q | Manual inspection tooling |

Declare exchanges and queues durably, publish persistent messages, and enable publisher confirms. Use mandatory routing and handle returned messages: a confirm alone is insufficient evidence that a message reached an intended queue. Only mark an outbox row published after a positive confirm and no routing return. Start each worker consumer with prefetch one and explicit, configurable concurrency. [RabbitMQ acknowledgements and confirms](https://www.rabbitmq.com/docs/confirms)

Business retries use due database outbox records, with available_at controlling the next publication time. This is an application scheduler and does not require a delayed-message plugin. RabbitMQ still transports every execution attempt and notification attempt. Avoid immediate nack-and-requeue loops for provider outages.

Apply dead-letter policies to work and notification queues. Malformed or unsupported broker deliveries are rejected without requeue to assistant.failed. Known tasks that exhaust their attempt budget are first saved as failed and then produce a failure envelope through the outbox. The failed queue is diagnostic; it is not the source of truth for task status. A dead-letter exchange and its bindings must exist before rejection. Broker dead-letter forwarding has its own safety limits, so application recovery must rely on database state. [RabbitMQ dead-letter exchanges](https://www.rabbitmq.com/docs/dlx)

A single RabbitMQ node and persistent local volumes demonstrate restart recovery, but do not survive every disk or host failure. A production deployment would separately choose replicated queues, backups, and an availability target. [RabbitMQ queue durability](https://www.rabbitmq.com/docs/queues)

## 5 Request Lifecycle

### Successful task

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant TG as Telegram
    participant GW as Gateway
    participant DB as PostgreSQL
    participant DP as Dispatcher
    participant MQ as RabbitMQ
    participant WK as AI worker
    participant AI as AI adapter
    participant NT as Notifier
    User->>TG: /summarize followed by text
    TG->>GW: Update with update_id and chat identity
    GW->>GW: Validate transport, command, owner and input limit
    GW->>DB: Transaction: dedup update, task, accepted reply, outbox intents
    DB-->>GW: Commit task_id
    GW-->>TG: Webhook HTTP 200 or advance polling offset after commit
    Note over GW,DB: Duplicate update finds the original outcome and creates no second task
    DP->>DB: Lease due outbox records
    DP->>MQ: Publish persistent job and accepted notification with mandatory routing
    MQ-->>DP: Publisher confirms and no returned message
    DP->>DB: Mark outbox records published
    MQ->>NT: Accepted notification reference
    NT->>DB: Claim notification and load saved text
    NT->>TG: Send accepted reply with task ID
    NT->>DB: Record returned Telegram message ID and delivery state
    NT->>MQ: Acknowledge notification
    MQ->>WK: Task reference and dispatch generation
    WK->>DB: Claim pending task with lease token and attempt budget
    WK->>AI: Run selected feature with saved model and prompt version
    AI-->>WK: Generated text and available usage metadata
    WK->>DB: Transaction: result, completed state, final reply, reply outbox
    DB-->>WK: Commit with matching lease token
    WK->>MQ: Acknowledge task delivery
    DP->>DB: Claim final reply outbox record
    DP->>MQ: Publish final notification reference
    MQ-->>DP: Publisher confirm
    DP->>DB: Mark record published
    MQ->>NT: Final notification reference
    NT->>DB: Claim reply after accepted reply is settled
    NT->>TG: Deliver final reply or remaining chunks
    TG-->>NT: Telegram message ID per chunk
    NT->>DB: Save delivery outcome
    NT->>MQ: Acknowledge notification
    TG-->>User: Task result
    Note over WK,NT: AI completion and Telegram delivery have separate states and retry budgets
```

The gateway supports one transport at a time. Webhooks require HTTPS and validation of the configured Telegram webhook secret header. Local long polling advances the offset only after the relevant update transaction commits. Duplicate deliveries are expected at the boundary. The identity key is bot_id plus update_id. [Telegram update delivery and webhooks](https://core.telegram.org/bots/api#getting-updates)

A supported update creates its task, processed-update record, accepted notification, and outbox intents in one transaction. Invalid user input creates a deduplicated explanation reply rather than an AI task. Unknown commands return help. A Telegram HTTP 200 acknowledges update admission; the accepted user-facing reply is a separate outgoing message.

The worker loads task data from PostgreSQL using the queued reference. It claims an eligible task with a unique lease token and dispatch generation, then records the attempt before invoking a feature. It releases the database transaction before making the model request. Success commits the output, completed state, final notification, and notification outbox record together. Only then does it acknowledge the RabbitMQ delivery.

The notifier loads stored text, splits it into deterministic chunks if needed, and records successful Telegram message IDs per chunk. The accepted reply has an earlier ordinal than the final reply for that task. A final reply waits until the accepted reply has succeeded or terminally failed; unrelated tasks continue independently. Status and history commands query PostgreSQL without waiting on the work queue, then schedule their own replies.

### Task states

```mermaid
stateDiagram-v2
    [*] --> Queued: admission transaction commits
    Queued --> Processing: worker claims lease and starts attempt
    Processing --> Completed: save result and notification intent
    Processing --> RetryScheduled: transient error and budget remains
    Processing --> Failed: permanent error or exhausted budget
    Processing --> RetryScheduled: expired lease recovered and budget remains
    RetryScheduled --> Processing: due retry delivery claims current generation
    Completed --> [*]
    Failed --> [*]
    note right of Completed
        Computation finished
        Reply delivery can still be pending
    end note
    note right of RetryScheduled
        A due outbox record schedules retry
        No immediate requeue loop
    end note
```

User-facing task states are queued, processing, retry scheduled, completed, and failed. A completed task may still have a pending or failed notification. A status response shows both. Accepted means the admission transaction committed, even if the dispatcher has not published yet. Completion order across different tasks is not guaranteed; every result includes its task ID.

### Retry and recovery decisions

Provisional defaults are three started AI attempts, a sixty-second model timeout, and a ninety-second processing lease. Delays before the second and third attempts are five and thirty seconds with jitter. These are configurable defaults to test, not measured performance claims. A hard attempt deadline must remain shorter than the lease, and timeout handling must cancel or fence work before lease expiry.

Retry temporary connection errors, provider timeouts, and appropriate temporary service or rate-limit responses. Respect a provider retry delay within the configured task lifetime. Treat invalid credentials, unsupported models, and invalid payloads as permanent until configuration or input changes. Store a sanitized error code instead of returning raw provider internals.

For a retryable outcome, the worker atomically writes retry_scheduled, the next generation, an attempt outcome, and an outbox record with a future available_at, then acknowledges the old delivery. The next delivered generation claims the task when due. A dispatcher reconciliation pass finds expired processing leases and either schedules a new generation or marks the task failed if its budget is exhausted. A late worker can commit only with its original matching lease token; stale writes are rejected.

Notification retries have a separate budget and follow the same durable scheduling pattern. Honor Telegram retry_after for rate limits. Use a shared database rate gate for per-chat and overall sending when multiple notifiers are enabled; the first version runs one notifier. A blocked bot or invalid recipient becomes a delivery failure without changing a completed task to failed.

## 6 API and Data Contracts

### Inbound boundary

POST /telegram/webhook receives a Telegram Update only when webhook mode is enabled. GET /health/live checks the gateway process; GET /health/ready checks required dependencies. Worker, dispatcher, and notifier readiness use process heartbeats or role health probes rather than relying on gateway health.

No public task-management HTTP API is required for the first release. Telegram commands map to SubmitTask, GetTaskStatus, and ListTaskHistory use cases. Future web endpoints can call those same use cases with a different authenticated caller identity.

### Versioned broker envelope

| Field | Type | Required | Meaning |
|---|---|---|---|
| message_id | UUID string | Yes | Stable outbox identity; a publication retry reuses it |
| schema_version | Integer | Yes | Envelope version, initially 1 |
| event_type | String enum | Yes | task.execute.v1, notification.send.v1, or task.failed.v1 |
| correlation_id | UUID string | Yes | Links a user request across roles |
| task_id | UUID string | For task work | Reference to authoritative task data |
| task_kind | String enum | For task work | ask or summarize; must match stored task kind |
| dispatch_generation | Integer | For task work | Rejects stale or already superseded delivery attempts |
| notification_id | UUID string | For replies | Reference to saved reply and destination |
| created_at | UTC timestamp | Yes | Envelope creation time |

Queue messages contain references and execution metadata rather than full input text or generated output. Consumers validate schema version, event type, route compatibility, identifier format, and task identity before execution. Each retry is a new generation and outbox identity; a republish of the same attempt retains its original message_id.

Persist the selected model identifier, feature prompt version, and execution policy snapshot at admission. A configuration change affects new tasks; already accepted tasks retain their recorded execution choices. Define schemas in contracts/messages.py and cover backward compatibility when adding optional fields or releasing a new version.

### Application data model

```mermaid
erDiagram
    PROCESSED_UPDATES ||--o| TASKS : creates
    TASKS ||--o{ TASK_ATTEMPTS : records
    TASKS o|--o{ NOTIFICATIONS : produces
    NOTIFICATIONS ||--o{ NOTIFICATION_CHUNKS : splits_into
    TASKS o|--o{ OUTBOX : schedules
    NOTIFICATIONS o|--o{ OUTBOX : dispatches
    PROCESSED_UPDATES {
        bigint bot_id PK
        bigint update_id PK
        bigint user_id
        bigint chat_id
        uuid task_id FK
        timestamp processed_at
    }
    TASKS {
        uuid id PK
        bigint user_id
        bigint chat_id
        text kind
        text status
        text input_text
        text result_text
        int dispatch_generation
        int attempt_count
        text lease_token
        timestamp lease_until
        text model_id
        text prompt_version
        timestamp created_at
    }
    TASK_ATTEMPTS {
        uuid id PK
        uuid task_id FK
        int attempt_number
        text lease_token
        text outcome
        text error_code
        timestamp started_at
        timestamp finished_at
    }
    NOTIFICATIONS {
        uuid id PK
        uuid task_id FK
        bigint chat_id
        text kind
        int ordinal
        text status
        text lease_token
        timestamp lease_until
        int attempt_count
    }
    NOTIFICATION_CHUNKS {
        uuid notification_id PK,FK
        int chunk_index PK
        text body
        bigint telegram_message_id
        text status
    }
    OUTBOX {
        uuid id PK
        uuid task_id FK
        uuid notification_id FK
        text event_type
        int schema_version
        jsonb payload
        timestamp available_at
        timestamp published_at
        text lease_token
        timestamp lease_until
    }
```

Use database constraints for unique bot_id plus update_id, unique task attempt numbers, unique notification ordinal per task, and unique notification chunk indexes. Outbox rows point to the task or notification they dispatch. Partial indexes support due unpublished records, pending task generations, and expired processing leases. All stored timestamps use UTC; user display can use a configured timezone.

Database task IDs are UUIDs. Telegram user, chat, and update identifiers use sufficiently wide integer storage. History is scoped by both owner user and chat. Unsupported group requests are rejected in the first version instead of silently applying private-chat authorization rules to a shared audience.

## 7 Consistency Idempotency and Replay

The target is durable state transitions with at-least-once job delivery, rather than exactly-once external side effects. A database transaction couples a state change to its next message intent. Workers use conditional claims and terminal-state checks to avoid repeating completed computation.

| Failure or duplicate | Expected behavior | Remaining limitation |
|---|---|---|
| Same Telegram update arrives twice | Unique update key yields one task and one set of reply intents | Different user messages are different requests |
| Database fails before admission commits | Do not acknowledge or advance the update offset | Intake waits for recovery |
| Database commits while broker is offline | Task remains saved; dispatcher publishes later | Queue wait grows during the outage |
| Publish succeeds but dispatcher crashes before marking published | Republish with the same message identity; consumer checks persisted state | A duplicate delivery is possible |
| Worker crashes before finishing | Unacknowledged delivery and lease reconciliation restore eligible work | An uncertain model call can incur repeated cost |
| Result commits but worker acknowledgement is lost | Redelivery observes completed task and skips AI | Completion reply may still be pending |
| Two workers see the same generation | One valid database claim wins; the other skips an active duplicate | Recovery requires expired-lease reconciliation |
| Old worker returns after lease recovery | Conditional commit fails for its stale token | The external model request may already have run |
| Telegram accepts a chunk but the response is lost | Preserve uncertain delivery state and retry according to policy | A duplicate reply is possible |
| Telegram delivery fails after AI completion | Retry the saved reply; keep task completed | User may need status or history to find the outcome |

A consumer acknowledges an active duplicate only because the persisted task or notification lease has an independent recovery path. Dispatchers must also lease outbox records and release or recover abandoned publication claims. Database fencing protects final state; it cannot undo an external request already sent.

A notification send lease has a bounded HTTP timeout. Reconciliation reschedules expired leases. Stored chunk IDs prevent known successful chunks from being sent again, but a lost HTTP response remains ambiguous. Telegram sendMessage does not provide an application-selected idempotency token; the design does not claim duplicate-free delivery. [Telegram sendMessage contract](https://core.telegram.org/bots/api#sendmessage)

Manual replay is a developer operation, not a Telegram user command in version one. Replaying an existing failed task creates a new task linked to the original and a fresh budget. Invalid envelopes must be corrected and validated before replay. An inspection of the failed queue does not automatically rerun every failed task.

## 8 Security and Privacy Considerations

Authenticate the webhook transport and derive user_id and chat_id from Telegram updates, not from AI output. Enforce task ownership on status and history reads. Keep the initial audience to private chats. Ordinary model output is text; it does not execute shell commands or trigger administrative operations.

Load bot tokens, database credentials, and AI keys from environment or a secret store. Keep local secrets out of version control. An .env.example will document names with empty example values. Use separate broker credentials for roles where practical, and restrict management interfaces to local or private access.

Log task IDs, correlation IDs, error categories, attempts, and timings. Avoid logging full prompts, responses, bot tokens, and authorization headers. Set input length, output token, pending-task, and per-user admission limits. The AI adapter must expose timeouts and bounded retries; disable hidden SDK retry multiplication when application retries own the budget.

Before deployment, choose retention periods for inputs, results, attempts, processed update keys, and delivered notifications. Keep deduplication keys long enough to cover the supported replay window. A deletion process should remove text payloads consistently and preserve only the minimal operational metadata agreed for the project. AI provider data handling and the hosting region remain decisions for the deployment stage.

## 9 Operational Readiness

No throughput or availability target has been measured. The following are proposed launch checks for a classroom or local demonstration, not production SLOs.

| Signal | What to observe | Initial launch check |
|---|---|---|
| Task backlog and oldest pending age | Work arrival versus available workers | Backlog drains after workers restart |
| Due unpublished outbox count and age | Broker outage or failed dispatcher | Committed work publishes after broker recovery |
| Task completion and terminal failures by kind | Feature or provider failures | Every admitted test task has a saved outcome |
| Attempt latency, retries, and timeout count | Provider health and budget use | Configured attempt budget is enforced |
| Notification backlog and send failures | Telegram delivery health | Delivery faults do not rerun AI |
| Expired processing and publication leases | Crashes and stuck work | Reconciliation recovers them within its configured scan interval |
| Failed queue depth | Invalid deliveries and exhausted jobs | Failed jobs can be inspected and traced to database records |

Use structured logs with role and correlation ID. Add a minimal metrics interface when instrumentation is implemented, and expose broker queue statistics through the management UI. Each long-running role records a heartbeat and handles shutdown by stopping intake, allowing bounded in-flight work, and leaving unfinished work recoverable.

Required end-to-end demonstrations are: successful ask and summarize; scoped status and history; duplicate update admission; worker termination during AI processing; broker outage after database admission; permanent AI failure; temporary AI failure followed by success; and Telegram send failure after a saved AI result. Start with fake AI and Telegram adapters, then perform a small explicit smoke test with real credentials when configured.

Deploy one gateway and one notifier first. Increase worker count only after race and recovery tests pass and AI concurrency limits are configured. A rollback stops new admission, preserves database and broker volumes, and returns to a compatible application version. Schema and envelope changes require an explicit migration and compatibility plan.

## 10 Alternatives Considered

| Alternative | Benefit | Reason for the proposed choice |
|---|---|---|
| Direct AI call in the bot handler | Least code for a small bot | Separating intake and work better demonstrates queueing and interruption recovery |
| Celery over RabbitMQ | Existing task scheduling and worker tooling | Direct aio-pika keeps exchanges, confirms, acknowledgements, and contracts explicit for the RabbitMQ project |
| Separate service repository for every feature | Strong deployment separation | One package is easier to evolve initially; runtime roles already scale independently |
| Publish to RabbitMQ immediately after a task insert | Fewer components | A crash between the insert and publish leaves stranded work; a transactional outbox closes that application gap |
| Retry through fixed TTL queues | Keeps delay handling in the broker | A due outbox scheduler shares the existing transaction and supports different task and notification delays; TTL queues remain an optional learning extension |
| Add Redis, vector search, and file storage immediately | Supports more advanced features | Current text-only workflows need PostgreSQL and RabbitMQ; additional infrastructure can follow a concrete feature |

These are recommendations, not final user-approved choices. The outbox adds one process and reconciliation logic, but it makes accepted work and recovery behavior reviewable and testable.

## 11 Open Questions

The immediate review decision is whether to accept the proposed module tree and Python foundation. Other choices can wait until implementation or deployment: AI provider and model, expected users and pending-job limits, hosting environment, retention policy, and whether media processing or conversational memory should be the first extension.

The requested template-based Word deliverable is blocked by local document runtime availability. The reference file remains unchanged. This does not prevent reviewing the module proposal or the engineering diagrams.

## 12 Decision and Next Steps

Confirm the module tree before application scaffolding. After confirmation, implement a thin end-to-end slice with deterministic adapters, then add the remaining commands and failure behavior. Preserve the same interfaces when connecting a real AI provider and Telegram bot.

| Milestone | Deliverable | Exit criteria |
|---|---|---|
| M0 | Module and system design review | User confirms tree and stack |
| M1 | Package, configuration, Compose, migrations, one ask path with fakes | A submitted update produces a saved task and delivered fake reply through real RabbitMQ |
| M2 | Summarize, status, history, help, and versioned contracts | Feature and ownership scenarios pass |
| M3 | Outbox recovery, retries, leases, failed queue, delivery recovery | Crash and dependency-failure demonstrations pass |
| M4 | Configured provider and Telegram smoke test | Small real bot flow works with bounded model usage |

Implement the outbox transaction in the M1 vertical slice; M3 expands its crash and outage coverage rather than replacing a knowingly unsafe admission flow. Document exact startup commands, environment variables, topology, and extension steps with the implementation.

## Sources

The links embedded above are official RabbitMQ, Telegram, FastAPI, and aio-pika documentation reviewed on 7 November 2026. Architectural boundaries, retry defaults, schema fields, and acceptance checks are project proposals inferred from those capabilities and the requested features.
