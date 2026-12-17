"""Per-execution worker file workspace contract tests."""

import tempfile
import unittest
from pathlib import Path

from worker.workspace import ExecutionWorkspace


class ExecutionWorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / 'execution-1'
        (self.root / 'inputs').mkdir(parents=True)
        (self.root / 'outputs').mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def test_input_reference_resolves_only_to_regular_input_file(self):
        input_file = self.root / 'inputs' / 'image.png'
        input_file.write_bytes(b'image')
        workspace = ExecutionWorkspace(self.root)

        self.assertEqual(workspace.input_file('inputs/image.png'), input_file)
        with self.assertRaises(ValueError):
            workspace.input_file('../outside.png')
        with self.assertRaises(ValueError):
            workspace.input_file('outputs/image.png')

    def test_output_is_published_atomically_only_after_writer_returns(self):
        workspace = ExecutionWorkspace(self.root)

        reference = workspace.write_output('result.mesh', lambda stream: stream.write(b'complete'))

        self.assertEqual(reference, 'outputs/result.mesh')
        self.assertEqual((self.root / reference).read_bytes(), b'complete')
        self.assertEqual(list((self.root / 'outputs').glob('*.pending')), [])

    def test_partial_write_failure_leaves_no_returned_or_final_output(self):
        workspace = ExecutionWorkspace(self.root)

        def fail_after_partial_write(stream):
            stream.write(b'partial')
            raise OSError('disk full')

        with self.assertRaises(OSError):
            workspace.write_output('result.mesh', fail_after_partial_write)

        self.assertFalse((self.root / 'outputs' / 'result.mesh').exists())
        self.assertEqual(list((self.root / 'outputs').glob('*.pending')), [])

    def test_existing_output_is_not_overwritten(self):
        output = self.root / 'outputs' / 'result.mesh'
        output.write_bytes(b'previous')
        workspace = ExecutionWorkspace(self.root)

        with self.assertRaises(FileExistsError):
            workspace.write_output('result.mesh', lambda stream: stream.write(b'new'))

        self.assertEqual(output.read_bytes(), b'previous')


if __name__ == '__main__':
    unittest.main()
