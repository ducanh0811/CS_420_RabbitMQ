# Member A: database schema history

Alembic is installed; no schema or migration has been implemented yet.
Create the initial migration alongside SQLAlchemy models and durable repositories.
Follow `docs/system-design.md` for processed updates, tasks, attempts,
notifications, chunks, outbox, uniqueness constraints, and fencing conditions.

Only Member A creates migration revisions. Member B requests fields through a PR
or issue; this avoids competing Alembic heads. Never edit an applied revision.
