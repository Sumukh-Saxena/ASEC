"""Model-service configuration from environment variables."""

from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from model_service.errors import ConfigError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9000
DEFAULT_PROMPT_VERSION = "prompt-v2"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen2.5:3b"
DEFAULT_NUM_CTX = 4096
DEFAULT_NUM_PREDICT = 1024
DEFAULT_KEEP_ALIVE = "5m"
DEFAULT_UPSTREAM_TIMEOUT = 60.0
DEFAULT_MAX_BODY_BYTES = 262_144
DEFAULT_FAKE_MODEL_ID = "fake-model"
_PROMPT_VERSION_RE = re.compile(r"^prompt-v[0-9]+[A-Za-z0-9._-]*$")
_PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


@dataclass(frozen=True)
class Settings:
    """Validated immutable settings for one service process."""

    mode: str
    host: str
    port: int
    api_key: str | None
    prompt_version: str
    prompt_dir: Path
    ollama_url: str
    ollama_model: str
    num_ctx: int
    num_predict: int
    keep_alive: str
    upstream_timeout: float
    fake_model_id: str
    max_body_bytes: int

    @property
    def model_id(self) -> str:
        return self.fake_model_id if self.mode == "fake" else self.ollama_model


def _env(env: Mapping[str, str], name: str, default: str) -> str:
    value = env.get(name)
    if value is None:
        return default
    stripped = value.strip()
    return stripped if stripped else default


def _positive_int(name: str, raw: str, *, allow_zero: bool = False) -> int:
    try:
        value = int(raw, 10)
    except ValueError as error:
        raise ConfigError(f"{name} must be an integer") from error
    if allow_zero:
        if value < 0:
            raise ConfigError(f"{name} must be a non-negative integer")
    elif value <= 0:
        raise ConfigError(f"{name} must be a positive integer")
    return value


def _positive_float(name: str, raw: str) -> float:
    try:
        value = float(raw)
    except ValueError as error:
        raise ConfigError(f"{name} must be a positive number") from error
    if not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{name} must be a positive number")
    return value


def load_settings(
    env: Mapping[str, str] | None = None,
    *,
    prompt_dir: Path | None = None,
) -> Settings:
    """Read and validate service settings; messages never echo values."""
    source = os.environ if env is None else env
    mode = _env(source, "MODEL_SERVICE_MODE", "fake").lower()
    if mode not in {"fake", "ollama"}:
        raise ConfigError("MODEL_SERVICE_MODE must be fake or ollama")
    host = _env(source, "MODEL_SERVICE_HOST", DEFAULT_HOST)
    port = _positive_int(
        "MODEL_SERVICE_PORT",
        _env(source, "MODEL_SERVICE_PORT", str(DEFAULT_PORT)),
        allow_zero=True,
    )
    if port > 65535:
        raise ConfigError("MODEL_SERVICE_PORT must be between 0 and 65535")
    prompt_version = _env(source, "MODEL_SERVICE_PROMPT_VERSION", DEFAULT_PROMPT_VERSION)
    if not _PROMPT_VERSION_RE.fullmatch(prompt_version):
        raise ConfigError("MODEL_SERVICE_PROMPT_VERSION has an invalid format")
    raw_key = source.get("MODEL_SERVICE_API_KEY", "")
    api_key = raw_key.strip() or None
    ollama_url = _env(source, "MODEL_SERVICE_OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    ollama_model = _env(source, "MODEL_SERVICE_OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
    num_ctx = _positive_int(
        "MODEL_SERVICE_OLLAMA_NUM_CTX",
        _env(source, "MODEL_SERVICE_OLLAMA_NUM_CTX", str(DEFAULT_NUM_CTX)),
    )
    num_predict = _positive_int(
        "MODEL_SERVICE_OLLAMA_NUM_PREDICT",
        _env(source, "MODEL_SERVICE_OLLAMA_NUM_PREDICT", str(DEFAULT_NUM_PREDICT)),
    )
    keep_alive = _env(source, "MODEL_SERVICE_OLLAMA_KEEP_ALIVE", DEFAULT_KEEP_ALIVE)
    upstream_timeout = _positive_float(
        "MODEL_SERVICE_OLLAMA_TIMEOUT_SECONDS",
        _env(
            source,
            "MODEL_SERVICE_OLLAMA_TIMEOUT_SECONDS",
            str(DEFAULT_UPSTREAM_TIMEOUT),
        ),
    )
    max_body_bytes = _positive_int(
        "MODEL_SERVICE_MAX_BODY_BYTES",
        _env(source, "MODEL_SERVICE_MAX_BODY_BYTES", str(DEFAULT_MAX_BODY_BYTES)),
    )
    fake_model_id = _env(source, "MODEL_SERVICE_FAKE_MODEL_ID", DEFAULT_FAKE_MODEL_ID)
    return Settings(
        mode=mode,
        host=host,
        port=port,
        api_key=api_key,
        prompt_version=prompt_version,
        prompt_dir=prompt_dir if prompt_dir is not None else _PROMPT_DIR,
        ollama_url=ollama_url,
        ollama_model=ollama_model,
        num_ctx=num_ctx,
        num_predict=num_predict,
        keep_alive=keep_alive,
        upstream_timeout=upstream_timeout,
        fake_model_id=fake_model_id,
        max_body_bytes=max_body_bytes,
    )
