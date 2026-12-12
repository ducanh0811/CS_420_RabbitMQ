"""Claim, compute outside SQL, and fence an atomic task outcome before broker ack."""

import asyncio
import random
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import uuid4

from ai_task_assistant.application.policies.retry import RetryPolicy
from ai_task_assistant.application.ports.ai import ExecutionConfig, FeatureHandler
from ai_task_assistant.application.ports.delivery import DeliveryDecision
from ai_task_assistant.application.ports.platform import UnitOfWorkFactory
from ai_task_assistant.application.tasks.conversation import conversation_prompt
from ai_task_assistant.application.tasks.submit import utcnow
from ai_task_assistant.contracts.messages import (
    BrokerMessage,
    FailureMessage,
    NotificationMessage,
    TaskMessage,
)
from ai_task_assistant.domain.commerce import OrderPayload
from ai_task_assistant.domain.errors import (
    InvalidTransition,
    PermanentProviderError,
    StaleLease,
    TransientProviderError,
)
from ai_task_assistant.domain.notifications import Notification
from ai_task_assistant.domain.tasks import Task, TaskKind, TaskStatus


class ExecuteTask:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        resolve: Callable[[TaskKind], FeatureHandler],
        *,
        clock: Callable[[], datetime] = utcnow,
        retry: RetryPolicy | None = None,
        timeout_seconds: float = 60,
        lease_seconds: int = 90,
        max_output_tokens: int = 512,
        max_output_chars: int = 16000,
        lifetime_seconds: int = 3600,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        if (
            not 0 < timeout_seconds < lease_seconds
            or min(
                max_output_tokens,
                max_output_chars,
                lifetime_seconds,
            )
            <= 0
        ):
            raise ValueError("Invalid execution limits or timeout/lease bounds")
        self.uow_factory, self.resolve, self.clock = uow_factory, resolve, clock
        self.retry, self.timeout, self.lease = (
            retry or RetryPolicy(),
            timeout_seconds,
            lease_seconds,
        )
        self.output_tokens, self.output_chars = max_output_tokens, max_output_chars
        self.lifetime, self.jitter = lifetime_seconds, jitter

    async def __call__(self, message: BrokerMessage) -> DeliveryDecision:
        if not isinstance(message, TaskMessage):
            return DeliveryDecision.RETRY_LATER
        now = self.clock()
        async with self.uow_factory() as uow:
            current = await uow.tasks.get(message.task_id)
            if current is None or current.kind != message.task_kind:
                return DeliveryDecision.RETRY_LATER
            if current.status in (TaskStatus.COMPLETED, TaskStatus.FAILED):
                return DeliveryDecision.COMMITTED
            if current.dispatch_generation > message.dispatch_generation:
                return DeliveryDecision.COMMITTED
            if current.dispatch_generation != message.dispatch_generation:
                return DeliveryDecision.RETRY_LATER
            if current.status == TaskStatus.PROCESSING:
                # A committed active lease has an independent reconciliation path.
                return (
                    DeliveryDecision.COMMITTED
                    if current.lease_until > now
                    else DeliveryDecision.RETRY_LATER
                )
            claimed = await uow.tasks.claim(
                current.id,
                generation=message.dispatch_generation,
                now=now,
                lease_seconds=self.lease,
                max_attempts=self.retry.max_attempts,
            )
            if claimed is None:
                return DeliveryDecision.RETRY_LATER
            text = claimed.input_text
            if claimed.kind == TaskKind.ASK:
                history = await uow.tasks.history(
                    user_id=claimed.user_id, chat_id=claimed.chat_id, limit=100
                )
                text = conversation_prompt(claimed, history)
            await uow.commit()
        lease_remaining = (claimed.lease_until - self.clock()).total_seconds() - min(
            1, self.lease * 0.05
        )
        if lease_remaining <= 0:
            return DeliveryDecision.RETRY_LATER
        error: Exception | None = None
        output: str | None = None
        try:
            remaining = self.lifetime - (self.clock() - claimed.created_at).total_seconds()
            if remaining <= 0:
                raise PermanentProviderError("task_lifetime_exceeded")
            if claimed.kind == TaskKind.ORDER:
                text = OrderPayload.decode(text).with_order_id(claimed.id).encode()
            async with asyncio.timeout(min(self.timeout, remaining, lease_remaining)):
                generated = await self.resolve(claimed.kind).handle(
                    text,
                    config=ExecutionConfig(
                        model_id=claimed.model_id,
                        prompt_version=claimed.prompt_version,
                        max_output_tokens=self.output_tokens,
                    ),
                )
            if len(generated.text) > self.output_chars:
                raise PermanentProviderError("output_limit_exceeded")
            output = generated.text
        except TimeoutError:
            error = TransientProviderError("ai_timeout")
        except Exception as caught:
            error = caught
        try:
            await self._finish(claimed, output=output, error=error)
        except StaleLease:
            return DeliveryDecision.RETRY_LATER
        return DeliveryDecision.COMMITTED

    async def _finish(self, task: Task, *, output: str | None, error: Exception | None) -> None:
        now = self.clock()
        retry = self.retry.for_budget(task.attempt_limit or self.retry.max_attempts)
        delay = retry.delay_for(error=error, attempt_count=task.attempt_count) if error else None
        if delay is not None:
            delay = max(delay + self.jitter(), getattr(error, "retry_after", None) or 0)
            due = now + timedelta(seconds=delay)
            if due >= task.created_at + timedelta(seconds=self.lifetime):
                delay = None
        token = task.lease_token
        async with self.uow_factory() as uow:
            if delay is not None:
                retry_task = task.schedule_retry(
                    token=token, now=now, max_attempts=retry.max_attempts
                )
                try:
                    await uow.tasks.save_claimed(retry_task, token=token, now=now, available_at=due)
                except StaleLease:
                    raise
                except InvalidTransition:
                    # Stored attempt limits can be lower after configuration changes.
                    await uow.rollback()
                    delay = None
                else:
                    await uow.outbox.add(
                        TaskMessage(
                            message_id=uuid4(),
                            correlation_id=task.id,
                            created_at=now,
                            task_id=task.id,
                            task_kind=task.kind,
                            dispatch_generation=retry_task.dispatch_generation,
                        ),
                        available_at=due,
                    )
            if delay is None:
                if error is None:
                    saved = task.complete(token=token, now=now, result_text=output or "")
                    text = f"Task {task.id}\n\n{output}"
                else:
                    code = (
                        "ai_transient_exhausted"
                        if isinstance(error, TransientProviderError)
                        else "ai_failed"
                    )
                    saved = task.fail(token=token, now=now, error_code=code)
                    text = f"Task {task.id} failed ({code}). Please submit a new request."
                await uow.tasks.save_claimed(saved, token=token, now=now)
                existing = await uow.notifications.for_task(task.id)
                reply = Notification(
                    id=uuid4(),
                    task_id=task.id,
                    chat_id=task.chat_id,
                    text=text,
                    ordinal=max((n.ordinal for n in existing), default=-1) + 1,
                )
                await uow.notifications.add(reply)
                await uow.outbox.add(
                    NotificationMessage(
                        message_id=uuid4(),
                        correlation_id=task.id,
                        created_at=now,
                        notification_id=reply.id,
                    ),
                    available_at=now,
                )
                if error is not None:
                    await uow.outbox.add(
                        FailureMessage(
                            message_id=uuid4(),
                            correlation_id=task.id,
                            created_at=now,
                            task_id=task.id,
                            error_code=saved.error_code,
                        ),
                        available_at=now,
                    )
            await uow.commit()
