import hashlib
import hmac
import http.client
import threading
import subprocess
import sys
import unittest

from worker.server import CONTRACT_VERSION, create_server


class HandshakeTest(unittest.TestCase):
    def setUp(self):
        self.secret = b'0123456789abcdef0123456789abcdef'
        self.server = create_server(self.secret)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, version=CONTRACT_VERSION, challenge='ab' * 32):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        self.addCleanup(connection.close)
        connection.request('GET', '/handshake', headers={'X-Contract-Version': version, 'X-Challenge': challenge})
        return connection.getresponse()

    def test_互換版に秘密値で署名した応答を返す(self):
        response = self.request()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader('X-Contract-Version'), CONTRACT_VERSION)
        expected = hmac.new(self.secret, (CONTRACT_VERSION + ':' + 'ab' * 32).encode(), hashlib.sha256).hexdigest()
        self.assertEqual(response.getheader('X-Worker-Proof'), expected)

    def test_異なる契約版を拒否する(self):
        self.assertEqual(self.request(version='1').status, 409)

    def test_不正なチャレンジを拒否する(self):
        self.assertEqual(self.request(challenge='bad').status, 400)

    def test_異なるパスを受け付けない(self):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        self.addCleanup(connection.close)
        connection.request('GET', '/other')
        self.assertEqual(connection.getresponse().status, 404)

    def test_起動時の秘密値が不正なら停止する(self):
        result = subprocess.run(
            [sys.executable, '-m', 'worker.server'], input='not-a-secret\n',
            text=True, capture_output=True, timeout=3,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, 'STARTUP_FAILED invalid_worker_configuration\n')
        self.assertNotIn('not-a-secret', result.stderr)
