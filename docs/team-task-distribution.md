# Two Person Implementation Plan

This plan divides the Telegram AI Task Assistant between two developers, with clear module ownership and shared integration checkpoints. Member A owns persistence, messaging, and the dispatcher. Member B owns the bot workflow, AI execution, and reply delivery. Replace these labels with your names when assigning the work.

Planning basis: [module tree](module-tree.md) and [system design](system-design.md).
The shared base has been extended by Member A with durable platform adapters and
workflows, documented in the implementation handoff below. Member B now supplies
the connected Telegram and AI runtime. Both members must review the additive
platform interfaces and transaction rules before merging.
See [development-contracts.md](development-contracts.md) for explicit limits and
[CONTRIBUTING.md](../CONTRIBUTING.md) for the branch and review workflow.

## Member A implementation handoff

Member A implementation is available for A1 through A8. The platform has real PostgreSQL/RabbitMQ tests and an operational dispatcher. Teammate review remains pending; implementation availability does not mark every shared acceptance milestone complete.

| Task | Implementation delivered | Evidence |
|---|---|---|
| A1 | Locked environment retained, platform settings/logging, Docker migration and dispatcher profile | Offline configuration checks, container build and runtime health |
| A2 | Initial Alembic schema and SQL models | Isolated upgrade/downgrade/replay and model-drift checks |
| A3 | Transactions, update reservation, task/send claims, attempt history, chunks, rate gates | Real rollback, concurrency, due-time, ownership, and stale-token tests |
| A4 | Compatible topology, persistent confirmed publisher, validated consumer, dead-letter policy | Real routing, mandatory returns, invalid payloads, and redelivery tests |
| A5 | Leased outbox dispatch and dispatcher entrypoint | Real DB-to-broker dispatch and uncertain-publication tests |
| A6 | Expired task/send/publication recovery with saved budgets | Real worker/send expiry tests and stale-writer fencing |
| A7 | Status, heartbeat, queue counts, and explicit failed-message inspection | CLI checks and metadata-only inspection/requeue test |
| A8 | Live service tests, explicitly gated shutdown checks, and operations guide | PostgreSQL and RabbitMQ outage recovery plus documented startup and handoff |

Read [Member A operations](member-a-operations.md), [platform interfaces](member-a-platform-contracts.md), and [Member B bot operations](member-b-operations.md). Bot workflows now use these interfaces. The extended in-memory fakes support serial caller scenarios; they do not establish SQL concurrency, isolation, or crash recovery.

## Scope and workload

### Member B implementation progress

B1-B8 implementation is available, including runtime composition, live HTTP
adapters, command handling, independent execution/delivery retries, offline and
real-service workflow tests, and the [bot operations guide](member-b-operations.md).
Human peer review remains pending. On 21 November 2026, real `/ask` requests through
`@hpt420Bot` and Gemini `gemini-3.5-flash-lite` completed in one AI attempt each,
with saved results and delivered accepted/final chunk IDs. The user confirmed
receiving the result. Polling is running; an external webhook deployment was not
part of this local smoke test.

| Task | Implementation available | Evidence and remaining gate |
|---|---|---|
| B1 | Immutable task/notification rules, leases, ownership, and application ports | Offline lifecycle and boundary tests; human review pending |
| B2 | Atomic admission, execution, owned status/history, and notification intents | Caller tests plus real SQL/RabbitMQ `/ask` and `/summarize` workflow cases |
| B3 | Private-chat command intake, polling, secret-checked webhook, health/readiness | Offline boundary/runtime tests; external webhook deployment not verified |
| B4 | Ask/summarize registry, Gemini/OpenAI-compatible/fake AI adapters, worker | Offline HTTP/worker tests, real-service fake-provider workflows, and real Gemini/Telegram `/ask` smoke |
| B5 | Independent notifier, saved chunks, ordered replies, Telegram adapter | Offline chunk retry tests and real SQL/broker saved-ID-before-ack checks |
| B6 | Frozen budgets, timeouts, lifetime/input/output bounds, provider hints and shared gates | Offline regressions plus platform gate/fencing tests |
| B7 | Deterministic providers and offline/real-service end-to-end harnesses | Recorded: 246 offline tests, 22 platform integrations with 2 optional skips, 2 durable workflow cases; 7 offline bot cases are part of the offline count |
| B8 | Command, startup, settings, restart, and feature/provider extension guidance | Operations guide available; human handoff review pending |

Real-service workflow tests run the production gateway, dispatcher, worker,
notifier, and consumer over isolated PostgreSQL/RabbitMQ, using fake external AI
and Telegram providers. They establish committed results/chunks before broker
acknowledgement and duplicate handling. Offline snapshots establish caller behavior
only. An external response lost before its success is recorded can still repeat a
provider call or Telegram reply.

The approved follow-up adds ordinary chat with bounded persisted memory, attached
TXT/MD/textual-PDF summaries and `/news <topic>` for five sourced BBC articles.
See the [approved design](superpowers/specs/2026-11-21-conversation-files-news-design.md)
and [operations](conversation-files-news.md). NEWS is additive to the v1 message
contract and requires the new task-kind migration and updated workers. Voice,
OCR and document retrieval remain deferred.

On 21 November 2026 the project owner authorized the follow-up local admin frontend:
all users' stored task conversations and a realtime PostgreSQL/RabbitMQ workflow
view. Its additive read-only ports, SQL/HTTP readers, standalone runtime and static
frontend are tracked in the [dashboard plan](superpowers/plans/2026-11-21-admin-dashboard.md)
and [operations guide](dashboard-operations.md). Existing broker contracts, schema
and bot delivery behavior remain unchanged. The project owner confirmed both tabs
work locally. Automated visual checks and human peer review remain separate.

| Person | Main responsibility | Owned effort points | Shared responsibility |
|---|---|---:|---|
| Member A | Database, RabbitMQ, outbox dispatcher, recovery infrastructure | 31 | Interface review, integration, failure testing, final demo |
| Member B | Telegram, task use cases, AI features, workers, notifications | 31 | Interface review, integration, failure testing, final demo |

Points express relative complexity: 2 is small, 3 is moderate, and 5 is substantial. They are planning estimates, not days or measured productivity. Shared tasks are additional work for both people. Reassess the balance after the first working end-to-end slice, particularly notifier complexity versus database recovery complexity.

## Shared work before parallel implementation

Complete S1 together before implementing incompatible adapters. Neither developer needs to wait for the other's complete subsystem: agree on interfaces, then use in-memory repositories and fake providers to work independently.

| ID | Work | Primary editor | Completion condition |
|---|---|---|---|
| S1 | Review the tree, task states, repository interfaces, handler interface, message envelopes, and error categories | B drafts domain and ports; A drafts broker contracts | Both review the interfaces and sample request, task, notification, and broker messages |
| S2 | Agree on database transactions and ownership boundaries | A | Both can explain which records must commit together and when a broker delivery may be acknowledged |
| S3 | Wire all four process roles and run the first /ask path with fakes | A edits shared composition; B supplies feature and Telegram registrations | A submitted update passes through PostgreSQL and real RabbitMQ to a recorded fake Telegram reply |
| S4 | Execute the shared failure matrix and final demonstration | B maintains the end-to-end scenario list; both run it | Required scenarios below pass, and both developers can explain the full request lifecycle |

S1 must specify these interface behaviors, even if exact Python class names change:

- **Task repository:** create a task; find it by owner and chat; list history; atomically claim a generation; commit a result only for a valid lease token; record attempts and retry transitions.
- **Unit of work:** one transaction can write the task or notification, processed update, and next outbox intents. Repository methods do not commit independently inside these flows.
- **Outbox repository:** lease due rows, record confirmed publication, release failed claims, and recover expired claims.
- **AI and feature interfaces:** receive validated input and a saved execution configuration; return generated text plus available usage metadata; expose sanitized transient or permanent errors.
- **Notification repository and sender:** claim a reply, enforce per-task reply ordering, save successful chunk IDs, and schedule retries independently from task execution.
- **Broker contracts:** stable message_id, schema version, event type, correlation ID, task or notification ID, task kind, and dispatch generation where applicable. Define how unsupported versions are handled.

## Member A tasks

A implements the platform adapters and the durable dispatch path. Include relevant automated checks with each task; A8 adds cross-component recovery scenarios.

| ID | Task and deliverable | Depends on | Done when | Points |
|---|---|---|---|---:|
| A1 | Set up the Python package, dependency lock, environment example, Dockerfile, Compose, settings, and structured logging | S1 scope agreement | Both developers can start PostgreSQL and RabbitMQ from documented commands; application roles have explicit configuration and startup paths | 3 |
| A2 | Create SQLAlchemy models and Alembic migrations for processed updates, tasks, attempts, notifications, chunks, and outbox | S1, S2 | A fresh database migrates successfully; deduplication and uniqueness constraints exist; schema matches the agreed contracts | 5 |
| A3 | Implement PostgreSQL repositories, unit of work, atomic claims, fencing checks, and due-record queries | A2, S1 ports | Transaction rollback is verified; duplicate admission and concurrent claims behave correctly; stale tokens cannot overwrite current state | 5 |
| A4 | Implement RabbitMQ connections, durable topology, versioned publishing, consumer transport, confirms, mandatory returns, and dead-letter policies | S1 broker contracts; A1 for integration | Jobs and notifications reach their queues; unroutable publication fails visibly; invalid deliveries can reach the failed queue | 5 |
| A5 | Implement the outbox dispatcher, scheduled retries through available_at, publication claims, and dispatcher entrypoint | A3, A4 | Only committed, due records publish; failed or uncertain publication remains recoverable; duplicate publication keeps the same message identity | 5 |
| A6 | Implement expired-lease reconciliation for tasks, notifications, and outbox claims using the agreed state and attempt rules | A3, A5; B1, B6 rules | An abandoned claim is recovered without exceeding its attempt budget; late workers cannot commit stale results; expired sends can be rescheduled | 3 |
| A7 | Add failed-message inspection tooling and role health or heartbeat support | A4, A5 | The team can inspect failure metadata and queue backlog without automatically replaying jobs; dispatcher health is observable | 2 |
| A8 | Add PostgreSQL and broker integration scenarios; document local operations and recovery | A2 through A7 | Database/broker outage and dispatcher restart scenarios pass with real dependencies; setup and recovery instructions are reproducible | 3 |
| | **Total** | | | **31** |

A owns implementing database methods requested by B. B should not bypass repositories with SQL in bot or worker code. A6 calls shared domain transition rules; it must not introduce a second interpretation of task states or retry budgets.

## Member B tasks

B implements the application behavior on top of the shared interfaces. Start with fakes while A builds the concrete database and broker adapters.

| ID | Task and deliverable | Depends on | Done when | Points |
|---|---|---|---|---:|
| B1 | Implement task and notification entities, state transitions, application ports, and handler interface | S1 | Domain code is framework-free; valid and invalid transitions, attempt limits, and ownership rules have focused tests | 3 |
| B2 | Implement submit, execute, status, and history use cases, including processed-update deduplication and notification intents | B1; A3 for database integration | Admission writes its records in one transaction; status shows task and delivery state; another user or chat cannot read the task | 5 |
| B3 | Implement Telegram command parsing, private-chat validation, local polling, webhook boundary, gateway entrypoints, and health routes | S1, B2 interfaces; A1 configuration | All supported commands normalize correctly; polling offsets advance after commit; webhook requests are checked; only one intake mode runs | 5 |
| B4 | Implement ask and summarize handlers, prompt versions, feature registration, fake and selected AI adapters, and worker orchestration | B1; S1 broker contract; A4 for integration | Queued jobs invoke the correct handler; results and notification intents commit before acknowledgement; a completed redelivery skips AI | 5 |
| B5 | Implement notifier orchestration, Telegram sending, deterministic chunking, delivery recording, reply ordering, and notifier entrypoint | B1; A3 notification methods; A4 transport | Accepted replies precede final replies or settle as failed; known successful chunks are skipped; failed sends do not rerun AI | 5 |
| B6 | Implement AI and notification retry decisions, input/output limits, timeouts, admission limits, and shared sending rate policy | B1; coordinate storage needs with A3 and recovery with A6 | Temporary errors schedule bounded retries; permanent failures terminate; Telegram retry delays are respected; retry layers do not multiply attempts | 3 |
| B7 | Add application unit scenarios, deterministic AI/Telegram fakes, and the end-to-end test harness | B2 through B6 | Command-to-result scenarios run without paid model calls; injected timeouts, send failures, and duplicate updates produce predictable assertions | 3 |
| B8 | Write command usage and feature-extension instructions; prepare bot examples for the final demo | B3 through B7 | A teammate can use every command and understand how to add a new text feature or AI adapter | 2 |
| | **Total** | | | **31** |

B4 includes execution and the worker entrypoint; A4 supplies the generic RabbitMQ consumer transport. B5 includes notifier orchestration; A3 supplies its persistent claim and chunk-recording operations. This keeps messaging and database implementation separate from business behavior.

## File ownership and review boundaries

Paths below are implementation ownership boundaries, relative to the repository root. Shared ownership means joint review; keep one primary editor per pull request to limit merge conflicts.

| Area | Primary owner | Required coordination |
|---|---|---|
| Root package files, lockfile, Dockerfile, compose.yaml, environment example | A | B requests new AI or HTTP dependencies through A |
| bootstrap/settings and logging | A | B supplies configuration needs |
| bootstrap dependency wiring | A as integration editor | Both review registrations and role configuration |
| domain/ | B | A reviews state, persistence, and recovery implications |
| application/ports/ | B | Both review interface changes before adapting callers |
| application/tasks/, application/notifications/, application/policies/ | B | A reviews transactions, claim behavior, and persistence needs |
| application/outbox/ and reconciliation orchestration | A | B reviews retry and lifecycle behavior |
| features/ and outbound/llm adapter | B | Shared handler contract |
| contracts/messages.py | A | B reviews producer and consumer compatibility |
| outbound/postgres/, migrations/ | A | B reviews fields needed by application flows |
| outbound/rabbitmq/, infra/rabbitmq/ | A | B reviews routing and acknowledgement requirements |
| inbound/telegram/, outbound/telegram/ | B | A reviews stored delivery data and scheduling needs |
| entrypoints/dispatcher.py | A | Shared configuration |
| entrypoints/web.py, polling.py, worker.py, notifier.py | B | A reviews process startup and dependency wiring |
| tests/unit/ | Each owns tests for their modules | Peer reviews behavior and edge cases |
| tests/integration/ database and broker scenarios | A | B supplies representative use-case inputs |
| tests/e2e/ and tests/fakes/ | B as integration editor | Both own the acceptance and failure matrix |
| docs/ | Each maintains their area | Both keep architecture and implementation consistent |

Except where shown otherwise, source module paths are under src/ai_task_assistant/. Avoid concurrent edits to migrations, the dependency lock, shared contracts, and dependency wiring. Agree on a small interface change first, then update implementation and tests in the same change or coordinated compatible changes.

## Integration milestones

Use these milestones as ordering checkpoints. There is no assumed deadline because team availability has not been provided.

| Milestone | Member A focus | Member B focus | Shared exit condition |
|---|---|---|---|
| M0 Interface agreement | Draft schemas, broker envelopes, and transaction boundaries | Draft domain states, ports, handler and sender interfaces | S1 and S2 reviewed; module tree and stack confirmed |
| M1 First working /ask | A1 through A5 for the minimum path | B1 through B5 for the minimum path, using fakes | One update becomes a saved task, queued job, saved result, and recorded fake reply through real PostgreSQL and RabbitMQ |
| M2 Complete command set | Finish repository queries, routing, and schema details | Finish /summarize, /status, /history, /start, /help and reply formatting | All commands work and ownership checks pass |
| M3 Recovery and failure behavior | A6 through A8 | B6, B7 and remaining execution/delivery tests | Shared failure matrix passes and retry budgets hold |
| M4 Real bot and handoff | Verify deployment configuration and operating guide | Connect configured AI provider and Telegram bot; finish B8 | Small real smoke test works, documentation is complete, and both people can present the system |

M1 includes transactional outbox writes from the start. M3 expands interruption and outage coverage. The first slice can use fakes for external AI and Telegram calls, but it must use the actual database and broker so interface mismatches appear early.

## Shared acceptance and failure matrix

Each item needs an observable result in the database, broker, fake call log, or Telegram response. A leads infrastructure fault setup; B leads application assertions. Both run and review the completed scenarios.

Checked items below have automated evidence from the recorded offline/platform/workflow runs; real polling/Gemini `/ask` also passed its smoke test. Human peer review, worker termination, and optional service-outage demonstrations remain separate acceptance work.

- [x] /ask and /summarize produce persisted results and the expected replies.
- [x] /status distinguishes completed computation from pending or failed reply delivery.
- [x] /history returns the caller's latest ten tasks; cross-user and cross-chat access is denied.
- [x] Repeated delivery of the same Telegram update creates one task and one set of reply intents.
- [ ] With one sequential worker, jobs run one at a time; adding a second worker permits independent tasks to overlap. Do not assert completion order across workers.
- [ ] Stopping a worker during processing permits recovery within the configured lease/reconciliation behavior; completed tasks are not recomputed after redelivery.
- [x] A late worker holding a stale lease token cannot overwrite a recovered task outcome.
- [ ] Broker downtime after admission leaves the saved task recoverable through the outbox.
- [x] A dispatcher interruption around publication can cause duplicate delivery without duplicate committed task results.
- [x] Temporary AI errors retry within the budget; permanent errors or exhaustion record a failed task and failure intent.
- [x] Malformed broker messages enter the failed-message inspection path without an immediate requeue loop.
- [x] A Telegram send failure retries delivery of the saved text without another AI call; known successful chunks are skipped.
- [x] Expired notification and outbox claims recover; active claims are not stolen early.
- [x] Missing configuration produces a useful startup error, and logs do not expose tokens or full prompt content.

Uncertain external HTTP outcomes can still repeat an AI call or Telegram reply. Include that limitation in the demo explanation; do not claim exactly-once external delivery.

## Collaboration and completion rules

1. Work in small branches by task, for example feat/a4-rabbitmq or feat/b3-telegram. Use whichever Git hosting workflow the team chooses; this plan does not create or publish branches.
2. Review each other's changes, especially shared contracts, state transitions, transaction scope, and acknowledgement timing.
3. At each integration checkpoint, report the completed task IDs, the interface or dependency needed next, and any estimate that has changed.
4. Keep tests with the behavior they validate. Do not postpone all testing to the final milestone.
5. If one person becomes blocked, continue against an agreed fake or take a self-contained test/documentation task; avoid duplicating the other person's adapter.
6. A task is done when its deliverable, relevant checks, peer review, and necessary documentation are complete. Both developers must be able to start the application and explain the full flow, including PostgreSQL's role and RabbitMQ's role.
