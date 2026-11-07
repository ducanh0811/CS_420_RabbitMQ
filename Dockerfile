FROM ghcr.io/astral-sh/uv:0.11.18 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /uvx /bin/
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
COPY migrations ./migrations
COPY infra ./infra
COPY alembic.ini ./alembic.ini
RUN uv sync --locked --no-dev
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "ai_task_assistant.entrypoints.web:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
