import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('ci_paths', Path(__file__).with_name('ci-paths.py'))
ci_paths = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci_paths)


class DiscoverPathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app('.')

    def app(self, path):
        root = self.root / path
        manifests = ['frontend/package-lock.json', 'frontend/package.json', 'backend/gradlew']
        if path != '.':
            manifests.append('README.md')
        for manifest in manifests:
            file = root / manifest
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('{}' if file.suffix == '.json' else '')

    def test_no_examples_still_checks_the_root(self):
        self.assertEqual(ci_paths.discover(self.root), (['frontend'], ['backend']))

    def test_existing_examples_are_included(self):
        self.app('examples/first')
        self.app('examples/second')
        self.assertEqual(ci_paths.discover(self.root), (
            ['frontend', 'examples/first/frontend', 'examples/second/frontend'],
            ['backend', 'examples/first/backend', 'examples/second/backend'],
        ))

    def test_only_one_example_is_included(self):
        self.app('examples/remaining')
        self.assertEqual(ci_paths.discover(self.root), (
            ['frontend', 'examples/remaining/frontend'],
            ['backend', 'examples/remaining/backend'],
        ))

    def test_incomplete_example_is_not_silently_skipped(self):
        (self.root / 'examples' / 'broken').mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'broken'):
            ci_paths.discover(self.root)

    def test_example_without_readme_is_an_error(self):
        self.app('examples/first')
        (self.root / 'examples/first/README.md').unlink()
        with self.assertRaisesRegex(ValueError, 'README.md'):
            ci_paths.discover(self.root)

    def test_missing_root_is_an_error(self):
        (self.root / 'backend' / 'gradlew').unlink()
        with self.assertRaisesRegex(ValueError, 'backend'):
            ci_paths.discover(self.root)


class SelectChangesTest(unittest.TestCase):
    def setUp(self):
        DiscoverPathsTest.setUp(self)
        self.app('examples/first')
        self.app('examples/second')

    app = DiscoverPathsTest.app

    def select(self, files, full=False):
        return ci_paths.select(self.root, files, full)

    def test_documentation_only_does_not_run_apps(self):
        result = self.select(['docs/testing.md', 'examples/first/README.md'])
        self.assertEqual((result['frontend'], result['backend']), ([], []))
        self.assertTrue(result['documentation'])
        self.assertFalse(result['deployment'])

    def test_worker_change_selects_worker_without_apps(self):
        """ワーカーの変更ではワーカーとバックエンド境界検査を選ぶ。"""
        result = self.select(['worker/worker/execution.py'])
        self.assertTrue(result['worker'])
        self.assertEqual(result['frontend'], [])
        self.assertEqual(result['backend'], ['backend'])
        self.assertFalse(result['deployment'])

    def test_worker_readme_checks_worker_and_documentation(self):
        """ワーカーのREADME変更ではワーカーと文書を検査する。"""
        result = self.select(['worker/README.md'])
        self.assertTrue(result['worker'] and result['documentation'])

    def test_backend_change_also_selects_worker_boundary(self):
        """バックエンドの変更ではワーカー境界検査も選ぶ。"""
        self.assertTrue(self.select(['backend/src/example.kt'])['worker'])

    def test_documentation_only_skips_worker(self):
        """文書だけの変更ではワーカー検査を省く。"""
        self.assertFalse(self.select(['docs/testing.md'])['worker'])

    def test_frontend_change_selects_both_sides_of_only_its_app(self):
        result = self.select(['examples/first/frontend/src/app/app.ts'])
        self.assertEqual(result['frontend'], ['examples/first/frontend'])
        self.assertEqual(result['backend'], ['examples/first/backend'])
        self.assertFalse(result['documentation'])
        self.assertFalse(result['deployment'])

    def test_root_backend_and_example_backend_are_independent(self):
        result = self.select(['backend/build.gradle.kts', 'examples/second/backend/a.kt'])
        self.assertEqual(result['frontend'], ['frontend', 'examples/second/frontend'])
        self.assertEqual(result['backend'], ['backend', 'examples/second/backend'])

    def test_global_workflow_and_scripts_run_everything(self):
        for path in ('.github/workflows/test.yml', '.github/scripts/ci-paths.py', 'compose.yaml'):
            with self.subTest(path=path):
                result = self.select([path])
                self.assertEqual(len(result['frontend']), 3)
                self.assertEqual(len(result['backend']), 3)
                self.assertTrue(result['documentation'])
                self.assertTrue(result['deployment'])
                self.assertTrue(result['worker'])

    def test_deploy_config_runs_deployment_checks(self):
        result = self.select(['examples/first/deploy.json'])
        self.assertTrue(result['deployment'])
        self.assertEqual(result['frontend'], [])
        self.assertFalse(result['documentation'])

    def test_all_checks_for_main(self):
        result = self.select(['README.md'], full=True)
        self.assertEqual(len(result['frontend']), 3)
        self.assertEqual(len(result['backend']), 3)
        self.assertTrue(result['documentation'] and result['deployment'] and result['worker'])

    def test_deleted_app_does_not_generate_nonexistent_matrix_entry(self):
        result = self.select(['examples/removed/backend/file.kt'])
        self.assertEqual(result['backend'], [])

    def test_unknown_file_triggers_all_checks(self):
        result = self.select(['unexpected-config.yml'])
        self.assertEqual(len(result['backend']), 3)
        self.assertTrue(result['documentation'] and result['deployment'] and result['worker'])


if __name__ == '__main__':
    unittest.main()
