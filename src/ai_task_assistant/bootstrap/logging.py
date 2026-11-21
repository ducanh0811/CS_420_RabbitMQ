"""Structured operational events; never serialize prompts, URLs, or credentials."""

import json
import logging
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "event": getattr(record, "event", "runtime_event"),
            "logger": record.name,
        }
        for key in (
            "role",
            "message_id",
            "task_id",
            "error_type",
            "published",
            "failed",
            "stale",
            "tasks_retried",
            "tasks_failed",
            "notifications_retried",
            "notifications_failed",
        ):
            if hasattr(record, key):
                data[key] = getattr(record, key)
        return json.dumps(data, default=str)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.getLogger().handlers = [handler]
    logging.getLogger().setLevel(logging.INFO)
    for name in ("aio_pika", "aiormq", "sqlalchemy.engine", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.CRITICAL)
