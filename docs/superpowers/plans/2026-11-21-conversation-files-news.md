# Conversation, files and BBC news implementation plan

> **For agentic workers:** Use superpowers:executing-plans and TDD. Independent
> document and news adapters may use superpowers:dispatching-parallel-agents;
> one editor per file. One whole-change review before handoff.

**Goal:** Ordinary chat with persisted memory, attached TXT/MD/PDF summaries,
and five sourced BBC article summaries for a chosen topic.

**Architecture:** Extend existing durable task processing. Application ports isolate
file/news providers; bootstrap wires HTTP/parsers. Keep binary data out of messages.

**Tech Stack:** Python 3.12, PostgreSQL, RabbitMQ, httpx, pypdf, existing AI port.

**Spec:** ../specs/2026-11-21-conversation-files-news-design.md (user approved).

## Global constraints

Preserve old v1 message fields and routing. Private chat and user+chat ownership.
Offline tests need no services or paid AI. Commit dependency metadata/lock together.
Push verified achievements to dev-lda. Do not edit old migrations or commit secrets.

## Review focus

- Memory must exclude other users/chats, pending/failed and future requests.
- File descriptors must not let arbitrary text invoke authenticated downloads.
- Oversized/scan-only/encrypted PDFs must explain rather than silently truncate.
- News must link five actual readable BBC articles and report shortfalls honestly.
- New task kind must migrate, route and display without breaking old messages.

## Task 1: ordinary chat and bounded persisted memory (primary editor)

Files: commands.py, gateway.py, application/tasks/conversation.py, execute.py,
features/ask/handler.py; tests/unit/test_conversation.py and test_gateway.py.
Interface: `conversation_prompt(task: Task, history: list[Task], *, max_chars=8000,
max_turns=6) -> str`; worker reads owned history only for ASK and supplies context
to existing handler. Persist raw input, not duplicated prompts.

- [x] Write/run RED: ordinary input creates one deduplicated ASK; completed earlier
  owned turns reach model; foreign/future/summary/failed rows do not; budget bounded.
- [x] Implement parser and worker memory using existing history seam, scoped by
  user+chat. Bounded most-recent completed ASK turns survive process reconstruction.
- [x] Run focused tests and required full offline checks; update help, commit/push.

## Task 2: file provider and handler (independent document editor)

Files: new application/ports/documents.py, adapters/outbound/documents/*,
adapters/outbound/telegram/client.py, features/summarize/handler.py,
tests/unit/test_documents.py. Primary editor owns dependencies and gateway wiring.
Interfaces: `DocumentSource.read(*, file_id: str, filename: str) -> str` async;
`DocumentRequest` immutable descriptor with encode/decode. Task prompt_version
`file-v1` selects descriptor parsing; old `v1` remains text summary. SummarizeHandler
accepts optional documents port. TelegramClient.download_file(file_id, *, max_bytes)
returns bytes with streamed cap, validated getFile path, no implicit retries.

- [x] RED tests: bounded UTF-8 TXT/MD and valid PDF, corrupt/encrypted/scan-only/large
  rejection; streamed download cap/path handling; old text summaries unchanged.
- [x] Implement 5 MiB download, 100 pages, 60000 extracted chars, parser subprocess
  with deadline; useful user-facing document rejection without private details.
- [x] Verify focused offline tests. Primary wires optional per-task prompt_version
  in SubmitTask, document caption/reply intake (no network in gateway), worker port,
  .env/settings only where needed; test duplicate update does not duplicate work.
- [x] Full offline checks; commit/push dependency and feature achievement together.

## Task 3: BBC source and NEWS task (independent news editor + primary contracts)

Files: new application/ports/news.py, adapters/outbound/news/*,
features/news/*, tests/unit/test_news.py (news editor). Primary owns TaskKind,
topology, SQL model/new migration, registry/bootstrap, dashboard and routing tests.
Interfaces: frozen `NewsArticle(title,url,text)` and async
`NewsSource.articles(topic: str, *, limit: int=5) -> list[NewsArticle]`;
`NewsHandler(model, source)` implements NEWS v1. Fetch search pages then RSS fallback,
allowlist BBC hosts/paths/redirects; bounded HTTP reads and article text.

- [x] RED tests: source deduplicates actual article links, excludes video/navigation,
  keyword/category aliases, bounded source failures/shortfalls and forced source links.
- [x] Implement source with real BBC search HTML (public probe worked), article HTML
  extraction, sensible Vietnamese aliases; only source article data enters summary.
- [x] Primary RED tests then adds NEWS, `task.news.v1`, widening task-kind migration,
  `/news` admission, registry/dashboard filter. Old v1 ASK/SUMMARIZE remain valid.
- [x] Run focused + full offline tests, migration/service tests, public BBC read-only
  probe with real five article texts; commit/push verified achievement.

## Task 4: runtime and handoff (primary editor)

- [x] Add real SQL/broker workflow cases using fake AI/Telegram/file/news ports.
- [x] Review entire change against spec; reproduce/fix important findings with TDD.
- [x] Run Ruff, format, all offline tests and gated integrations; build package.
- [x] Stop only identified old bot processes, apply new migration and start new bot
  roles. Keep unrelated services and dashboard intact; verify readiness/heartbeat.
- [x] Update command usage, memory/size/concurrency limits and self-test guide.
  Commit/push handoff. Ask user to try natural chat, attached file and `/news`.

## Execution ledger

Approved 21 November 2026. BASE fd56a69. Current branch feat/memory_agents.
Ruling: approval of design authorizes its concrete implementation plan; do not ask
for another approval of the same scope. Retain current branch, push HEAD:dev-lda.

Implementation evidence: 332 offline Python tests pass, Ruff lint/format pass,
two frontend Node tests pass, and 32 real-service tests pass with two explicit
service-outage cases skipped. The real-service cases include all five command
variants and stored memory ownership/future-turn exclusion. A root read-only BBC
probe independently retrieved five real article bodies for the Vietnamese AI topic.
Wheel build succeeded. No paid AI or test Telegram sends were made.

Whole-change review found one important issue: failed NEWS attempts left sibling
AI calls running. Regression test reproduced it RED; explicit cancel-and-await
cleanup fixed it GREEN with the whole offline suite passing. No other concrete
blocking findings were reported. Runtime upgrade and manual Telegram acceptance
remain to be recorded below.


Runtime evidence: implementation commit `2586fcb` was pushed to dev-lda.
The idle old bot was stopped, `uv sync --locked` passed, migration
`6c3c2a1d8e90` was applied, and updated bot/dashboard processes were started.
Read-back verified the migration revision, Telegram menu (news/summarize), NEWS
broker binding, healthy four-role heartbeats, dashboard NEWS filter and JavaScript
MIME types. The user has been asked to exercise the three Telegram flows.

- [ ] Record the user's live Telegram acceptance for natural chat memory, file
  summary and five-article NEWS. Automated checks do not claim live AI quality.

Live observation: the user submitted a real PDF through Telegram after deployment.
Its `summarize` / `file-v1` task completed in one attempt with a saved 1,266-character
result; both accepted and final notifications are recorded delivered. Ordinary ASK
tasks also completed and delivered after deployment. No live NEWS task has arrived
yet, and semantic memory acceptance has not been confirmed by the user.
