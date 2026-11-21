# Member B bot operations

The repository includes runnable Telegram intake, AI execution, notification delivery,
and composition for the four logical roles. `/ask` and `/summarize` have passed
end-to-end tests over real PostgreSQL and RabbitMQ with deterministic AI and Telegram
fakes. On 21 November 2026, real `/ask` requests through `@hpt420Bot` and Gemini
`gemini-3.5-flash-lite` completed with one AI attempt each. PostgreSQL contained the
saved results, delivered accepted/final notifications, and all Telegram chunk IDs;
the user confirmed the reply. Bot logs contained neither configured credential
value. Human peer review remains pending.

## Start locally in PowerShell

Run from the repository with Python 3.12, uv, and Docker Desktop available:

```powershell
Set-Location D:\CS_420_RabbitMQ
uv sync --locked
docker compose up -d --wait postgres rabbitmq
uv run alembic upgrade head
uv run python -m ai_task_assistant.entrypoints.bot
```

Keep the existing `.env`; do not replace it with `.env.example`. The last command
starts polling, dispatcher/recovery, worker, and notifier in one local process.
It uses the real database, broker, and Telegram API. Ctrl+C stops the local process;
`docker compose stop postgres rabbitmq` stops services while retaining their data.
Do not remove volumes during a routine restart.

Edit only the required settings in your private `.env`. These names include the
`ASSISTANT_` prefix:

| Setting | Meaning |
|---|---|
| `ASSISTANT_DATABASE_URL` | Host connection, normally `postgresql+asyncpg://assistant:assistant@127.0.0.1:5432/assistant` for local Compose |
| `ASSISTANT_RABBITMQ_URL` | Host connection, normally `amqp://assistant:assistant@127.0.0.1:5672/` |
| `ASSISTANT_TELEGRAM_BOT_TOKEN` | BotFather token; required for polling/webhook and notifier |
| `ASSISTANT_TELEGRAM_MODE` | `polling` locally, or `webhook` for the HTTP gateway |
| `ASSISTANT_AI_PROVIDER` | Provider name: `gemini`, `openai`, or `fake`; never put an API key here |
| `ASSISTANT_AI_API_KEY` | Private API key; required for a real provider worker |
| `ASSISTANT_AI_MODEL` | Model ID enabled on your provider account; required with a real provider |
| `ASSISTANT_AI_BASE_URL` | OpenAI-compatible API root, default `https://api.openai.com/v1`; the adapter appends `/chat/completions` |

Gemini uses its own Google endpoint and ignores `AI_BASE_URL`. `fake` needs no AI
key and uses `fake-v1` when the model setting is empty, while still sending actual
Telegram replies in this runtime. Real provider calls may use the account's quota.
Startup validates credentials for the selected role. The bot identity is obtained
with Telegram `getMe`; it is not hardcoded. The configured token's identity was
checked as `@hpt420Bot`. The live smoke above additionally verified task execution
and reply delivery. Model availability depends on the account: the provider rejected
the older `gemini-2.5-flash-lite` model and named `gemini-3.5-flash-lite` as its
replacement; the replacement was tested before starting the bot.

Polling advances its next update offset only after a committed admission/processed-update decision.
Polling refuses to start while Telegram reports an active webhook. Remove that
webhook through Telegram's `deleteWebhook` API before switching back to polling.
Never run polling and webhook intake concurrently for the same bot, or start two
polling instances for one token.

## Run separate processes

Open one terminal per command, each in the repository and using the same `.env`:

```powershell
uv run python -m ai_task_assistant.entrypoints.polling
uv run python -m ai_task_assistant.entrypoints.dispatcher
uv run python -m ai_task_assistant.entrypoints.worker
uv run python -m ai_task_assistant.entrypoints.notifier
```

Each command occupies its own terminal; the block lists four independent commands.
`entrypoints.bot --role polling|dispatcher|worker|notifier` selects the same roles.
Stop an existing Compose dispatcher before using the host dispatcher if you want
only one dispatcher during a local demonstration. The database/broker containers
are sufficient; no bot container profile is required.

For webhook mode, set `ASSISTANT_TELEGRAM_MODE=webhook` and a private
`ASSISTANT_TELEGRAM_WEBHOOK_SECRET` containing 1–256 letters, digits, `_`, or `-`.
Start the gateway in place of polling:

```powershell
uv run uvicorn ai_task_assistant.entrypoints.web:create_live_app --factory --host 127.0.0.1 --port 8000
```

Provide a public HTTPS endpoint through your deployment and register its
`/telegram/webhook` URL with Telegram `setWebhook`, using the same `secret_token`.
Registration is a separate operator step; the app does not register or delete a
webhook automatically. Run dispatcher, worker, and notifier separately. The endpoint
checks `X-Telegram-Bot-Api-Secret-Token`, validates updates, and returns success only
after the gateway's admission decision. Invalid secrets return 403; unavailable
storage returns 503 so Telegram can retry.

`/health/live` reports the HTTP process. `/health/ready` on the live app checks
database access, a broker connection, and recent dispatcher/worker/notifier
heartbeats. A stale role makes it return 503. The injectable `create_app` factory
remains suitable for offline tests and returns 503 without live dependencies.

## Try the commands

Open a private chat with the bot matching your token and send:

```text
/start
/help
Explain what RabbitMQ does in two sentences.
/news trí tuệ nhân tạo
/summarize RabbitMQ transports messages between services. PostgreSQL stores durable task state. The dispatcher publishes committed outbox references.
/history
/status <task UUID from the accepted reply or history>
```

Wait at least one second between AI submissions with the default admission limit.
The accepted reply includes a UUID. A successful task later receives its saved
answer, split into Telegram-safe chunks when needed. `/status` shows computation
and each delivery ordinal separately. `/history` lists the caller's latest ten
tasks; both user and chat must match. Commands addressed as `/ask@hpt420Bot` are
accepted only when the suffix matches the configured bot's actual username.
Group messages, bot senders, and commands for another bot are ignored and recorded
as processed. Ordinary private-chat text is chat input. Attach TXT/MD/PDF with
caption `/summarize` or reply `/summarize` to a document. See
[chat/files/news operations](conversation-files-news.md) for memory, file limits,
five-article source handling and the required migration/restart sequence.

## Bounds, retries, and restart behavior

Defaults are 12,000 input characters, 512 requested output tokens, and 16,000 output
characters. Configure `ASSISTANT_MAX_INPUT_CHARS`, `ASSISTANT_MAX_OUTPUT_TOKENS`, and
`ASSISTANT_MAX_OUTPUT_CHARS`. Empty or oversized output fails with a sanitized
outcome. Features use saved model IDs and prompt versions. Task lifetime defaults
to 3,600 seconds (`ASSISTANT_TASK_LIFETIME_SECONDS`).

AI timeout defaults to 60 seconds inside a 90-second processing lease; Telegram
timeout defaults to 20 seconds inside a 90-second notification lease. Keep each
timeout shorter than its lease. `ASSISTANT_MAX_ATTEMPTS` and
`ASSISTANT_NOTIFICATION_MAX_ATTEMPTS` default to three independent attempts. The
first claim freezes the budget. Temporary errors schedule delayed outbox work;
permanent errors and exhaustion terminate. Provider retry hints are respected,
and the HTTP adapters make one request per application attempt.

`ASSISTANT_ADMISSION_INTERVAL_SECONDS` defaults to one second per bot/user.
Shared committed send gates use `ASSISTANT_TELEGRAM_GLOBAL_INTERVAL_SECONDS`
(default 0.04) and `ASSISTANT_TELEGRAM_CHAT_INTERVAL_SECONDS` (default one second)
per bot and per bot/chat. Rate waits do not rerun AI.

Restart stopped roles against the same database and broker. The dispatcher
reconciles expired computation and notification leases independently and republishes
due outbox references. Active claims are not stolen. Completed task redelivery
skips inference; known successful notification chunks keep their saved Telegram
message IDs and are skipped on retry. An accepted notification must settle as
delivered or failed before the task's final notification can be claimed.

A completed computation can have pending or failed delivery. A Telegram failure
does not change its saved AI result. A broker acknowledgement follows the committed
next state. An uncertain external HTTP result can still duplicate an AI call or
Telegram reply if the process loses the response before recording success; this
system does not guarantee exactly-once external effects.

## Verify and troubleshoot

```powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest -m "not integration"
uv run pytest tests/integration --run-integration -v
uv run pytest tests/e2e/test_durable_bot_workflow.py --run-integration -v
uv run python -m ai_task_assistant.entrypoints.platform status --require-dispatcher
```

The recorded handoff checks are 246 offline tests, 22 platform integration tests
with two optional outage tests skipped, two real SQL/RabbitMQ workflow cases
(`/ask` and `/summarize` with fake providers), and seven offline bot workflow cases.
Counts can grow; report the actual command and result when repeating checks.
See [the self-test guide](self-test-guide.md) for platform inspection and optional
service-outage checks.

If replies do not arrive, inspect `/status`, process startup events, role heartbeats,
and queue depths. Check all four roles are running, the token belongs to the bot
you opened, the configured model is available, and the provider key matches the
provider name. A provider rejection can produce a durable failed task rather than
a missing task. A failed final notification is separate from that outcome.

Runtime JSON logs allow operational IDs, counts, roles, and error types while
excluding prompts, replies, credentials, URLs, and exception bodies. Keep `.env`,
API keys, tokens, and message contents out of commits, screenshots, and bug reports.
Share sanitized commands, failing test names, and event/error types.

## Extend a feature or provider

A feature handler exposes a `TaskKind` and implements `handle(text, config)` using
the application `LanguageModel` port. Keep prompt versions explicit and reject
unsupported saved versions. Register the concrete handler in `bootstrap/bot.py`;
application use cases must not import features, adapters, or bootstrap. Add offline
handler and command-to-result scenarios using deterministic providers.

A new task kind requires coordinated domain enum, v1 contract/routing, gateway,
registry, and test changes. Preserve existing v1 envelopes and reference-only
messages; agree on shared port/schema/migration edits with Member A before changing
them. One editor owns each shared file per PR.

A new AI adapter implements `generate(prompt, config) -> GeneratedText` behind the
same port, maps transport errors to sanitized transient/permanent provider errors,
and leaves retry scheduling to the application. Wire it in bootstrap, add explicit
configuration validation, and test HTTP behavior offline. Dependency metadata or
migration changes remain coordinated Member A work. Human peer review remains a
release gate; repeat a bounded provider/Telegram smoke test after changing adapters.
