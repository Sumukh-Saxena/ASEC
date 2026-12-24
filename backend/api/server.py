"""API app factory, error handlers and the server runner (W2; plan §4.2).

There is one app factory and no module-level app: ``create_app`` takes the
connection factory, the clock and the configuration, validates the
configuration, and builds everything else. Nothing starts a worker, opens a
connection or runs a migration at import or startup time.

The framework and uvicorn are imported here and nowhere else in ``backend``,
and only behind the optional ``api`` extra. A missing extra raises
:class:`backend.api.ApiConfigurationError`, never a bare import error.
"""

from __future__ import annotations

import logging
import secrets
import sqlite3
import time
from collections.abc import Awaitable, Callable
from typing import Any

from backend.ai.factory import describe_ai_status
from backend.api import ApiConfigurationError
from backend.api.errors import (
    MAX_BODY_BYTES,
    ApiError,
    code_for_status,
    error_body,
    status_for,
)
from backend.auth import GoogleTokenVerifier
from backend.config import (
    Config,
    ConfigError,
    load_ai_settings,
    load_api_read_settings,
    load_auth_settings,
    load_dev_login_settings,
    load_discord_integration_settings,
    load_fco_settings,
    load_fest_settings,
    load_festival_id,
    load_idempotency_settings,
    load_production_flag,
    load_readiness_settings,
    load_source_rate_limit_settings,
    load_trusted_proxy_cidrs,
)
from backend.discord_oauth import DiscordOAuthClient
from backend.notification_delivery import OtpSender, OtpSenderNotConfigured
from backend.privacy import PRIVACY_NOTICE_REVIEW_MARKER, load_privacy_notice

#: The optional extra install command; it is a command, not a secret.
API_EXTRA_COMMAND = 'python -m pip install -e ".[dev,api]"'

try:  # the optional extra; a clear configuration error when it is absent
    from fastapi import FastAPI, Request, Response
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse
    from starlette.exceptions import HTTPException as StarletteHTTPException
except ImportError as error:  # pragma: no cover - exercised by a blocked import
    raise ApiConfigurationError(
        "the ASEC API requires the optional 'api' extra; install it with"
        f" `{API_EXTRA_COMMAND}`"
    ) from error

# Only importable once the guarded block above proved the framework is present,
# so it cannot be hoisted above it.
from backend.api.handlers import router  # noqa: E402

logger = logging.getLogger("asec.api")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}


class _UnconfiguredOtpSender:
    """Stands in when no sender is configured; records SENDER_UNCONFIGURED.

    Sign-in must not fail and must not reveal that nothing was sent, so the
    request path behaves exactly like a failed DM (Phase 11 contract).
    """

    def send(self, *, discord_id: str, code: str) -> None:
        raise OtpSenderNotConfigured("OTP sender is not configured")

    def __repr__(self) -> str:
        return "UnconfiguredOtpSender()"


def create_app(
    *,
    connection_factory: Callable[[], sqlite3.Connection],
    now: Callable[[], str],
    config: Config,
    otp_sender: OtpSender | None = None,
    google_token_verifier: GoogleTokenVerifier | None = None,
    discord_oauth_client: DiscordOAuthClient | None = None,
) -> FastAPI:
    """Build the API app. Invalid configuration fails here, before any bind."""
    production = load_production_flag(config)
    auth_settings = load_auth_settings(config)
    fest_settings = load_fest_settings(config)
    discord_integration_settings = load_discord_integration_settings(config)
    dev_login_settings = load_dev_login_settings(config)
    source_rate_limit_settings = load_source_rate_limit_settings(config)
    trusted_proxy_cidrs = load_trusted_proxy_cidrs(config)
    idempotency_settings = load_idempotency_settings(config)
    fco_settings = load_fco_settings(config)
    readiness_settings = load_readiness_settings(config)
    read_settings = load_api_read_settings(config)
    ai_status = describe_ai_status(load_ai_settings(config))
    app = FastAPI(
        title="ASEC API",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.connection_factory = connection_factory
    app.state.now = now
    app.state.config = config
    app.state.production = production
    app.state.auth_settings = auth_settings
    app.state.fest_settings = fest_settings
    app.state.discord_integration_settings = discord_integration_settings
    app.state.dev_login_settings = dev_login_settings
    app.state.google_token_verifier = google_token_verifier
    app.state.discord_oauth_client = discord_oauth_client
    app.state.source_rate_limit_settings = source_rate_limit_settings
    app.state.trusted_proxy_cidrs = trusted_proxy_cidrs
    app.state.idempotency_settings = idempotency_settings
    app.state.fco_settings = fco_settings
    app.state.readiness_settings = readiness_settings
    app.state.database_path = config.get("ASEC_DB_PATH")
    app.state.read_settings = read_settings
    app.state.ai_status = ai_status
    privacy_notice = load_privacy_notice(config)
    if privacy_notice is not None and load_production_flag(config):
        if PRIVACY_NOTICE_REVIEW_MARKER in privacy_notice.text:
            raise ConfigError(
                f"replace the {PRIVACY_NOTICE_REVIEW_MARKER} marker in PRIVACY_NOTICE_FILE"
                " before starting production serve-api"
            )
    app.state.privacy_notice = privacy_notice
    app.state.festival_id = load_festival_id(config)
    app.state.otp_sender = (
        _UnconfiguredOtpSender() if otp_sender is None else otp_sender
    )

    _register_error_handlers(app)
    _register_request_guard(app)
    app.include_router(router)
    return app


def run_server(app: FastAPI, *, host: str, port: int) -> None:
    """Run the app with uvicorn; the only uvicorn import in the backend."""
    import uvicorn

    # Client identity is resolved in our API layer against an explicit CIDR
    # allowlist; Uvicorn must not rewrite the socket peer from forwarded headers.
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info",
        proxy_headers=False,
    )


def _register_request_guard(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_id_and_body_cap(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = secrets.token_hex(8)
        request.state.request_id = request_id
        started = time.monotonic()
        declared = request.headers.get("content-length")
        if declared is not None:
            try:
                too_large = int(declared) > MAX_BODY_BYTES
            except ValueError:
                too_large = True
            if too_large:
                rejected: Response = _error_response(request, "INVALID_REQUEST")
                _log_request(request, rejected.status_code, request_id, started)
                return rejected
        # Cap actual bytes too: a missing or untruthful Content-Length must not
        # let a streamed/chunked request buffer without bound.
        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_BODY_BYTES:
                rejected = _error_response(request, "INVALID_REQUEST")
                _log_request(request, rejected.status_code, request_id, started)
                return rejected
            if chunk:
                chunks.append(chunk)
        raw_body = b"".join(chunks)
        # Cache the exact bytes once: the idempotency digest is over what the
        # client sent, and the framework reads the same cached copy.
        request._body = raw_body
        request.state.raw_body = raw_body
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers.update(SECURITY_HEADERS)
        _log_request(request, response.status_code, request_id, started)
        return response


def _log_request(
    request: Request, status: int, request_id: str, started: float
) -> None:
    """One structured line per request: metadata only, never a value."""
    # ``url.path`` excludes the query string, so a token can never reach the log
    # even if a client wrongly puts one there.
    logger.info(
        "api request method=%s path=%s status=%d request_id=%s actor=%s"
        " duration_ms=%.1f",
        request.method,
        request.url.path,
        status,
        request_id,
        getattr(request.state, "person_id", "-"),
        (time.monotonic() - started) * 1000.0,
    )


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(request, exc.code, exc.payload)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # The framework's detail can echo the rejected input; it is never sent.
        return _error_response(request, "INVALID_REQUEST")

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return _error_response(request, code_for_status(exc.status_code))

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        # Type only: no message, SQL, path, token or code reaches a log line.
        logger.error(
            "api request failed request_id=%s error_type=%s",
            _request_id(request),
            type(exc).__name__,
        )
        return _error_response(request, "INTERNAL_ERROR")


def _request_id(request: Request) -> str:
    value = getattr(request.state, "request_id", None)
    return "-" if value is None else str(value)


def _error_response(
    request: Request,
    code: str,
    payload: dict[str, Any] | None = None,
) -> JSONResponse:
    request_id = _request_id(request)
    return JSONResponse(
        status_code=status_for(code),
        content=error_body(code, request_id, payload),
        headers={"X-Request-ID": request_id, **SECURITY_HEADERS},
    )
