"""Identifiers used to distinguish worker execution attempts."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Execution:
    """An execution attempt, identified by the backend-assigned ID."""

    execution_id: str

    def __post_init__(self):
        if not isinstance(self.execution_id, str):
            raise TypeError('execution_id must be a string')
        if not self.execution_id:
            raise ValueError('execution_id must not be empty')
