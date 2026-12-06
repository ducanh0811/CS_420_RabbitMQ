"""Start the bot locally, or one independently runnable runtime role."""

import argparse
import asyncio
import logging
import sys

from ai_task_assistant.bootstrap.bot import run_consumer, run_polling
from ai_task_assistant.bootstrap.logging import configure_logging
from ai_task_assistant.bootstrap.platform import shutdown_event
from ai_task_assistant.bootstrap.settings import Settings
from ai_task_assistant.entrypoints.dispatcher import run as run_dispatcher


async def run(
    settings: Settings,
    *,
    role: str = "all",
    stop: asyncio.Event | None = None,
    queue_name: str | None = None,
):
    stop = stop if stop is not None else shutdown_event()
    if role == "all":
        settings.validate_role("worker")
        settings.validate_role("gateway")
        settings.validate_role("notifier")
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(run_dispatcher(settings, stop=stop))
            tasks.create_task(run_consumer(settings, "worker", stop=stop, queue_name=queue_name))
            tasks.create_task(run_consumer(settings, "notifier", stop=stop))
            tasks.create_task(run_polling(settings, stop=stop))
    elif role == "polling":
        await run_polling(settings, stop=stop)
    elif role == "dispatcher":
        await run_dispatcher(settings, stop=stop)
    else:
        await run_consumer(settings, role, stop=stop, queue_name=queue_name)


def main(default_role: str = "all") -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--role",
        choices=("all", "polling", "worker", "notifier", "dispatcher"),
        default=default_role,
    )
    parser.add_argument(
        "--queue",
        default=None,
        help="Optional single RabbitMQ queue for worker scaling (e.g. service.order.q)",
    )
    args = parser.parse_args()
    configure_logging()
    try:
        settings = Settings()
        required = ("worker", "gateway", "notifier") if args.role == "all" else (args.role,)
        for selected in required:
            settings.validate_role(selected)
        if args.role in {"all", "polling"} and settings.telegram_mode != "polling":
            raise ValueError("Local polling requires ASSISTANT_TELEGRAM_MODE=polling")
    except ValueError as error:
        # Only local configuration validation runs in this block. Pydantic hides
        # input values; role validators emit fixed descriptions without credentials.
        print(f"Invalid configuration: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    try:
        asyncio.run(run(settings, role=args.role, queue_name=args.queue))
    except KeyboardInterrupt:
        pass
    except Exception as error:
        logging.getLogger(__name__).error(
            "bot_start_failed",
            extra={
                "event": "bot_start_failed",
                "error_type": type(error).__name__,
            },
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
