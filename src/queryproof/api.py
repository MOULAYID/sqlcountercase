"""Loopback HTTP API with one disposable subprocess per SQL operation."""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore
from time import monotonic

from ._api_worker import REQUEST_LIMITS
from ._worker_process import WorkerOutcome, run_worker

_ROUTES = {"/v1/compare": "compare", "/v1/replay": "replay"}
_PLAYGROUND = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/playground.css": ("playground.css", "text/css; charset=utf-8"),
    "/playground.js": ("playground.js", "text/javascript; charset=utf-8"),
}
_PLAYGROUND_DIR = Path(__file__).with_name("playground")
_PLAYGROUND_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
_READ_SECONDS = 3
_CONNECTIONS = 8
_WORKERS = 4
_TOO_BUSY = b'{"verdict":"SERVER_BUSY"}'


def _run_worker(operation: str, document: bytes) -> tuple[int, bytes]:
    outcome, body = run_worker(operation, document)
    return {
        WorkerOutcome.RESULT: 200, WorkerOutcome.REJECTED: 422,
        WorkerOutcome.TIMEOUT: 504, WorkerOutcome.UNAVAILABLE: 503,
    }[outcome], body


class _Handler(BaseHTTPRequestHandler):
    server_version = "QueryProof"
    sys_version = ""
    timeout = _READ_SECONDS

    def log_message(self, format, *args):
        # The local API does not log request contents.
        pass

    def _respond(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if content_type.startswith("text/html"):
            self.send_header("Content-Security-Policy", _PLAYGROUND_POLICY)
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        self._respond(code, json.dumps({"verdict": "HTTP_ERROR", "status": code}).encode("ascii"))

    def _valid_host(self) -> bool:
        port = self.server.server_port
        hosts = self.headers.get_all("Host", [])
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            allowed.update(("127.0.0.1", "localhost"))
        return len(hosts) == 1 and hosts[0].lower() in allowed

    def do_GET(self):
        if not self._valid_host():
            self.send_error(400)
            return
        asset = _PLAYGROUND.get(self.path)
        if asset is None:
            self.send_error(404)
            return
        filename, content_type = asset
        try:
            body = (_PLAYGROUND_DIR / filename).read_bytes()
        except OSError:
            self._respond(503, b'{"verdict":"PLAYGROUND_UNAVAILABLE"}')
            return
        self._respond(200, body, content_type)

    do_HEAD = do_GET

    def do_POST(self):
        if not self._valid_host():
            self.send_error(400)
            return
        operation = _ROUTES.get(self.path)
        if operation is None:
            self.send_error(404)
            return
        if "Expect" in self.headers:
            self.send_error(417)
            return
        if "Transfer-Encoding" in self.headers:
            self.send_error(400)
            return
        if ("Content-Encoding" in self.headers or len(self.headers.get_all("Content-Type", [])) != 1
                or self.headers.get_content_type() != "application/json"):
            self.send_error(415)
            return
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            self.send_error(411)
            return
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            self.send_error(400)
            return
        digits = lengths[0].lstrip("0") or "0"
        size = REQUEST_LIMITS[operation]
        if len(digits) > len(str(size)) or int(digits) > size:
            self.send_error(413)
            return
        try:
            document = self._read_body(int(digits))
        except TimeoutError:
            self.connection.settimeout(_READ_SECONDS)
            self.send_error(408)
            return
        if document is None:
            self.send_error(400)
            return
        self.connection.settimeout(_READ_SECONDS)
        if not self.server.worker_slots.acquire(blocking=False):
            self._respond(503, _TOO_BUSY)
            return
        try:
            response = _run_worker(operation, document)
        finally:
            self.server.worker_slots.release()
        self._respond(*response)

    def _read_body(self, length: int) -> bytes | None:
        deadline = monotonic() + _READ_SECONDS
        document = bytearray()
        while len(document) < length:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            self.connection.settimeout(remaining)
            chunk = self.rfile.read1(min(65536, length - len(document)))
            if not chunk:
                return None
            document.extend(chunk)
        return bytes(document)


class _LocalServer(ThreadingHTTPServer):
    daemon_threads = False
    request_queue_size = 8

    def __init__(self, port: int):
        self._slots = BoundedSemaphore(_CONNECTIONS)
        self.worker_slots = BoundedSemaphore(_WORKERS)
        super().__init__(("127.0.0.1", port), _Handler)

    def process_request(self, request, client_address):
        # Bound connections before launching handler threads, including slow uploads.
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, request, client_address):
        # A dropped client must not print request paths or interrupt the server.
        pass


def serve(port: int) -> int:
    """Run the loopback API until interrupted."""
    try:
        with _LocalServer(port) as server:
            print(f"QueryProof API listening on http://127.0.0.1:{server.server_port}", file=sys.stderr,
                  flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except OSError as error:
        print(f"QueryProof API could not listen: {error}", file=sys.stderr)
        return 2
    return 0
