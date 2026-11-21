"""Send saved chunks outside transactions and persist every known successful ID."""

import asyncio
import random
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from uuid import uuid4

from ai_task_assistant.application.policies.retry import RetryPolicy
from ai_task_assistant.application.ports.delivery import DeliveryDecision
from ai_task_assistant.application.ports.platform import UnitOfWorkFactory
from ai_task_assistant.application.ports.transport import TelegramSender
from ai_task_assistant.application.tasks.submit import utcnow
from ai_task_assistant.contracts.messages import BrokerMessage, NotificationMessage
from ai_task_assistant.domain.errors import (
    InvalidTransition,
    PermanentProviderError,
    StaleLease,
    TransientProviderError,
)
from ai_task_assistant.domain.notifications import Notification, NotificationStatus


class DeliverNotification:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        sender: TelegramSender,
        split: Callable[[str], list[str]],
        *,
        bot_id: int = 1,
        clock: Callable[[], datetime] = utcnow,
        retry: RetryPolicy | None = None,
        timeout_seconds: float = 20,
        lease_seconds: int = 90,
        global_interval: float = 0.04,
        chat_interval: float = 1,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        if not 0 < timeout_seconds < lease_seconds or min(global_interval, chat_interval) <= 0:
            raise ValueError("Invalid delivery timeout/lease/rate limits")
        self.uow_factory, self.sender, self.split = uow_factory, sender, split
        self.bot_id, self.clock, self.retry = bot_id, clock, retry or RetryPolicy()
        self.timeout, self.lease = timeout_seconds, lease_seconds
        self.global_interval, self.chat_interval = global_interval, chat_interval
        self.sleep, self.jitter = sleep, jitter

    async def __call__(self, message: BrokerMessage) -> DeliveryDecision:
        if not isinstance(message, NotificationMessage):
            return DeliveryDecision.RETRY_LATER
        now = self.clock()
        async with self.uow_factory() as uow:
            current = await uow.notifications.get(message.notification_id)
            if current is None:
                return DeliveryDecision.RETRY_LATER
            if current.status in (NotificationStatus.DELIVERED, NotificationStatus.FAILED):
                return DeliveryDecision.COMMITTED
            if current.dispatch_generation > message.dispatch_generation:
                return DeliveryDecision.COMMITTED
            if current.dispatch_generation != message.dispatch_generation:
                return DeliveryDecision.RETRY_LATER
            if current.status == NotificationStatus.SENDING:
                return (
                    DeliveryDecision.COMMITTED
                    if current.lease_until > now
                    else DeliveryDecision.RETRY_LATER
                )
            claimed = await uow.notifications.claim(
                current.id,
                generation=message.dispatch_generation,
                now=now,
                lease_seconds=self.lease,
                max_attempts=self.retry.max_attempts,
            )
            if claimed is None:
                # Ordering or due-time gates do not consume an attempt.
                return DeliveryDecision.RETRY_LATER
            chunks = await uow.notifications.chunks(claimed.id)
            if not chunks:
                await uow.notifications.prepare_chunks(
                    claimed.id,
                    self.split(claimed.text),
                    token=claimed.lease_token,
                    now=now,
                )
                chunks = await uow.notifications.chunks(claimed.id)
            await uow.commit()
        error = None
        try:
            for chunk in chunks:
                if chunk.telegram_message_id is not None:
                    continue
                await self._rate(claimed)
                async with asyncio.timeout(self.timeout):
                    sent_id = await self.sender.send_text(chat_id=claimed.chat_id, text=chunk.text)
                async with self.uow_factory() as uow:
                    await uow.notifications.record_chunk(
                        claimed.id,
                        chunk.chunk_index,
                        telegram_message_id=sent_id,
                        token=claimed.lease_token,
                        now=self.clock(),
                    )
                    await uow.commit()
        except TimeoutError:
            error = TransientProviderError("telegram_timeout")
        except StaleLease:
            return DeliveryDecision.RETRY_LATER
        except (TransientProviderError, PermanentProviderError) as caught:
            error = caught
        try:
            await self._finish(claimed, error)
        except StaleLease:
            return DeliveryDecision.RETRY_LATER
        return DeliveryDecision.COMMITTED

    async def _rate(self, notification: Notification) -> None:
        while True:
            now = self.clock()
            if now + timedelta(seconds=self.timeout) >= notification.lease_until:
                raise TransientProviderError("send_lease_window_exhausted")
            async with self.uow_factory() as uow:
                ready = await uow.controls.acquire_rate(
                    {
                        f"telegram:{self.bot_id}:global": self.global_interval,
                        f"telegram:{self.bot_id}:chat:{notification.chat_id}": self.chat_interval,
                    },
                    now=now,
                )
                if ready <= now:
                    await uow.commit()
                    return
            if ready + timedelta(seconds=self.timeout) >= notification.lease_until:
                raise TransientProviderError(
                    "send_rate_wait", retry_after=(ready - now).total_seconds()
                )
            await self.sleep((ready - now).total_seconds())

    async def _finish(self, notification: Notification, error: Exception | None) -> None:
        now, token = self.clock(), notification.lease_token
        retry = self.retry.for_budget(notification.attempt_limit or self.retry.max_attempts)
        delay = (
            retry.delay_for(error=error, attempt_count=notification.attempt_count)
            if error
            else None
        )
        due = None
        if delay is not None:
            due = now + timedelta(
                seconds=max(
                    delay + self.jitter(),
                    getattr(error, "retry_after", None) or 0,
                )
            )
        async with self.uow_factory() as uow:
            if due is not None:
                saved = notification.schedule_retry(
                    token=token, now=now, max_attempts=retry.max_attempts
                )
                try:
                    await uow.notifications.save_claimed(
                        saved, token=token, now=now, available_at=due
                    )
                except StaleLease:
                    raise
                except InvalidTransition:
                    await uow.rollback()
                    due = None
                else:
                    await uow.outbox.add(
                        NotificationMessage(
                            message_id=uuid4(),
                            correlation_id=notification.task_id or notification.id,
                            created_at=now,
                            notification_id=notification.id,
                            dispatch_generation=saved.dispatch_generation,
                        ),
                        available_at=due,
                    )
            if due is None:
                saved = (
                    notification.deliver(token=token, now=now)
                    if error is None
                    else notification.fail(token=token, now=now)
                )
                await uow.notifications.save_claimed(saved, token=token, now=now)
            await uow.commit()
