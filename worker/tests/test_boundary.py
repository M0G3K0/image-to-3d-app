"""Contract exercised with a backend stand-in, without fixing an HTTP API."""

import unittest

from worker.execution import Execution


class FakeBackend:
    def submit(self, worker, execution_id):
        return worker(Execution(execution_id))


class BoundaryTest(unittest.TestCase):
    def test_backend_identifier_reaches_worker_unchanged(self):
        seen = []
        FakeBackend().submit(lambda execution: seen.append(execution.execution_id), 'run-42')
        self.assertEqual(seen, ['run-42'])

    def test_invalid_identifier_does_not_reach_worker(self):
        seen = []
        with self.assertRaises(ValueError):
            FakeBackend().submit(seen.append, '')
        self.assertEqual(seen, [])
