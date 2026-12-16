"""HTTP liveness, readiness and metrics endpoints for the worker."""

from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from prometheus_client import CONTENT_TYPE_LATEST, generate_latest


def serve(host: str, port: int, *, alive: Callable[[], bool],
          ready: Callable[[], bool]) -> ThreadingHTTPServer:
    """Serve /health, /ready and /metrics on a background thread."""

    class Probes(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/metrics":
                self._send(200, generate_latest(), CONTENT_TYPE_LATEST)
            elif self.path in ("/health", "/ready"):
                ok = (alive if self.path == "/health" else ready)()
                body = b'{"status":"ok"}' if ok else b'{"status":"unavailable"}'
                self._send(200 if ok else 503, body, "application/json")
            else:
                self._send(404, b"", "text/plain")

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass  # probes are too frequent to log

    server = ThreadingHTTPServer((host, port), Probes)
    Thread(target=server.serve_forever, daemon=True, name="probes").start()
    return server
