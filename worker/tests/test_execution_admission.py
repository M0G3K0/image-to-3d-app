"""Tests for single-flight admission and execution-ID re-query over local HTTP."""

import http.client
import json
import socket
import threading
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from worker.execution import (
    Execution,
    ExecutionBusy,
    ExecutionFailureReason,
    ExecutionIdConflict,
    ExecutionRegistry,
    ProcessingFailure,
    ProcessingResult,
)
from worker.smooth_shading import PROCESSING_KIND as SMOOTH_SHADING_PROCESSING_KIND, SmoothShadingProcessor
from worker.server import CONTRACT_VERSION, create_server


class ExecutionRegistryTest(unittest.TestCase):
    def test_only_one_task_runs_and_another_id_is_rejected_without_queueing(self):
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def processor(execution):
            calls.append(execution.execution_id)
            entered.set()
            release.wait(2)

        registry = ExecutionRegistry(processor)
        try:
            created, first = registry.submit(Execution('run-1', 'generate'))
            self.assertTrue(created)
            self.assertTrue(entered.wait(1))
            with self.assertRaises(ExecutionBusy):
                registry.submit(Execution('run-2', 'generate'))
            self.assertEqual(calls, ['run-1'])
            self.assertEqual(registry.query('run-1').status.value, 'RUNNING')
            self.assertIsNone(registry.query('run-2'))
        finally:
            release.set()

    def test_same_id_and_request_returns_existing_state_without_second_execution(self):
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def processor(execution):
            calls.append(execution.execution_id)
            entered.set()
            release.wait(2)

        registry = ExecutionRegistry(processor)
        request = Execution('run-3', 'generate', {'input': 'job://1'}, {'quality': 'draft'})
        try:
            registry.submit(request)
            self.assertTrue(entered.wait(1))
            created, snapshot = registry.submit(request)
            self.assertFalse(created)
            self.assertEqual(snapshot.status.value, 'RUNNING')
            with self.assertRaises(ExecutionIdConflict):
                registry.submit(Execution('run-3', 'align'))
            self.assertEqual(calls, ['run-3'])
        finally:
            release.set()


class WorkerExecutionHttpTest(unittest.TestCase):
    def setUp(self):
        self.secret = bytes(range(32))
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = []
        self.workspace_root = tempfile.TemporaryDirectory()

        def processor(execution):
            self.calls.append(execution.execution_id)
            self.started.set()
            self.release.wait(2)

        self.server = create_server(self.secret, processor)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.workspace_root.cleanup()

    def _workspace(self, execution_id):
        directory = Path(self.workspace_root.name) / 'workspaces' / execution_id
        (directory / 'inputs').mkdir(parents=True, exist_ok=True)
        (directory / 'outputs').mkdir(exist_ok=True)
        (directory / 'inputs' / 'image.png').write_bytes(b'image')
        return str(directory)

    def _request(self, method, path, body=None, server=None, token='use-server-token'):
        target = server or self.server
        connection = http.client.HTTPConnection('127.0.0.1', target.server_port, timeout=2)
        headers = {'X-Contract-Version': CONTRACT_VERSION}
        if token == 'use-server-token':
            token = self.secret.hex()
        if token is not None:
            headers['X-Worker-Token'] = token
        encoded = None if body is None else json.dumps(body).encode('utf-8')
        if encoded is not None:
            headers['Content-Type'] = 'application/json'
        connection.request(method, path, body=encoded, headers=headers)
        response = connection.getresponse()
        payload = json.loads(response.read().decode('utf-8')) if response.length else None
        status = response.status
        connection.close()
        return status, payload

    def _body(self, execution_id):
        return {
            'executionId': execution_id,
            'processingKind': 'generate',
            'workspaceDirectory': self._workspace(execution_id),
            'inputReferences': {'generatedImage': 'inputs/image.png'},
            'operationConditions': {'quality': 'draft'},
        }

    def test_lost_acceptance_response_is_recovered_by_id_without_replaying_task(self):
        body = json.dumps(self._body('run-lost-ack')).encode('utf-8')
        request = (
            b'POST /executions HTTP/1.1\r\n'
            + b'Host: 127.0.0.1\r\n'
            + f'X-Contract-Version: {CONTRACT_VERSION}\r\n'.encode('ascii')
            + f'X-Worker-Token: {self.secret.hex()}\r\n'.encode('ascii')
            + b'Content-Type: application/json\r\n'
            + f'Content-Length: {len(body)}\r\n\r\n'.encode('ascii')
            + body
        )
        client = socket.create_connection(('127.0.0.1', self.server.server_port), timeout=1)
        client.sendall(request)
        client.shutdown(socket.SHUT_WR)
        client.close()  # The worker accepts the request, but the client discards the response.

        self.assertTrue(self.started.wait(1))
        status, snapshot = self._request('GET', '/executions/run-lost-ack')
        self.assertEqual(status, 200)
        self.assertEqual(snapshot, {
            'executionId': 'run-lost-ack',
            'status': 'RUNNING',
            'outputReferences': [],
            'outputFormatIdentifier': None,
            'appliedConditions': {},
            'failureReason': None,
        })

        status, duplicate = self._request('POST', '/executions', self._body('run-lost-ack'))
        self.assertEqual(status, 200)
        self.assertEqual(duplicate, snapshot)
        status, busy = self._request('POST', '/executions', self._body('run-second'))
        self.assertEqual(status, 409)
        self.assertEqual(busy, {'reason': 'busy'})
        self.assertEqual(self.calls, ['run-lost-ack'])

        self.release.set()
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            status, finished = self._request('GET', '/executions/run-lost-ack')
            if finished['status'] != 'RUNNING':
                break
            time.sleep(0.01)
        self.assertEqual(finished['status'], 'SUCCEEDED')
        self.assertEqual(finished['outputReferences'], [])
        self.assertEqual(self.calls, ['run-lost-ack'])

    def test_success_response_contains_only_outputs_published_by_the_worker(self):
        self.release.set()
        output_name = 'outputs/result.mesh'

        def processor(execution):
            execution.workspace.write_output('result.mesh', lambda stream: stream.write(b'complete'))
            return [output_name]

        server = create_server(self.secret, processor)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, accepted = self._request('POST', '/executions', self._body('run-output'), server)
            self.assertEqual(status, 202)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                status, snapshot = self._request('GET', '/executions/run-output', server=server)
                if snapshot['status'] != 'RUNNING':
                    break
                time.sleep(0.01)
            self.assertEqual(snapshot, {
                'executionId': 'run-output',
                'status': 'SUCCEEDED',
                'outputReferences': [output_name],
                'outputFormatIdentifier': None,
                'appliedConditions': {},
                'failureReason': None,
            })
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_success_snapshot_returns_format_and_applied_transform_metadata(self):
        self.release.set()

        def processor(execution):
            reference = execution.workspace.write_output(
                'aligned.obj', lambda stream: stream.write(b'v 0 0 0\n')
            )
            return ProcessingResult(
                (reference,),
                'obj',
                {
                    'coordinateTransform': '[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]',
                    'rotationApplied': 'false',
                    'rotationReason': 'principal_eigenvalues_too_close',
                },
            )

        server = create_server(self.secret, processor)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self._request('POST', '/executions', self._body('run-alignment'), server)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                _, snapshot = self._request('GET', '/executions/run-alignment', server=server)
                if snapshot['status'] != 'RUNNING':
                    break
                time.sleep(0.01)
            self.assertEqual(snapshot['status'], 'SUCCEEDED')
            self.assertEqual(snapshot['outputFormatIdentifier'], 'obj')
            self.assertEqual(
                snapshot['appliedConditions']['rotationReason'],
                'principal_eigenvalues_too_close',
            )
            self.assertIn('coordinateTransform', snapshot['appliedConditions'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_invalid_worker_output_reference_is_not_reported_as_success(self):
        self.release.set()

        def processor(execution):
            execution.workspace.write_output('result.mesh', lambda stream: stream.write(b'complete'))
            return ['../outside.mesh']

        server = create_server(self.secret, processor)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self._request('POST', '/executions', self._body('run-invalid-output'), server)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                _, snapshot = self._request('GET', '/executions/run-invalid-output', server=server)
                if snapshot['status'] != 'RUNNING':
                    break
                time.sleep(0.01)
            self.assertEqual(snapshot, {
                'executionId': 'run-invalid-output',
                'status': 'FAILED',
                'outputReferences': [],
            'outputFormatIdentifier': None,
                'appliedConditions': {},
                'failureReason': None,
            })
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_normal_undetermined_failure_is_requeryable_without_output_or_exception_text(self):
        self.release.set()
        body = self._body('run-normal-undetermined')
        body['processingKind'] = SMOOTH_SHADING_PROCESSING_KIND
        body['operationConditions'] = {'creaseAngleDegrees': '180'}
        body['inputReferences'] = {'mesh': 'inputs/mesh.obj'}
        workspace = Path(body['workspaceDirectory'])
        source = b'v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\nf 1 3 2\n'
        (workspace / 'inputs' / 'mesh.obj').write_bytes(source)
        server = create_server(self.secret, SmoothShadingProcessor())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            status, accepted = self._request('POST', '/executions', body, server)
            self.assertEqual(status, 202)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                _, result = self._request('GET', '/executions/run-normal-undetermined', server=server)
                if result['status'] != 'RUNNING':
                    break
                time.sleep(0.01)
            self.assertEqual(result, {
                'executionId': 'run-normal-undetermined',
                'status': 'FAILED',
                'outputReferences': [],
                'outputFormatIdentifier': None,
                'appliedConditions': {},
                'failureReason': ExecutionFailureReason.NORMAL_UNDETERMINED.value,
            })
            self.assertEqual(list((workspace / 'outputs').iterdir()), [])
            self.assertEqual((workspace / 'inputs' / 'mesh.obj').read_bytes(), source)
            self.assertNotIn('normal cannot be determined', json.dumps(result))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_input_reference_outside_execution_workspace_is_rejected_before_acceptance(self):
        body = self._body('run-outside-input')
        body['inputReferences'] = {'image': '../outside.png'}

        status, response = self._request('POST', '/executions', body)

        self.assertEqual(status, 400)
        self.assertEqual(response, {'reason': 'invalid_request'})
        self.assertEqual(self.calls, [])

    def test_workspace_must_match_execution_id(self):
        body = self._body('run-workspace-mismatch')
        body['workspaceDirectory'] = self._workspace('different-execution')

        status, response = self._request('POST', '/executions', body)

        self.assertEqual(status, 400)
        self.assertEqual(response, {'reason': 'invalid_request'})
        self.assertEqual(self.calls, [])

    def test_all_worker_API_routes_reject_missing_and_wrong_tokens_before_action(self):
        output = StringIO()
        error = StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            for token in (None, 'distinct-invalid-token'):
                for method, path, body in (
                    ('POST', '/executions', self._body('run-unauthorized')),
                    ('GET', '/executions/run-unauthorized', None),
                    ('POST', '/shutdown', None),
                ):
                    status, response = self._request(method, path, body, token=token)
                    self.assertEqual(status, 403)
                    self.assertEqual(response, {'reason': 'forbidden'})

        self.assertEqual(output.getvalue(), '')
        self.assertEqual(error.getvalue(), '')
        self.assertEqual(self.calls, [])
        # Unauthorized shutdown must not stop the server.
        self.assertEqual(self._request('GET', '/executions/missing')[0], 404)


if __name__ == '__main__':
    unittest.main()
