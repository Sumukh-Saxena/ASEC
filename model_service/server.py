"""Small stdlib HTTP server exposing the backend's AI wire contract."""

from __future__ import annotations

import hmac
import json
import logging
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from model_service.config import Settings
from model_service.engine import Engine
from model_service.errors import (
    OutputError,
    RequestError,
    UpstreamFailure,
    UpstreamTimeout,
)
from model_service.schemas import parse_envelope

logger = logging.getLogger("model_service")
_STAGE_PATHS = {"/v1/relevance": "relevance", "/v1/proposals": "proposals"}


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True


def _json_bytes(payload: object) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def create_server(settings: Settings) -> ThreadingHTTPServer:
    """Build the HTTP server; prompt loading and settings fail at startup."""
    engine = Engine(settings)
    logger.info(
        "model_service start mode=%s model_id=%s prompt_version=%s",
        settings.mode,
        settings.model_id,
        settings.prompt_version,
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _send_json(self, status: int, payload: object) -> None:
            raw = _json_bytes(payload)
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except OSError:
                return

        def _authorized(self) -> bool:
            if settings.api_key is None:
                return True
            header = self.headers.get("Authorization", "")
            prefix = "Bearer "
            if not header.startswith(prefix):
                return False
            supplied = header[len(prefix) :]
            return hmac.compare_digest(supplied, settings.api_key)

        def do_GET(self) -> None:
            if self.path == "/healthz":
                self._send_json(200, {"status": "ok"})
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            started = time.perf_counter()
            stage = _STAGE_PATHS.get(self.path)
            count = 0
            status = 500

            def finish() -> None:
                duration_ms = int((time.perf_counter() - started) * 1000)
                logger.info(
                    "model_service request stage=%s status=%s duration_ms=%s"
                    " messages=%s model_id=%s",
                    stage or "unknown",
                    status,
                    duration_ms,
                    count,
                    settings.model_id,
                )

            try:
                if stage is None:
                    status = 404
                    self._send_json(status, {"error": "not found"})
                    return
                raw_length = self.headers.get("Content-Length")
                try:
                    length = int(raw_length, 10) if raw_length is not None else -1
                except ValueError:
                    length = -1
                if length < 0:
                    status = 411
                    self._send_json(status, {"error": "length required"})
                    return
                if length > settings.max_body_bytes:
                    status = 413
                    drain_cap = settings.max_body_bytes * 4 + 65536
                    if 0 < length <= drain_cap:
                        remaining = length
                        while remaining > 0:
                            chunk = self.rfile.read(min(remaining, 16384))
                            if not chunk:
                                break
                            remaining -= len(chunk)
                    self._send_json(status, {"error": "request too large"})
                    self.close_connection = True
                    return
                raw_body = self.rfile.read(length) if length else b""
                if len(raw_body) != length:
                    status = 400
                    self._send_json(status, {"error": "invalid request"})
                    return
                if not self._authorized():
                    status = 401
                    self._send_json(status, {"error": "unauthorized"})
                    return
                try:
                    validated_input = parse_envelope(
                        raw_body,
                        stage=stage,
                        expected_prompt_version=settings.prompt_version,
                    )
                except RequestError:
                    status = 400
                    self._send_json(status, {"error": "invalid request"})
                    return
                if stage == "relevance":
                    count = len(validated_input.get("messages", []))
                else:
                    count = len(validated_input.get("candidate_messages", [])) + len(
                        validated_input.get("context_messages", [])
                    )
                try:
                    response = engine.process(stage, validated_input)
                except OutputError:
                    status = 502
                    self._send_json(status, {"error": "invalid model output"})
                    return
                except UpstreamTimeout:
                    status = 504
                    self._send_json(status, {"error": "model timeout"})
                    return
                except UpstreamFailure:
                    status = 502
                    self._send_json(status, {"error": "model unavailable"})
                    return
                except Exception:
                    status = 500
                    self._send_json(status, {"error": "internal error"})
                    return
                status = 200
                self._send_json(status, response)
            finally:
                finish()

    return _ReusableThreadingHTTPServer((settings.host, settings.port), Handler)
