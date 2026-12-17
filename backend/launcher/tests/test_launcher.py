import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

LAUNCHER_DIR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("local_app_launcher", LAUNCHER_DIR / "start.py")
launcher = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(launcher)

package_spec = importlib.util.spec_from_file_location("local_app_packager", LAUNCHER_DIR / "package_local_app.py")
packager = importlib.util.module_from_spec(package_spec)
assert package_spec.loader is not None
package_spec.loader.exec_module(packager)


class LauncherTests(unittest.TestCase):
    def test_missing_artifacts_are_listed_before_starting(self):
        with tempfile.TemporaryDirectory() as directory:
            problems = launcher.bundle_problems(Path(directory))

        self.assertEqual(6, len(problems))
        self.assertTrue(any("backend/app.jar" in problem for problem in problems))
        self.assertTrue(any("frontend/index.html" in problem for problem in problems))
        self.assertTrue(any("worker/server.py" in problem for problem in problems))

    def test_missing_frontend_asset_is_reported_before_starting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "backend").mkdir()
            (root / "backend/app.jar").write_bytes(b"jar")
            frontend = root / "frontend"
            frontend.mkdir()
            (frontend / "index.html").write_text('<base href="/"><script src="main.js"></script>')
            worker = root / "worker"
            worker.mkdir()
            for name in ("__init__.py", "server.py", "execution.py", "workspace.py"):
                (worker / name).write_text("# module")

            problems = launcher.bundle_problems(root)

        self.assertEqual(["画面の静的ファイル frontend/main.js がありません"], problems)

    def test_runtime_requirements_report_java_python_and_version_failures(self):
        self.assertEqual(
            ["Java 21 以上が PATH にありません", "Python 3.12 以上が必要ですが、Python 3.11 です"],
            launcher.runtime_problems(None, None, (3, 11)),
        )
        self.assertEqual([], launcher.runtime_problems("/usr/bin/java", 21, (3, 12)))

    def test_backend_receives_loopback_and_both_launcher_selected_ports(self):
        command = launcher.backend_command(Path("/bundle"), "/usr/bin/java", "/usr/bin/python3", 42001, 42002)

        self.assertIn("--server.address=127.0.0.1", command)
        self.assertIn("--server.port=42001", command)
        self.assertIn("--app.worker-port=42002", command)
        self.assertIn("--app.worker-python=/usr/bin/python3", command)

    def test_ready_record_must_contain_both_actual_loopback_addresses(self):
        self.assertEqual(
            {"state": "RUNNING", "backendAddress": "http://127.0.0.1:42001", "workerAddress": "http://127.0.0.1:42002"},
            launcher.parse_ready(
                'APP_READY {"state":"RUNNING","backendAddress":"http://127.0.0.1:42001",'
                '"workerAddress":"http://127.0.0.1:42002"}'
            ),
        )
        self.assertIsNone(launcher.parse_ready('APP_READY {"state":"STARTING"}'))
        self.assertIsNone(
            launcher.parse_ready(
                'APP_READY {"state":"RUNNING","backendAddress":"http://0.0.0.0:42001",'
                '"workerAddress":"http://127.0.0.1:42002"}'
            )
        )
        self.assertIsNone(launcher.parse_ready("APP_STARTUP_FAILED component=worker"))

    def test_shutdown_result_is_limited_to_known_states(self):
        self.assertEqual("STOPPED", launcher.parse_shutdown_result("APP_SHUTDOWN_RESULT STOPPED\n"))
        self.assertEqual(
            "CONFIRMATION_UNKNOWN",
            launcher.parse_shutdown_result("APP_SHUTDOWN_RESULT CONFIRMATION_UNKNOWN\n"),
        )
        self.assertEqual("CONFIRMATION_UNKNOWN", launcher.parse_shutdown_result("APP_SHUTDOWN_RESULT RUNNING\n"))

    def test_shutdown_is_only_reported_complete_after_backend_process_exits(self):
        process = _FakeProcess(wait_result=0)
        with patch.object(launcher.subprocess, "Popen", return_value=process):
            with patch("sys.stdout", new_callable=io.StringIO) as output:
                result = launcher.supervise(Path("/bundle"), ["fake"], open_browser=lambda _url: True)

        self.assertEqual(0, result)
        self.assertIn("ワーカーとバックエンドの停止を確認しました", output.getvalue())

    def test_backend_process_exit_timeout_is_reported_as_unknown(self):
        process = _FakeProcess(wait_error=True)
        with patch.object(launcher.subprocess, "Popen", return_value=process):
            with patch("sys.stderr", new_callable=io.StringIO) as error:
                with patch("sys.stdout", new_callable=io.StringIO):
                    result = launcher.supervise(Path("/bundle"), ["fake"], open_browser=lambda _url: True)

        self.assertEqual(1, result)
        self.assertIn("バックエンドの終了を確認できない", error.getvalue())

    def test_package_copies_prebuilt_artifacts_without_replacing_existing_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            jar = root / "input.jar"
            frontend = root / "frontend"
            worker = root / "worker-package"
            output = root / "out"
            jar.write_bytes(b"prebuilt jar")
            frontend.mkdir()
            (frontend / "index.html").write_text('<html><base href="/"><link href="favicon.ico"></html>')
            (frontend / "favicon.ico").write_bytes(b"icon")
            worker.mkdir()
            for name in ("__init__.py", "server.py", "execution.py", "workspace.py"):
                (worker / name).write_text("# prebuilt worker module")

            packager.assemble(jar, frontend, worker, output)

            self.assertEqual(b"prebuilt jar", (output / "backend/app.jar").read_bytes())
            self.assertIn('<base href="/">', (output / "frontend/index.html").read_text())
            self.assertTrue((output / "worker/server.py").is_file())
            self.assertTrue((output / "worker/execution.py").is_file())
            self.assertTrue((output / "start.bat").is_file())
            self.assertTrue((output / "start.sh").is_file())
            self.assertFalse((output / "node_modules").exists())
            self.assertEqual([], launcher.bundle_problems(output))

            with self.assertRaisesRegex(ValueError, "出力先が空ではありません"):
                packager.assemble(jar, frontend, worker, output)


class _FakeProcess:
    def __init__(self, wait_result=0, wait_error=False):
        self.stdout = io.StringIO(
            'APP_READY {"state":"RUNNING","backendAddress":"http://127.0.0.1:42001",'
            '"workerAddress":"http://127.0.0.1:42002"}\n'
            "APP_SHUTDOWN_RESULT STOPPED\n"
        )
        self.wait_result = wait_result
        self.wait_error = wait_error

    def wait(self, timeout=None):
        if self.wait_error:
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout)
        return self.wait_result


if __name__ == "__main__":
    unittest.main()
