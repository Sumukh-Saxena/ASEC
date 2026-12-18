"""Test-only loopback fake Ollama upstream and model-service test harness."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


@dataclass
class FakeOllamaResponse:
    status: int = 200
    body: Any = None
    delay: float = 0.0
    content_type: str = "application/json"


class FakeOllama:
    """A tiny loopback Ollama stand-in; it records requests and never logs."""

    def __init__(
        self,
        *,
        models: list[dict[str, Any]] | None = None,
        responder: Callable[[str, str, dict[str, Any] | None], FakeOllamaResponse] | None = None,
    ) -> None:
        self.models = models if models is not None else []
        self.responder = responder
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def _record(self, payload: dict[str, Any] | None) -> None:
                with outer._lock:
                    outer.requests.append(
                        {
                            "method": self.command,
                            "path": self.path,
                            "headers": dict(self.headers),
                            "body": payload,
                        }
                    )

            def _read_json(self) -> dict[str, Any] | None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length else b""
                if not raw:
                    return None
                try:
                    value = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    return None
                return value if isinstance(value, dict) else None

            def _send(self, response: FakeOllamaResponse) -> None:
                if response.delay:
                    time.sleep(response.delay)
                body = response.body
                if isinstance(body, (dict, list)):
                    raw = json.dumps(body).encode("utf-8")
                elif isinstance(body, str):
                    raw = body.encode("utf-8")
                elif body is None:
                    raw = b""
                elif isinstance(body, bytes):
                    raw = body
                else:
                    raw = json.dumps(body).encode("utf-8")
                try:
                    self.send_response(response.status)
                    self.send_header("Content-Type", response.content_type)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    return

            def do_GET(self) -> None:
                self._record(None)
                if outer.responder is not None:
                    reply = outer.responder("GET", self.path, None)
                elif self.path == "/api/tags":
                    reply = FakeOllamaResponse(body={"models": outer.models})
                else:
                    reply = FakeOllamaResponse(status=404, body={"error": "not found"})
                self._send(reply)

            def do_POST(self) -> None:
                payload = self._read_json()
                self._record(payload)
                if outer.responder is not None:
                    reply = outer.responder("POST", self.path, payload)
                else:
                    reply = FakeOllamaResponse(status=404, body={"error": "not found"})
                self._send(reply)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)

    def __enter__(self) -> FakeOllama:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


@contextmanager
def running_model_service(env: Mapping[str, str]) -> Iterator[str]:
    from model_service.config import load_settings
    from model_service.server import create_server

    settings = load_settings(env)
    server = create_server(settings)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def default_prompt_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "model_service" / "prompts"
