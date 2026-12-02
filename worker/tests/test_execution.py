import unittest

from worker.execution import Execution


class ExecutionTest(unittest.TestCase):
    def test_preserves_execution_identifier(self):
        self.assertEqual(Execution('run-42').execution_id, 'run-42')

    def test_rejects_empty_identifier(self):
        with self.assertRaises(ValueError):
            Execution('')

    def test_rejects_non_string_identifier(self):
        with self.assertRaises(TypeError):
            Execution(None)
