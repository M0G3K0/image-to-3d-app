import http.client
import threading
import time
import unittest

from worker.server import CONTRACT_VERSION, create_server


class ShutdownTest(unittest.TestCase):
    def setUp(self):
        self.secret = b'0123456789abcdef0123456789abcdef'
        self.server = create_server(self.secret)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        if self.thread.is_alive():
            self.server.shutdown()
            self.thread.join(timeout=1)
        self.server.server_close()

    def post_shutdown(self, token=None, version=CONTRACT_VERSION):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        try:
            headers = {'X-Contract-Version': version}
            if token is not None:
                headers['X-Worker-Token'] = token
            connection.request('POST', '/shutdown', headers=headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_shutdown_request_requires_the_startup_secret(self):
        status, _ = self.post_shutdown(token='wrong')

        self.assertEqual(403, status)
        self.assertTrue(self.thread.is_alive())

    def test_shutdown_request_requires_the_current_contract(self):
        status, _ = self.post_shutdown(token=self.secret.hex(), version='3')

        self.assertEqual(409, status)
        self.assertTrue(self.thread.is_alive())

    def test_authenticated_shutdown_is_acknowledged_then_server_stops(self):
        status, body = self.post_shutdown(token=self.secret.hex())

        self.assertEqual(202, status)
        self.assertIn(b'stopping', body)
        self.thread.join(timeout=2)
        self.assertFalse(self.thread.is_alive())


if __name__ == '__main__':
    unittest.main()
