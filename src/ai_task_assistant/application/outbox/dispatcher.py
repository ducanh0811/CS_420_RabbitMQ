"""Commit a short publication lease, publish outside SQL, then record its outcome."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ai_task_assistant.application.ports.platform import UnitOfWorkFactory
from ai_task_assistant.application.ports.transport import MessagePublisher
from ai_task_assistant.domain.errors import StaleLease


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class DispatchReport:
    published: int = 0
    failed: int = 0
    stale: int = 0
    error_type: str | None = None


class Dispatcher:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        publisher: MessagePublisher,
        *,
        clock: Callable[[], datetime] = utcnow,
        lease_seconds: int = 30,
        batch_size: int = 20,
        retry_seconds: float = 5,
    ):
        if lease_seconds <= 0 or not 1 <= batch_size <= 1000 or retry_seconds <= 0:
            raise ValueError("Invalid dispatcher bounds")
        self.uow_factory, self.publisher, self.clock = uow_factory, publisher, clock
        self.lease_seconds, self.batch_size, self.retry_seconds = (
            lease_seconds,
            batch_size,
            retry_seconds,
        )

    async def dispatch_once(self) -> DispatchReport:
        published = failed = stale = 0
        error_type = None
        for _ in range(self.batch_size):
            # Claim just one at a time: a batch must not let later leases expire
            # while earlier publications wait on a slow broker.
            async with self.uow_factory() as uow:
                claims = await uow.outbox.claim_due(
                    now=self.clock(), lease_seconds=self.lease_seconds, limit=1
                )
                await uow.commit()
            if not claims:
                break
            claim = claims[0]
            try:
                await self.publisher.publish(claim.message)
            except Exception as error:
                error_type = type(error).__name__
                failed += 1
                now = self.clock()
                try:
                    async with self.uow_factory() as uow:
                        delay = min(
                            300, self.retry_seconds * (2 ** min(claim.publication_attempts - 1, 8))
                        )
                        await uow.outbox.release(
                            claim.message.message_id,
                            token=claim.token,
                            now=now,
                            available_at=now + timedelta(seconds=delay),
                            error_code=type(error).__name__[:100],
                        )
                        await uow.commit()
                except StaleLease:
                    stale += 1
                # An unavailable broker must not turn a whole batch into a hot loop.
                break
            else:
                try:
                    async with self.uow_factory() as uow:
                        await uow.outbox.mark_published(
                            claim.message.message_id, token=claim.token, now=self.clock()
                        )
                        await uow.commit()
                    published += 1
                except StaleLease:
                    # Broker may have accepted the message. Do not invent success:
                    # leave it recoverable, with the same message_id, after expiry.
                    stale += 1
        return DispatchReport(published, failed, stale, error_type)
