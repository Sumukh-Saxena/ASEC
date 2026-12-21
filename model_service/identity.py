"""Versioned canonical cache identity for resumable local evaluations.

A cached ``compare`` or ``realcheck`` entry is reused only when every input
that can change the model call matches: identity/schema versions, evaluation
kind, mode, model label and resolved model version, prompt version and text
digest, masked request digest, generation configuration/timeout, and
evaluation metadata. The canonical material is hashed, never stored, so state
keys contain no model labels or request text.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from model_service.config import Settings
from model_service.schemas import CONTRACT_VERSION

# Bump whenever canonical key material or hashing changes so entries produced
# under an older identity can never be mistaken for current ones.
CACHE_IDENTITY_VERSION = 1
# Revision of the request/response schema contract paired with CONTRACT_VERSION.
REQUEST_SCHEMA_VERSION = CONTRACT_VERSION
# Deterministic Ollama sampling options used by the backend and the cache key.
GENERATION_TEMPERATURE = 0
GENERATION_SEED = 0


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _canonical_digest(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def cache_key(
    *,
    kind: str,
    settings: Settings,
    model_label: str,
    model_version: str,
    prompt_hash: str,
    input_payload: Mapping[str, Any],
    evaluation: Mapping[str, Any],
) -> str:
    """Hash the complete canonical identity of one cached stage call."""
    material = {
        "identity_version": CACHE_IDENTITY_VERSION,
        "contract_version": CONTRACT_VERSION,
        "request_schema_version": REQUEST_SCHEMA_VERSION,
        "kind": kind,
        "mode": settings.mode,
        "model_label": model_label,
        "model_version": model_version,
        "prompt_version": settings.prompt_version,
        "prompt_hash": prompt_hash,
        "request_digest": _canonical_digest(dict(input_payload)),
        "generation": {
            "temperature": GENERATION_TEMPERATURE,
            "seed": GENERATION_SEED,
            "num_ctx": settings.num_ctx,
            "num_predict": settings.num_predict,
            "keep_alive": settings.keep_alive,
            "timeout_seconds": settings.upstream_timeout,
        },
        "evaluation": dict(evaluation),
    }
    return _canonical_digest(material)


__all__ = [
    "CACHE_IDENTITY_VERSION",
    "GENERATION_SEED",
    "GENERATION_TEMPERATURE",
    "REQUEST_SCHEMA_VERSION",
    "cache_key",
]
