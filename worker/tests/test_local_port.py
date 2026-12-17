import os
import socket
import subprocess
import sys
import unittest

from worker.server import create_server


class LauncherSelectedPortTests(unittest.TestCase):
    def test_server_binds_the_selected_loopback_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
            reservation.bind(("127.0.0.1", 0))
            selected_port = reservation.getsockname()[1]
        server = create_server(b"x" * 32, port=selected_port)
        try:
            self.assertEqual("127.0.0.1", server.server_address[0])
            self.assertEqual(selected_port, server.server_port)
        finally:
            server.server_close()

    def test_port_conflict_is_a_visible_startup_failure(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
            reservation.bind(("127.0.0.1", 0))
            selected_port = reservation.getsockname()[1]
            with self.assertRaises(OSError):
                create_server(b"x" * 32, port=selected_port)

    def test_process_reports_selected_port_conflict_to_its_starter(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
            reservation.bind(("127.0.0.1", 0))
            environment = os.environ | {"APP_WORKER_PORT": str(reservation.getsockname()[1])}
            result = subprocess.run(
                [sys.executable, "-m", "worker.server"],
                input="78" * 32 + "\n",
                text=True,
                capture_output=True,
                timeout=3,
                env=environment,
            )

        self.assertNotEqual(0, result.returncode)
        self.assertEqual("STARTUP_FAILED worker_port_in_use\n", result.stdout)


if __name__ == "__main__":
    unittest.main()
