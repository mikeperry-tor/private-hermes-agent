"""Controlled HTTP/TLS image destinations; never forwards requests externally."""
import gzip
import io
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ssl
import threading
from PIL import Image

NETWORK_PREFIX = os.environ.get('NETWORK_PREFIX', '10.203')

buffer = io.BytesIO()
Image.new('RGB', (2, 2), 'blue').save(buffer, format='PNG')
PNG = buffer.getvalue()
EVENTS = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Query strings may contain fixture tokens; do not log URLs.

    def do_GET(self):
        if self.path == '/events':
            body, mime, code = json.dumps(EVENTS).encode(), 'application/json', 200
        else:
            EVENTS.append({'path': self.path, 'headers': dict(self.headers)})
            body, mime, code = PNG, 'image/png', 200
            if self.path.startswith('/redirect-private'):
                self.send_response(302)
                self.send_header('Location', f'http://{NETWORK_PREFIX}.83.3:8080/private-hop')
                self.end_headers()
                return
            if self.path.startswith('/redirect-other'):
                self.send_response(302)
                self.send_header('Location', 'http://other.test:8080/other-hop')
                self.end_headers()
                return
            if self.path.startswith('/redirect-same'):
                self.send_response(302)
                self.send_header('Location', '/image')
                self.end_headers()
                return
            if self.path.startswith('/loop'):
                self.send_response(302)
                self.send_header('Location', '/loop')
                self.end_headers()
                return
            if self.path.startswith('/stream-huge'):
                self.send_response(200)
                self.send_header('Content-Type', 'image/png')
                self.end_headers()
                try:
                    for _ in range(26):
                        self.wfile.write(b'x' * (1024 * 1024))
                except (BrokenPipeError, ConnectionResetError):
                    pass
                return
            if self.path.startswith('/active'):
                body = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
                mime = 'image/svg+xml'
            if self.path.startswith('/false-type'):
                body = b'<html><script>alert(1)</script></html>'
            if self.path.startswith('/huge'):
                self.send_response(200)
                self.send_header('Content-Length', str(26 * 1024 * 1024))
                self.end_headers()
                return
            if self.path == '/catalog/plugins.json':
                body = json.dumps([{'name': 'canary-plugin', 'repo': 'https://github.com/example/canary'}]).encode()
                mime = 'application/json; charset=utf-8'
            elif self.path == '/catalog/skills.json':
                raw = json.dumps([{'name': 'canary-skill', 'identifier': 'official/canary-skill'}]).encode()
                body = gzip.compress(raw)
                self.send_response(200)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Encoding', 'gzip')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            elif self.path == '/catalog-redirect/plugins.json':
                self.send_response(302)
                self.send_header('Location', '/catalog/plugins.json')
                self.end_headers()
                return
            elif self.path == '/catalog-bad-type/plugins.json':
                body = b'<html>not json</html>'
                mime = 'text/html'
            elif self.path == '/catalog-bad-encoding/plugins.json':
                body = b'[]'
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Encoding', 'br')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            elif self.path == '/catalog-error/plugins.json':
                body = b'upstream error'
                mime = 'text/plain'
                code = 503
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


for port in (8080, 8337, 8000, 9120):
    server = ThreadingHTTPServer(('0.0.0.0', port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
server = ThreadingHTTPServer(('0.0.0.0', 8443), Handler)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain('/run/test-tls/cert.pem', '/run/test-tls/key.pem')
server.socket = context.wrap_socket(server.socket, server_side=True)
server.serve_forever()
