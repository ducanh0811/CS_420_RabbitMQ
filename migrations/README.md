# PostgreSQL schema history

The initial revision is 313615b784fa. It creates tasks, processed_updates, task_attempts, notifications, notification_chunks, outbox, role_heartbeats, and rate_gates. SQL models live in src/ai_task_assistant/adapters/outbound/postgres/models.py.

~~~sh
uv run alembic upgrade head
uv run alembic current
uv run alembic check
~~~

The migration runner uses the platform database URL from .env and does not require AI/Telegram credentials. It supports an injected SQLAlchemy connection for isolated integration schemas. No URL or password is embedded in alembic.ini.

Member A creates revisions serially after reviewing port/model changes with Member B. Never change the semantics of an applied revision; add a new revision instead. Run upgrade and downgrade checks only in an isolated test schema when validating a migration round trip. Do not downgrade a populated application database as an ordinary restart step.

The integration fixture applies the real Alembic revision in a fresh test_platform UUID schema and drops only that schema during cleanup. These checks establish SQL persistence and race behavior independently of the in-memory demonstration.

See [platform operations](../docs/member-a-operations.md) and [shared contracts](../docs/member-a-platform-contracts.md).
