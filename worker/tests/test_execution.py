import unittest

from worker.execution import Execution


class ExecutionTest(unittest.TestCase):
    def test_preserves_execution_identifier(self):
        """実行IDを変更せず保持する。"""
        self.assertEqual(Execution('run-42').execution_id, 'run-42')

    def test_rejects_empty_identifier(self):
        """空の実行IDを拒否する。"""
        with self.assertRaises(ValueError):
            Execution('')

    def test_rejects_non_string_identifier(self):
        """文字列以外の実行IDを拒否する。"""
        with self.assertRaises(TypeError):
            Execution(None)
