# Chat, file summaries and BBC news

The bot accepts ordinary private-chat text. `/ask` remains an alias; it is no
longer required. All three features use the existing saved-task/outbox/worker and
independent Telegram delivery pipeline.

## Use

```text
Tôi tên là Linh, đang học RabbitMQ.
Bạn nhớ tên tôi không?
/news trí tuệ nhân tạo
/news technology
/history
/status <task UUID>
```

For a file summary, attach a **TXT, MD/Markdown or textual PDF** with caption
`/summarize`, or reply `/summarize` to a previously attached file. A document sent
without a caption also starts a summary. `/summarize <text>` remains compatible.
The bot's command menu advertises `/summarize` and `/news`; `/help` describes chat.

## Conversation memory

The worker reads saved completed ASK tasks for the same **user and chat**. It uses
up to six recent turns, within an 8,000-character history budget, looking back over
the latest 100 tasks. The current message has the ordinary input limit separately.
Full turns that do not fit are omitted. Summaries/news, failed/pending tasks and
requests at or after the current request's timestamp are excluded.

Memory survives process restarts because it comes from PostgreSQL. It is bounded
recent context, not unlimited knowledge of every past message. Concurrent requests
may run before an earlier answer is saved; wait for an answer before asking a
follow-up that depends on it. Raw user messages/results remain stored separately;
context is assembled for computation rather than copied into each task input.

## Documents

Limits are **5 MiB**, **100 PDF pages**, **60,000 extracted characters**, and
**10 seconds** for PDF parsing. The parser runs in a disposable subprocess; binary
files are not stored in the database or broker. The task stores the Telegram file
descriptor, so the worker needs `ASSISTANT_TELEGRAM_BOT_TOKEN` to download it.
The extracted text is sent to the configured AI provider for summarization.

TXT/Markdown must be UTF-8. Encrypted, malformed, empty, scan-only or oversized
documents receive an explanation without an AI call. There is no OCR, image/table
understanding or DOCX support. Only extractable PDF text is summarized. Over-limit
documents are rejected rather than silently shortened. Telegram/network failures
use the existing worker retry policy. A rejected document explanation settles the
task as completed processing; it is not a generated summary.

## BBC news

`/news <topic>` searches BBC, retrieves five distinct readable articles and
summarizes each in Vietnamese. Titles, original links and excerpt disclosures are
added independently of the AI response. Common Vietnamese categories and
`trí tuệ nhân tạo` map to English queries; other keywords are searched as supplied.
BBC search ranks the results; selection is not random and is not guaranteed to
contain the latest five publications.

Discovery is bounded to three search pages and 25 candidate URLs, with RSS as a
fallback. Reads allow only BBC HTTPS hosts, validate redirects, cap responses at
2 MiB and each request at eight seconds. An article above 6,000 characters is an
explicitly labelled excerpt. RSS descriptions alone are never treated as article
bodies. If fewer than five suitable readable articles are found, the bot reports
the shortfall and does not generate a five-article report from invented sources.

One successful news attempt invokes AI once per article (five calls, at most three
concurrently). The configured output-token budget is divided across them. Worker
retries may repeat those calls after uncertain outcomes. For longer reports raise
`ASSISTANT_MAX_OUTPUT_TOKENS`; keep timeout shorter than the processing lease.

## Upgrade and verification

Stop older polling/worker/notifier/dispatcher processes before enabling NEWS.
The additive migration widens the task-kind constraint and topology adds
`task.news.v1`; old ASK/SUMMARIZE v1 message fields/routes remain valid. Mixed old
workers cannot parse NEWS and must not consume the same task queue.

```powershell
uv sync --locked
uv run alembic upgrade head
uv run python -m ai_task_assistant.entrypoints.bot
```

The gateway refreshes the Telegram command menu on startup. The dashboard supports
the NEWS filter and shows file names for document task inputs. A downgrade to the
old task-kind constraint fails while NEWS rows exist; it never deletes task data.

```powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest -m "not integration"
uv run pytest tests/integration tests/e2e/test_durable_bot_workflow.py --run-integration
```

Offline tests cover memory isolation/budgets, document bounds/parsing, BBC discovery
and forced source links. Real SQL/RabbitMQ workflow tests use fake external
providers and assert results/chunks commit before acknowledgement. A public
read-only BBC probe retrieved five actual article bodies; this does not establish
live AI summary quality. Confirm the three user flows in Telegram for handoff.

After deployment on 21 November 2026, a user-submitted real PDF completed in one
attempt with its saved summary and both Telegram notification deliveries recorded.
Ordinary chat also completed/delivered. Live NEWS and semantic memory acceptance
remain pending; the five-source BBC network check and automated tests are separate
evidence.

References: [Telegram getFile](https://core.telegram.org/bots/api#getfile),
[pypdf extraction](https://pypdf.readthedocs.io/en/stable/user/extract-text.html),
[BBC feeds](https://support.bbc.co.uk/platform/feeds/NewsFeeds.htm).
