"""Single-flight admission and execution-ID based re-query for worker tasks."""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Callable, Mapping

from worker.workspace import ExecutionWorkspace


class ExecutionStatus(StrEnum):
    RUNNING = 'RUNNING'
    SUCCEEDED = 'SUCCEEDED'
    FAILED = 'FAILED'


@dataclass(frozen=True)
class Execution:
    """An execution attempt submitted by the backend."""

    execution_id: str
    processing_kind: str = ''
    input_references: Mapping[str, str] | None = None
    operation_conditions: Mapping[str, str] | None = None
    workspace_directory: str = ''

    def __post_init__(self):
        if not isinstance(self.execution_id, str):
            raise TypeError('execution_id must be a string')
        if not self.execution_id:
            raise ValueError('execution_id must not be empty')
        if not isinstance(self.processing_kind, str):
            raise TypeError('processing_kind must be a string')
        object.__setattr__(self, 'input_references', dict(self.input_references or {}))
        object.__setattr__(self, 'operation_conditions', dict(self.operation_conditions or {}))

    @property
    def workspace(self) -> ExecutionWorkspace:
        return ExecutionWorkspace(Path(self.workspace_directory))


@dataclass(frozen=True)
class ExecutionSnapshot:
    execution_id: str
    status: ExecutionStatus
    output_references: tuple[str, ...] = ()


class ExecutionBusy(Exception):
    """A different heavy execution is already running."""


class ExecutionIdConflict(Exception):
    """An execution ID was reused with different input."""


class ExecutionRegistry:
    """Keep one active task and retain IDs for this worker process lifetime.

    The ID is reserved under the same lock as the active slot before a worker
    thread is started. Repeating an identical request therefore returns its
    current state and can never start a second task. The registry is in-memory:
    a restarted worker does not resume previous tasks.
    """

    def __init__(self, processor: Callable[[Execution], list[str] | tuple[str, ...] | None] | None = None):
        self._processor = processor or self._processor_unavailable
        self._lock = threading.Lock()
        self._records: dict[str, tuple[str, ExecutionStatus, tuple[str, ...]]] = {}
        self._active_execution_id: str | None = None

    @staticmethod
    def _processor_unavailable(_execution: Execution) -> None:
        # Processing algorithms are integrated by later implementation tickets.
        raise RuntimeError('processing handler is not configured')

    @staticmethod
    def _fingerprint(execution: Execution) -> str:
        canonical = json.dumps(
            {
                'executionId': execution.execution_id,
                'processingKind': execution.processing_kind,
                'inputReferences': dict(execution.input_references or {}),
                'operationConditions': dict(execution.operation_conditions or {}),
                'workspaceDirectory': execution.workspace_directory,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(',', ':'),
        ).encode('utf-8')
        return hashlib.sha256(canonical).hexdigest()

    def submit(self, execution: Execution) -> tuple[bool, ExecutionSnapshot]:
        fingerprint = self._fingerprint(execution)
        with self._lock:
            previous = self._records.get(execution.execution_id)
            if previous is not None:
                previous_fingerprint, previous_status, previous_outputs = previous
                if previous_fingerprint != fingerprint:
                    raise ExecutionIdConflict(execution.execution_id)
                return False, ExecutionSnapshot(execution.execution_id, previous_status, previous_outputs)

            if self._active_execution_id is not None:
                raise ExecutionBusy(self._active_execution_id)

            self._records[execution.execution_id] = (fingerprint, ExecutionStatus.RUNNING, ())
            self._active_execution_id = execution.execution_id
            task = threading.Thread(
                target=self._run,
                args=(execution,),
                name=f'worker-execution-{execution.execution_id}',
                daemon=True,
            )
            try:
                task.start()
            except Exception:
                self._records[execution.execution_id] = (fingerprint, ExecutionStatus.FAILED, ())
                self._active_execution_id = None
                return True, ExecutionSnapshot(execution.execution_id, ExecutionStatus.FAILED)
            return True, ExecutionSnapshot(execution.execution_id, ExecutionStatus.RUNNING)

    def _run(self, execution: Execution) -> None:
        try:
            outputs = tuple(self._processor(execution) or ())
            if outputs:
                outputs = execution.workspace.verify_output_references(outputs)
            status = ExecutionStatus.SUCCEEDED
        except Exception:
            # Keep diagnostics out of the protocol response and request logs.
            status = ExecutionStatus.FAILED
            outputs = ()
        with self._lock:
            fingerprint, _, _ = self._records[execution.execution_id]
            self._records[execution.execution_id] = (fingerprint, status, outputs)
            if self._active_execution_id == execution.execution_id:
                self._active_execution_id = None

    def query(self, execution_id: str) -> ExecutionSnapshot | None:
        with self._lock:
            record = self._records.get(execution_id)
            if record is None:
                return None
            return ExecutionSnapshot(execution_id, record[1], record[2])
