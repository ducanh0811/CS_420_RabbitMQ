"""Composition for real gateway, execution, and independent reply delivery."""

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import uuid4

import httpx

from ai_task_assistant.adapters.inbound.telegram.gateway import TelegramGateway
from ai_task_assistant.adapters.inbound.telegram.polling import TelegramPolling
from ai_task_assistant.adapters.outbound.documents.telegram import TelegramDocumentSource
from ai_task_assistant.adapters.outbound.llm.fake import FakeLanguageModel
from ai_task_assistant.adapters.outbound.llm.http import (
    GeminiLanguageModel,
    OpenAICompatibleLanguageModel,
)
from ai_task_assistant.adapters.outbound.news.bbc import BbcNewsSource
from ai_task_assistant.adapters.outbound.rabbitmq.connection import RabbitBroker
from ai_task_assistant.adapters.outbound.rabbitmq.consumer import RabbitConsumer
from ai_task_assistant.adapters.outbound.telegram.chunking import split_text
from ai_task_assistant.adapters.outbound.telegram.client import TelegramClient
from ai_task_assistant.application.notifications.deliver import DeliverNotification
from ai_task_assistant.application.policies.retry import RetryPolicy
from ai_task_assistant.application.tasks.execute import ExecuteTask
from ai_task_assistant.application.tasks.submit import SubmitTask, utcnow
from ai_task_assistant.bootstrap.platform import build_database, shutdown_event
from ai_task_assistant.bootstrap.settings import Settings
from ai_task_assistant.contracts.messages import NotificationMessage, TaskMessage
from ai_task_assistant.features.ask.handler import AskHandler
from ai_task_assistant.features.news.handler import NewsHandler
from ai_task_assistant.features.order.handler import OrderHandler
from ai_task_assistant.features.payment.handler import PaymentHandler
from ai_task_assistant.features.registry import FeatureRegistry
from ai_task_assistant.features.summarize.handler import SummarizeHandler
from ai_task_assistant.features.warranty.handler import WarrantyHandler

logger = logging.getLogger(__name__)


def retry_policy(attempts: int) -> RetryPolicy:
    return RetryPolicy(
        max_attempts=attempts, delays=tuple(min(5 * 6**i, 300) for i in range(attempts - 1))
    )


def build_worker(settings, uow_factory, http) -> ExecuteTask:
    if settings.ai_provider == "fake":
        model = FakeLanguageModel()
    elif settings.ai_provider == "gemini":
        model = GeminiLanguageModel(http, settings.ai_api_key.get_secret_value())
    else:
        model = OpenAICompatibleLanguageModel(
            http, settings.ai_api_key.get_secret_value(), settings.ai_base_url
        )
    registry = FeatureRegistry()
    registry.register(AskHandler(model))
    documents = (
        TelegramDocumentSource(TelegramClient(http, settings.telegram_bot_token.get_secret_value()))
        if settings.telegram_bot_token.get_secret_value()
        else None
    )
    registry.register(SummarizeHandler(model, documents=documents))
    registry.register(NewsHandler(model, BbcNewsSource(http)))
    registry.register(OrderHandler())
    registry.register(PaymentHandler())
    registry.register(WarrantyHandler())
    return ExecuteTask(
        uow_factory,
        registry.get,
        retry=retry_policy(settings.max_attempts),
        timeout_seconds=settings.model_timeout_seconds,
        lease_seconds=settings.processing_lease_seconds,
        max_output_tokens=settings.max_output_tokens,
        max_output_chars=settings.max_output_chars,
        lifetime_seconds=settings.task_lifetime_seconds,
    )


def build_gateway(settings, uow_factory, identity) -> TelegramGateway:
    if settings.ai_provider != "fake" and not settings.ai_model.strip():
        raise ValueError("ASSISTANT_AI_MODEL is required before admitting real AI tasks")
    submit = SubmitTask(
        uow_factory,
        model_id=settings.ai_model or "fake-v1",
        max_input_chars=settings.max_input_chars,
        admission_interval_seconds=settings.admission_interval_seconds,
    )
    return TelegramGateway(
        uow_factory,
        bot_id=identity["id"],
        bot_username=identity["username"],
        submit=submit,
        max_input_chars=settings.max_input_chars,
    )


def build_notifier(settings, uow_factory, sender, *, bot_id: int) -> DeliverNotification:
    return DeliverNotification(
        uow_factory,
        sender,
        split_text,
        bot_id=bot_id,
        retry=retry_policy(settings.notification_max_attempts),
        timeout_seconds=settings.telegram_timeout_seconds,
        lease_seconds=settings.notification_lease_seconds,
        global_interval=settings.telegram_global_interval_seconds,
        chat_interval=settings.telegram_chat_interval_seconds,
    )


async def heartbeat(
    uow_factory,
    role: str,
    stop: asyncio.Event,
    *,
    retry_seconds: float = 5,
) -> None:
    instance_id = uuid4()
    while not stop.is_set():
        delay = 15
        try:
            async with uow_factory() as uow:
                await uow.controls.heartbeat(instance_id=instance_id, role=role, now=utcnow())
                await uow.commit()
        except Exception as error:
            logger.warning(
                "heartbeat_dependency_unavailable",
                extra={
                    "event": "heartbeat_dependency_unavailable",
                    "role": role,
                    "error_type": type(error).__name__,
                },
            )
            delay = retry_seconds
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay)
        except TimeoutError:
            pass


@dataclass
class GatewayRuntime:
    gateway: TelegramGateway
    settings: Settings
    database: object
    telegram: TelegramClient

    async def readiness(self) -> bool:
        async with self.database.uow() as uow:
            status = await uow.controls.status(
                now=utcnow(),
                stale_seconds=self.settings.heartbeat_stale_seconds,
            )
        async with RabbitBroker(self.settings.rabbitmq_url.get_secret_value()):
            pass
        return {"dispatcher", "worker", "notifier"}.issubset(status["active_roles"])


@asynccontextmanager
async def gateway_runtime(settings: Settings | None = None):
    settings = settings or Settings()
    settings.validate_role("gateway")
    database = build_database(settings)
    stop = asyncio.Event()
    pulse = None
    try:
        async with httpx.AsyncClient(timeout=settings.telegram_timeout_seconds) as http:
            telegram = TelegramClient(http, settings.telegram_bot_token.get_secret_value())
            identity = await telegram.get_me()
            await telegram.set_commands()
            resources = GatewayRuntime(
                build_gateway(settings, database.uow, identity), settings, database, telegram
            )
            pulse = asyncio.create_task(heartbeat(database.uow, "gateway", stop))
            yield resources
    finally:
        stop.set()
        if pulse is not None:
            pulse.cancel()
            await asyncio.gather(pulse, return_exceptions=True)
        await database.close()


async def run_polling(settings: Settings, *, stop: asyncio.Event | None = None) -> None:
    if settings.telegram_mode != "polling":
        raise ValueError("Polling requires ASSISTANT_TELEGRAM_MODE=polling")
    stop = stop if stop is not None else shutdown_event()
    async with gateway_runtime(settings) as resources:
        if (await resources.telegram.get_webhook_info()).get("url"):
            raise ValueError("An active Telegram webhook must be removed before starting polling")
        logger.info("gateway_started", extra={"event": "gateway_started", "role": "gateway"})
        polling = TelegramPolling(resources.telegram, resources.gateway)
        await until_stopped(polling.run(stop), stop)


async def until_stopped(work, stop: asyncio.Event) -> None:
    running = asyncio.create_task(work)
    stopped = asyncio.create_task(stop.wait())
    try:
        done, _ = await asyncio.wait((running, stopped), return_when=asyncio.FIRST_COMPLETED)
        if running in done:
            await running
    finally:
        running.cancel()
        stopped.cancel()
        await asyncio.gather(running, stopped, return_exceptions=True)


async def run_consumer(
    settings: Settings,
    role: str,
    *,
    stop: asyncio.Event | None = None,
    queue_name: str | None = None,
) -> None:
    settings.validate_role(role)
    stop = stop if stop is not None else shutdown_event()
    database = build_database(settings)
    try:
        async with httpx.AsyncClient(timeout=settings.model_timeout_seconds) as http:
            if role == "worker":
                handler = build_worker(settings, database.uow, http)
                message_type = TaskMessage
                target_queues = (queue_name,) if queue_name else None
            else:
                telegram = TelegramClient(http, settings.telegram_bot_token.get_secret_value())
                identity = await telegram.get_me()
                handler = build_notifier(settings, database.uow, telegram, bot_id=identity["id"])
                message_type = NotificationMessage
                target_queues = (queue_name or "telegram.send.q",)
            while not stop.is_set():
                try:
                    async with RabbitBroker(settings.rabbitmq_url.get_secret_value()) as rabbit:
                        queues = target_queues or rabbit.topology.task_queues
                        logger.info(
                            "consumer_started",
                            extra={"event": "consumer_started", "role": role, "queues": queues},
                        )
                        async with asyncio.TaskGroup() as tasks:
                            tasks.create_task(heartbeat(database.uow, role, stop))
                            for queue in queues:
                                channel = await rabbit.consumer_channel(prefetch=1)
                                tasks.create_task(
                                    RabbitConsumer(
                                        channel,
                                        queue_name=queue,
                                        message_type=message_type,
                                    ).run(handler, stop=stop)
                                )
                except Exception as error:
                    logger.error(
                        "consumer_dependency_unavailable",
                        extra={
                            "event": "consumer_dependency_unavailable",
                            "role": role,
                            "error_type": type(error).__name__,
                        },
                    )
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=5)
                    except TimeoutError:
                        pass
    finally:
        await database.close()
