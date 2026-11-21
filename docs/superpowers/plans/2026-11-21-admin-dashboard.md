# Local admin dashboard implementation plan

**Goal:** A usable local frontend for all users' stored conversations and live
RabbitMQ/database workflow, verified and pushed to dev-lda.

**Architecture:** Same-origin FastAPI serves buildless HTML/CSS/JS and read-only
APIs. PostgreSQL owns history/recorded transitions; RabbitMQ Management API supplies
queue statistics without consuming messages. One bounded sampler shares snapshots
with all viewers via SSE every two seconds. Existing bot roles run independently.

**Scope:** All users/chats, stored task input/results. Historic unsupported Telegram
messages were not saved and cannot be reconstructed. No sends, destructive controls,
AI calls, schema changes, or dependency changes. Loopback hosts/origins only.

## Tasks and ownership

- [x] SQL read model and integration tests: one editor owns new
  `adapters/outbound/postgres/dashboard.py` and its tests. Bounded search, filters,
  pagination, details, role health, recorded attempts/publication events.
- [x] Frontend implementation: one editor owns `adapters/inbound/dashboard/static/`. Responsive
  two-tab UI, history/search/filter, real workflow graph/counters/roles, task
  inspector, event feed and loading/empty/disconnected states. Safe text rendering.
- [x] API/runtime: primary editor owns monitoring ports/service, management API
  reader, dashboard entrypoint/composition, offline tests and documentation.
- [x] Run offline lint/format/tests and real SQL/broker tests; launch locally and
  obtain manual acceptance of both tabs. Review and fix source-review findings.
- [x] Commit and push the verified achievement to dev-lda: `adbb1bb`.

## Verification record

- Ruff lint and format passed; 263 offline Python tests passed.
- Full real-service suite: 26 passed, 2 explicit service-outage tests skipped.
- Live HTTP smoke: static assets valid UTF-8, history and six task details returned
  successfully; two SSE snapshots advanced in time with both sources available.
  Three real queues and four healthy process roles were observed.
- Wheel built successfully with packaged frontend assets. No dependency/schema changes.
- Source review found stale instance counts and stale older history rows; both fixed.
  Node tests verify refresh of loaded older pages including settled results/delivery.
- The project owner confirmed both tabs work on 21 November 2026 after being asked
  to open history/task details and check workflow queues/connection status.
- Automated browser visual verification was unavailable. Computer Use stopped
  because it could not confidently establish Chrome's URL for policy enforcement.
  This has not been replaced by another browser automation route.
  Mobile-width visual acceptance is not recorded.

## Follow-up: inactive frontend

The user subsequently reported empty history and inactive workflow navigation.
Live requests showed history API data available but `app.js` returned `text/plain`
because of the host MIME association. Explicit dashboard asset content types now
override host defaults. Three regression cases fail before the fix and pass after
it; the full offline suite now has 266 passing tests. The earlier API/module smoke
check only verified the MIME of `history.mjs`, missing the entry module `app.js`.

## API contract

`GET /api/dashboard/conversations?q=&status=&kind=&limit=50&offset=0`
returns `{items,total}`. Items: string user_id/chat_id, task_count, latest_at,
latest_kind, latest_status, preview.

`GET /api/dashboard/conversations/{user_id}/{chat_id}?limit=50&offset=0`
returns `{items,total}`. Newest page, returned chronologically. Task fields: id,
string user_id/chat_id, kind,status,input_text,result_text,error_code,created_at,
model_id,attempt_count,dispatch_generation,notifications. Notification fields:
id,ordinal,status,attempt_count,sent_chunks,total_chunks.

`GET /api/dashboard/tasks/{uuid}` returns `{task,attempts,outbox,timeline}` or 404.
Timeline: id,type,at,label,status,task_id; no invented send timestamps. Outbox
excludes payloads. Attempts expose started_at,finished_at,attempt_number,outcome.

`GET /api/dashboard/snapshot` and SSE `GET /api/dashboard/events` (event `snapshot`)
return `{observed_at,database,rabbitmq}`. Database: available,error,tasks and
notifications counts by status,pending_outbox,totals (tasks,conversations,completed,
failed),roles (role,instances,last_seen,healthy),recent_tasks,events. Recent tasks:
id,string user_id/chat_id,kind,status,created_at,attempt_count,delivery_status.
Events use timeline fields. Rabbitmq: available,error,queues; queue fields:
name,ready,unacked,consumers,publish_rate,deliver_rate,ack_rate,state. Failed sources
have unknown/null values, not fabricated zero counters. SSE excludes input/results.

## Validation focus

Historical versus actual events; bigint strings; join duplication; newest-page
ordering; escaped search; query bounds; partial dependency failures; read-only
broker access; timestamps/replay ordering; SSE disconnect cleanup; safe rendering;
local-only access; static files included in package. User authorized hands-on work.
