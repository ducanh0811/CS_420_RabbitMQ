"""Stable errors shared by application code and adapters."""


class InvalidTransition(ValueError):
    """The requested state transition violates the task lifecycle."""


class StaleLease(InvalidTransition):
    """The caller no longer holds the active processing lease."""


class TaskNotFound(LookupError):
    """Task is absent or does not belong to the requesting user and chat."""


class TransientProviderError(Exception):
    """A provider failure may be retried within the application budget."""


class PermanentProviderError(Exception):
    """Retrying without a configuration or input change is inappropriate."""
