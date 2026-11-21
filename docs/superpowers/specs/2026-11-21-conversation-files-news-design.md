# Conversation memory, file summaries and BBC news

The user wants ordinary private-chat text without `/ask`, memory in that
conversation, `/summarize` for attached TXT/Markdown or textual PDF, and
`/news <topic>` for summaries of five BBC News articles. Continue verified pushes
to dev-lda and preserve durable admission, retries and independent reply delivery.

## Approach

Extend the existing asynchronous pipeline. Synchronous file/news/AI work in polling
would delay intake and bypass saved task/retry behavior. External vector memory
would add infrastructure unnecessary for bounded recent conversation history.

## Proposed behavior

- Ordinary text becomes ASK; `/ask` stays compatible. Unknown slash commands still
  explain usage. Existing private-chat and ownership checks remain enforced.
- Memory uses persisted completed ASK turns, scoped by both user and chat, before
  the current task and within a fixed prompt budget. Exclude news/summaries,
  failed/pending tasks and future turns. Restart retains history. Concurrent requests
  can only use turns already completed; no claim of sequential conversation ordering.
- `/summarize` in a document caption, or replying `/summarize` to a document,
  admits a validated file descriptor. Worker downloads via Telegram getFile, then
  extracts bounded text and summarizes. Reject unsupported, oversized, empty,
  encrypted or scan-only files with a useful explanation. No OCR/DOCX.
  Preserve old text-summary tasks and inline `/summarize <text>` compatibility.
- `/news <topic>` becomes an additive NEWS task kind. Discover real BBC news URLs
  using BBC search, with RSS fallback. Deduplicate, read five matching articles,
  extract article text and summarize each. Include source titles and links
  independently of model output. If fewer than five articles can be read, explain
  the shortfall; never invent sources or substitute unrelated news.
- Default news summaries to Vietnamese. Support common Vietnamese category aliases;
  arbitrary keywords are searched as provided.
- Preserve old v1 envelopes/routing; add `task.news.v1` and a new Alembic revision
  widening task kind. Update feature registration and dashboard filtering.
  Stop older bot roles before applying migration/restarting new intake.
- Proposed limits: 5 MB file download, 100 PDF pages, bounded parsing time,
  extracted text/context and per-article reads. Document the final limits.
  Never silently truncate a file while claiming a complete summary.
  Add a PDF parser with pyproject and lock updated together.

## Acceptance and handoff

Test first: text admission/deduplication; memory ownership/budget/restart;
caption/reply file intake; bounded download/parsing and scan errors; offline BBC
search/extraction/deduplication/shortfall/source links; routing/migration replay;
real SQL/broker workflows with fake external AI/Telegram. Run Ruff/format/offline
and gated integrations. Use read-only BBC probes for network feasibility. Update
help/operations and push each verified achievement. User can confirm manual smoke.
