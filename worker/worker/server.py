"""Local worker handshake. Execution endpoints are added separately."""

import hashlib
import hmac
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONTRACT_VERSION = '1'


def create_server(secret):
    if not isinstance(secret, bytes) or len(secret) != 32:
        raise ValueError('worker secret must be 32 bytes')

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != '/handshake':
                self.send_error(404)
                return
            if self.headers.get('X-Contract-Version') != CONTRACT_VERSION:
                self.send_response(409)
                self.end_headers()
                return
            challenge = self.headers.get('X-Challenge', '')
            if not re.fullmatch(r'[0-9a-f]{64}', challenge):
                self.send_response(400)
                self.end_headers()
                return
            message = f'{CONTRACT_VERSION}:{challenge}'.encode('ascii')
            proof = hmac.new(secret, message, hashlib.sha256).hexdigest()
            self.send_response(200)
            self.send_header('X-Contract-Version', CONTRACT_VERSION)
            self.send_header('X-Worker-Proof', proof)
            self.end_headers()

        def log_message(self, format, *args):
            # Do not log request headers or credentials.
            pass

    return ThreadingHTTPServer(('127.0.0.1', 0), Handler)


def main():
    try:
        secret = bytes.fromhex(sys.stdin.readline().strip())
        server = create_server(secret)
    except ValueError:
        print('Invalid worker startup secret', file=sys.stderr)
        raise SystemExit(1)
    print(server.server_port, flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
