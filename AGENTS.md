# Repository working agreement

Read `README.md`, `CONTRIBUTING.md`, and `docs/development-contracts.md` before changing code.
Use the ownership split in `docs/team-task-distribution.md`; one editor per shared file per PR.

- Python 3.12, src layout, `uv sync --locked`; commit dependency metadata and lock together.
- Domain imports only stdlib and domain. Application owns interfaces and use cases;
  no application imports of adapters, concrete features, or bootstrap.
- Feature handlers use the AI port. Bootstrap wires concrete implementations.
- Preserve v1 message compatibility; coordinate ports/schema/migration changes.
- Never commit secrets, `.env`, virtual environments, or generated caches.
- Unit tests must run offline without PostgreSQL, RabbitMQ, Telegram, or paid AI.
- Run `uv run ruff check .`, `uv run ruff format --check .`, and
  `uv run pytest -m "not integration"`. Use `--run-integration` for real service checks.
- The current base does not implement durable task admission/processing/delivery.
  Do not claim fake demonstrations prove database transactions or crash recovery.
- A broker delivery is acknowledged only after its durable next state commits.
  Keep task computation and notification delivery independent.
