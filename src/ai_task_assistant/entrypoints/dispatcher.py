"""Run Member A's dispatcher and reconciliation process; no AI calls are made."""

import argparse
import asyncio
import logging
from dataclasses import asdict
from uuid import uuid4

from ai_task_assistant.adapters.outbound.rabbitmq.connection import RabbitBroker
from ai_task_assistant.application.outbox.dispatcher import Dispatcher, utcnow
from ai_task_assistant.application.outbox.recovery import LeaseRecovery
from ai_task_assistant.bootstrap.logging import configure_logging
from ai_task_assistant.bootstrap.platform import build_database, shutdown_event
from ai_task_assistant.bootstrap.settings import PlatformSettings

logger = logging.getLogger(__name__)


async def run(
    settings: PlatformSettings, *, once: bool = False, stop: asyncio.Event | None = None
) -> None:
    stop = stop if stop is not None else shutdown_event()
    database = build_database(settings)
    instance_id = uuid4()
    try:
        while not stop.is_set():
            try:
                async with RabbitBroker(settings.rabbitmq_url.get_secret_value()) as rabbit:
                    rabbit.publisher.timeout = settings.publish_timeout_seconds
                    dispatcher = Dispatcher(
                        database.uow,
                        rabbit.publisher,
                        lease_seconds=settings.outbox_lease_seconds,
                        batch_size=settings.dispatcher_batch_size,
                    )
                    recovery = LeaseRecovery(
                        database.uow,
                        max_attempts=settings.max_attempts,
                        retry_seconds=settings.recovery_retry_seconds,
                        batch_size=settings.recovery_batch_size,
                    )
                    while not stop.is_set():
                        async with database.uow() as uow:
                            await uow.controls.heartbeat(
                                instance_id=instance_id, role="dispatcher", now=utcnow()
                            )
                            await uow.commit()
                        recovered = await recovery.recover_once()
                        dispatched = await dispatcher.dispatch_once()
                        logger.info(
                            "dispatcher_cycle",
                            extra={
                                "event": "dispatcher_cycle",
                                "role": "dispatcher",
                                **asdict(dispatched),
                                **asdict(recovered),
                            },
                        )
                        if once:
                            return
                        try:
                            await asyncio.wait_for(
                                stop.wait(), timeout=settings.dispatcher_poll_seconds
                            )
                        except TimeoutError:
                            pass
            except Exception as error:
                if once:
                    raise
                logger.error(
                    "dispatcher_dependency_unavailable",
                    extra={
                        "event": "dispatcher_dependency_unavailable",
                        "role": "dispatcher",
                        "error_type": type(error).__name__,
                    },
                )
                try:
                    await asyncio.wait_for(stop.wait(), timeout=5)
                except TimeoutError:
                    pass
    finally:
        await database.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--once", action="store_true", help="Run one recovery/dispatch cycle and exit"
    )
    args = parser.parse_args()
    configure_logging()
    try:
        asyncio.run(run(PlatformSettings(), once=args.once))
    except KeyboardInterrupt:
        pass
    except Exception as error:
        logger.error(
            "dispatcher_start_failed",
            extra={"event": "dispatcher_start_failed", "error_type": type(error).__name__},
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
