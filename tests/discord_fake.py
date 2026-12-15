"""Loopback-only fake Discord HTTP servers for tests (no external network).

Every test that needs a real HTTP client talks to a stdlib server bound to
``127.0.0.1`` on an ephemeral port. The server records the request line, path
and headers so a test can assert what the client sent without inspecting any
secret in a log. Request bodies are recorded only for assertions inside the
test process and are never printed.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

Responder = Callable[["FakeRequest"], tuple[int, Mapping[str, str], bytes]]


class _LoopbackServer(ThreadingHTTPServer):
    """A threaded server with a listen backlog deep enough for load tests.

    The stdlib default backlog is 5 pending connections; the concurrent OTP
    load test opens 50 at once, and a refused connect would surface as a
    transport failure rather than the convergence the test is about.
    """

    request_queue_size = 128


@dataclass(frozen=True)
class FakeRequest:
    method: str
    path: str
    headers: Mapping[str, str]
    body: bytes


@dataclass
class DiscordLoopback:
    """A stdlib HTTP server whose answer is supplied by ``responder``."""

    responder: Responder
    requests: list[FakeRequest] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length else b""
                request = FakeRequest(
                    method=self.command,
                    path=self.path,
                    headers={key.lower(): value for key, value in self.headers.items()},
                    body=body,
                )
                with outer._lock:
                    outer.requests.append(request)
                status, headers, payload = outer.responder(request)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if payload:
                    self.wfile.write(payload)

            do_GET = _handle
            do_POST = _handle

            def log_message(self, _format: str, *args: object) -> None:
                return

        self._server = _LoopbackServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> DiscordLoopback:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def snapshot(self) -> list[FakeRequest]:
        with self._lock:
            return list(self.requests)


def json_response(
    status: int, payload: object = None, *, headers: Mapping[str, str] | None = None
) -> tuple[int, Mapping[str, str], bytes]:
    """A JSON answer for a :class:`DiscordLoopback` responder."""
    body = json.dumps({} if payload is None else payload).encode("utf-8")
    merged = {"Content-Type": "application/json"}
    if headers is not None:
        merged.update(headers)
    return status, merged, body


def body_json(request: FakeRequest) -> Any:
    """Decode a recorded request body inside a test assertion."""
    return json.loads(request.body.decode("utf-8"))
