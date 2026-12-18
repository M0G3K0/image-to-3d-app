"""Authenticated local HTTP handshake and execution admission API."""

import errno
import hashlib
import hmac
import json
import os
import re
import sys
import threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from worker.execution import (
    Execution,
    ExecutionBusy,
    ExecutionIdConflict,
    ExecutionRegistry,
)
from worker.processing import create_processing_handler

CONTRACT_VERSION = '6'
MAX_REQUEST_BYTES = 1024 * 1024


def create_server(secret, processor=None, port=0):
    if not isinstance(secret, bytes) or len(secret) != 32:
        raise ValueError('worker secret must be 32 bytes')
    registry = ExecutionRegistry(
        processor if processor is not None else create_processing_handler()
    )

    class WorkerHttpServer(ThreadingHTTPServer):
        daemon_threads = True

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path == '/handshake':
                self._handshake()
                return
            prefix = '/executions/'
            if not path.startswith(prefix) or '/' in path[len(prefix):]:
                self._json_response(404, {'reason': 'not_found'})
                return
            if not self._authorized():
                self._json_response(403, {'reason': 'forbidden'})
                return
            if not self._has_current_contract():
                self._json_response(409, {'reason': 'contract_version_mismatch'})
                return
            execution_id = unquote(path[len(prefix):])
            if not execution_id:
                self._json_response(400, {'reason': 'invalid_execution_id'})
                return
            snapshot = registry.query(execution_id)
            if snapshot is None:
                self._json_response(404, {'reason': 'not_found'})
                return
            self._json_response(200, self._snapshot_json(snapshot))

        def do_POST(self):
            path = urlsplit(self.path).path
            if path == '/shutdown':
                if not self._authorized():
                    self._json_response(403, {'reason': 'forbidden'})
                    return
                if not self._has_current_contract():
                    self._json_response(409, {'reason': 'contract_version_mismatch'})
                    return
                self._json_response(202, {'status': 'stopping'})
                threading.Thread(
                    target=self.server.shutdown,
                    name='worker-shutdown',
                    daemon=True,
                ).start()
                return
            if path != '/executions':
                self._json_response(404, {'reason': 'not_found'})
                return
            if not self._authorized():
                self._json_response(403, {'reason': 'forbidden'})
                return
            if not self._has_current_contract():
                self._json_response(409, {'reason': 'contract_version_mismatch'})
                return
            try:
                execution = self._read_execution()
            except (ValueError, TypeError, json.JSONDecodeError):
                self._json_response(400, {'reason': 'invalid_request'})
                return
            try:
                created, snapshot = registry.submit(execution)
            except ExecutionBusy:
                self._json_response(409, {'reason': 'busy'})
                return
            except ExecutionIdConflict:
                self._json_response(409, {'reason': 'execution_id_conflict'})
                return
            self._json_response(202 if created else 200, self._snapshot_json(snapshot))

        def _read_execution(self):
            length = self.headers.get('Content-Length', '')
            if not re.fullmatch(r'\d+', length):
                raise ValueError('Content-Length is required')
            size = int(length)
            if size <= 0 or size > MAX_REQUEST_BYTES:
                raise ValueError('request size is invalid')
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError('request body is incomplete')
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError('request must be an object')
            execution_id = data.get('executionId')
            processing_kind = data.get('processingKind')
            input_references = data.get('inputReferences', {})
            operation_conditions = data.get('operationConditions', {})
            workspace_directory = data.get('workspaceDirectory')
            if not isinstance(execution_id, str) or not execution_id:
                raise ValueError('executionId is required')
            if not isinstance(processing_kind, str) or not processing_kind.strip():
                raise ValueError('processingKind is required')
            if not isinstance(workspace_directory, str) or not Path(workspace_directory).is_absolute():
                raise ValueError('workspaceDirectory must be an absolute path')
            workspace_path = Path(workspace_directory)
            if (
                workspace_path.name != execution_id
                or workspace_path.parent.name != 'workspaces'
                or workspace_path.parent.is_symlink()
            ):
                raise ValueError('workspaceDirectory must belong to executionId')
            for name, values in (
                ('inputReferences', input_references),
                ('operationConditions', operation_conditions),
            ):
                if not isinstance(values, dict) or any(
                    not isinstance(key, str) or not isinstance(value, str)
                    for key, value in values.items()
                ):
                    raise ValueError(f'{name} must contain string values')
            execution = Execution(
                execution_id=execution_id,
                processing_kind=processing_kind,
                input_references=input_references,
                operation_conditions=operation_conditions,
                workspace_directory=workspace_directory,
            )
            workspace = execution.workspace
            for reference in input_references.values():
                workspace.input_file(reference)
            return execution

        def _handshake(self):
            if self.headers.get('X-Contract-Version') != CONTRACT_VERSION:
                self._json_response(409, {'reason': 'contract_version_mismatch'})
                return
            challenge = self.headers.get('X-Challenge', '')
            if not re.fullmatch(r'[0-9a-f]{64}', challenge):
                self._json_response(400, {'reason': 'invalid_challenge'})
                return
            message = f'{CONTRACT_VERSION}:{challenge}'.encode('ascii')
            proof = hmac.new(secret, message, hashlib.sha256).hexdigest()
            self._json_response(
                200,
                {'proof': proof},
                {'X-Contract-Version': CONTRACT_VERSION, 'X-Worker-Proof': proof},
            )

        def _authorized(self):
            supplied = self.headers.get('X-Worker-Token', '')
            return hmac.compare_digest(supplied, secret.hex())

        def _has_current_contract(self):
            return self.headers.get('X-Contract-Version') == CONTRACT_VERSION

        @staticmethod
        def _snapshot_json(snapshot):
            return {
                'executionId': snapshot.execution_id,
                'status': snapshot.status.value,
                'outputReferences': list(snapshot.output_references),
                'outputFormatIdentifier': snapshot.output_format_identifier,
                'appliedConditions': dict(snapshot.applied_conditions or {}),
                'failureReason': snapshot.failure_reason,
            }

        def _json_response(self, status, payload, headers=None):
            body = json.dumps(payload, separators=(',', ':')).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                # Acceptance is already recorded before its response is written.
                # The backend can recover the outcome through GET /executions/{id}.
                pass

        def log_message(self, format, *args):
            # Request headers and execution inputs can contain secrets or user data.
            pass

    server = WorkerHttpServer(('127.0.0.1', port), Handler)
    server.execution_registry = registry
    return server


def main():
    try:
        secret = bytes.fromhex(sys.stdin.readline().strip())
        requested_port = int(os.environ.get('APP_WORKER_PORT', '0'))
        if requested_port < 0 or requested_port > 65535:
            raise ValueError('Invalid worker port')
        server = create_server(secret, port=requested_port)
    except ValueError:
        print('STARTUP_FAILED invalid_worker_configuration', flush=True)
        print('Invalid worker startup configuration', file=sys.stderr)
        raise SystemExit(1)
    except OSError as error:
        failure = 'worker_port_in_use' if error.errno == errno.EADDRINUSE else 'worker_bind_failed'
        print(f'STARTUP_FAILED {failure}', flush=True)
        print('Worker could not bind its loopback port', file=sys.stderr)
        raise SystemExit(1)
    print(server.server_port, flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
