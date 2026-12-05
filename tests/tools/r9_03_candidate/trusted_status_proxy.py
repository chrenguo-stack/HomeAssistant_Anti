"""An authenticated TLS proxy for the isolated status delivery test."""
import base64
from hmac import compare_digest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import ssl
import sys

local_address = "192.0.2.201"
port = 18443
public_host = f"{local_address}:{port}"
directory = Path(sys.argv[1])
credentials = base64.b64encode(b"status-reader:" + (directory / "password").read_bytes().strip()).decode()


class Handler(BaseHTTPRequestHandler):
    timeout = 4

    def do_GET(self):
        self.status_page()

    def do_HEAD(self):
        self.status_page()

    def do_POST(self):
        self.send_error(405)

    def status_page(self):
        if self.headers.get_all("Host") != [public_host]:
            self.send_error(400)
            return
        if self.path != "/":
            self.send_error(404)
            return
        supplied = self.headers.get("Authorization", "")
        if not compare_digest(supplied.encode(), f"Basic {credentials}".encode()):
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Status lab"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        connection = HTTPConnection("127.0.0.1", 18765, timeout=3)
        try:
            connection.request(self.command, "/")
            response = connection.getresponse()
            body = response.read()
            self.send_response(response.status)
            for header in ("Content-Type", "Content-Length", "Cache-Control", "Content-Security-Policy", "X-Content-Type-Options"):
                if (value := response.getheader(header)) is not None:
                    self.send_header(header, value)
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(body)
        finally:
            connection.close()

    def log_message(self, _format, *args):
        pass


with HTTPServer((local_address, port), Handler) as server:
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(directory / "cert.pem", directory / "cert.key")
    with tls.wrap_socket(server.socket, server_side=True) as server.socket:
        server.serve_forever()
