from dataclasses import dataclass
from typing import Self

from ai_task_assistant.domain.errors import TransientProviderError


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 3
    delays: tuple[float, ...] = (5.0, 30.0)

    def __post_init__(self) -> None:
        if self.max_attempts <= 0 or any(delay < 0 for delay in self.delays):
            raise ValueError("Attempt budget must be positive and delays nonnegative")
        if len(self.delays) < self.max_attempts - 1:
            raise ValueError("Provide a delay for every retry")

    def delay_for(self, *, error: Exception, attempt_count: int) -> float | None:
        """Started attempts include the failed call. None means record terminal failure.

        Returns the base delay; dispatcher scheduling will add jitter, provider hints,
        and lifetime bounds when the durable retry workflow is implemented.
        """
        if attempt_count <= 0:
            raise ValueError("A failure must follow at least one started attempt")
        if not isinstance(error, TransientProviderError) or attempt_count >= self.max_attempts:
            return None
        return self.delays[attempt_count - 1]

    def for_budget(self, attempt_limit: int) -> Self:
        """Preserve the first-claim budget across configuration changes.

        Configured delays still apply; missing later delays use capped exponential
        defaults when a newly smaller configuration reads an older larger budget.
        """
        return RetryPolicy(
            max_attempts=attempt_limit,
            delays=tuple(
                self.delays[i] if i < len(self.delays) else min(5 * 6**i, 300)
                for i in range(attempt_limit - 1)
            ),
        )
