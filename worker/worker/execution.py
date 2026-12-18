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


class ExecutionFailureReason(StrEnum):
    NORMAL_UNDETERMINED = 'normal_undetermined'


class ProcessingFailure(Exception):
    """A safe, stable reason code for an expected processing failure."""

    def __init__(self, reason: ExecutionFailureReason):
        if not isinstance(reason, ExecutionFailureReason):
            raise TypeError('reason must be an ExecutionFailureReason')
        super().__init__(reason.value)
        self.reason = reason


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
    output_format_identifier: str | None = None
    applied_conditions: Mapping[str, str] | None = None
    failure_reason: str | None = None

    def __post_init__(self):
        conditions = dict(self.applied_conditions or {})
        if any(not isinstance(key, str) or not isinstance(value, str) for key, value in conditions.items()):
            raise TypeError('applied_conditions must contain string keys and values')
        if self.output_format_identifier is not None and not self.output_format_identifier.strip():
            raise ValueError('output_format_identifier must not be empty')
        if self.failure_reason is not None:
            if self.status != ExecutionStatus.FAILED:
                raise ValueError('failure_reason is only valid for failed executions')
            try:
                ExecutionFailureReason(self.failure_reason)
            except ValueError as error:
                raise ValueError('failure_reason must be a stable reason code') from error
        object.__setattr__(self, 'applied_conditions', conditions)


@dataclass(frozen=True)
class ProcessingResult:
    """Published files plus metadata that the backend records with the result."""

    output_references: tuple[str, ...]
    output_format_identifier: str | None = None
    applied_conditions: Mapping[str, str] | None = None

    def __post_init__(self):
        references = tuple(self.output_references)
        conditions = dict(self.applied_conditions or {})
        if any(not isinstance(reference, str) or not reference for reference in references):
            raise TypeError('output_references must contain non-empty strings')
        if any(not isinstance(key, str) or not isinstance(value, str) for key, value in conditions.items()):
            raise TypeError('applied_conditions must contain string keys and values')
        if self.output_format_identifier is not None and not self.output_format_identifier.strip():
            raise ValueError('output_format_identifier must not be empty')
        object.__setattr__(self, 'output_references', references)
        object.__setattr__(self, 'applied_conditions', conditions)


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

    def __init__(self, processor: Callable[[Execution], list[str] | tuple[str, ...] | ProcessingResult | None] | None = None):
        self._processor = processor or self._processor_unavailable
        self._lock = threading.Lock()
        self._records: dict[
            str,
            tuple[str, ExecutionStatus, tuple[str, ...], str | None, Mapping[str, str], str | None],
        ] = {}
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
                (previous_fingerprint, previous_status, previous_outputs,
                 previous_format, previous_conditions, previous_failure_reason) = previous
                if previous_fingerprint != fingerprint:
                    raise ExecutionIdConflict(execution.execution_id)
                return False, ExecutionSnapshot(
                    execution.execution_id,
                    previous_status,
                    previous_outputs,
                    previous_format,
                    previous_conditions,
                    previous_failure_reason,
                )

            if self._active_execution_id is not None:
                raise ExecutionBusy(self._active_execution_id)

            self._records[execution.execution_id] = (fingerprint, ExecutionStatus.RUNNING, (), None, {}, None)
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
                self._records[execution.execution_id] = (fingerprint, ExecutionStatus.FAILED, (), None, {}, None)
                self._active_execution_id = None
                return True, ExecutionSnapshot(execution.execution_id, ExecutionStatus.FAILED)
            return True, ExecutionSnapshot(execution.execution_id, ExecutionStatus.RUNNING)

    def _run(self, execution: Execution) -> None:
        try:
            processed = self._processor(execution)
            if isinstance(processed, ProcessingResult):
                outputs = processed.output_references
                output_format_identifier = processed.output_format_identifier
                applied_conditions = dict(processed.applied_conditions or {})
            else:
                outputs = tuple(processed or ())
                output_format_identifier = None
                applied_conditions = {}
            if outputs:
                outputs = execution.workspace.verify_output_references(outputs)
            status = ExecutionStatus.SUCCEEDED
        except ProcessingFailure as failure:
            # Expose only the allow-listed code, never exception text or inputs.
            status = ExecutionStatus.FAILED
            outputs = ()
            output_format_identifier = None
            applied_conditions = {}
            failure_reason = failure.reason.value
        except Exception:
            # Keep diagnostics out of the protocol response and request logs.
            status = ExecutionStatus.FAILED
            outputs = ()
            output_format_identifier = None
            applied_conditions = {}
            failure_reason = None
        else:
            failure_reason = None
        with self._lock:
            fingerprint, _, _, _, _, _ = self._records[execution.execution_id]
            self._records[execution.execution_id] = (
                fingerprint,
                status,
                outputs,
                output_format_identifier,
                applied_conditions,
                failure_reason,
            )
            if self._active_execution_id == execution.execution_id:
                self._active_execution_id = None

    def query(self, execution_id: str) -> ExecutionSnapshot | None:
        with self._lock:
            record = self._records.get(execution_id)
            if record is None:
                return None
            return ExecutionSnapshot(execution_id, record[1], record[2], record[3], record[4], record[5])
