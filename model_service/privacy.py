"""Standalone privacy boundary for local direct-to-Engine model requests.

This module is deliberately independent of backend application modules. The
masking shapes mirror ``backend/masking.py`` and the raw Discord identifier
rejection mirrors ``backend/ai/http_client.py``; ``model_service`` stays a
stdlib-only standalone service. Sanitization always returns derived request
data and never mutates source datasets or buckets (NFR-SEC-04, EIR-03,
NFR-SEC-05, DR-03).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from model_service.errors import ConfigError, UnsafeRequestError

PHONE_PLACEHOLDER = "[PHONE]"
EMAIL_PLACEHOLDER = "[EMAIL]"
ROLL_NO_PLACEHOLDER = "[ROLL_NO]"
GOV_ID_PLACEHOLDER = "[GOV_ID]"
DISCORD_ID_PLACEHOLDER = "[DISCORD_ID]"

_Replacement = str | Callable[[re.Match[str]], str]

_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE_PATTERN = re.compile(
    r"(?<![0-9])(?:\+?91[ \t\u00a0-]*|0[ \t\u00a0.\-]?)?"
    r"\(?[6-9][0-9]{4}\)?[ \t\u00a0]*(?:-[ \t\u00a0]*)?[0-9]{5}(?![0-9])"
)
_ROLL_NO_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])[BMPbmp][0-9]{2}[A-Za-z]+[0-9]+(?![A-Za-z0-9])"
)
_SEP = r"[ \t\u00a0.\-]"
_INTERNATIONAL_PHONE = re.compile(
    r"(?<![0-9])\+(?:" + _SEP + r"?[0-9]){8,14}(?![0-9])"
)
_INDIAN_PHONE_PREFIXED = re.compile(
    r"(?<![0-9])(?:\+91|91|0)" + _SEP + r"?[6-9](?:" + _SEP + r"?[0-9]){9}(?![0-9])"
)
_INDIAN_PHONE_BARE = re.compile(r"(?<![0-9])[6-9](?:" + _SEP + r"?[0-9]){9}(?![0-9])")
_AADHAAR_PATTERN = re.compile(
    r"(?<![0-9])(?:[2-9][0-9]{11}|[2-9][0-9]{3}[ \-][0-9]{4}[ \-][0-9]{4})(?![0-9])"
)
_PAN_PATTERN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{5}[0-9]{4}[A-Z](?![A-Za-z0-9])")

_RAW_IDENTIFIER_PATTERNS = (
    re.compile(r"<@!?\d+>"),
    re.compile(r"<@&\d+>"),
    re.compile(r"<#\d+>"),
    re.compile(r":[A-Za-z_][A-Za-z0-9_]*:\d+"),
)


def _indian_flexible(match: re.Match[str]) -> str:
    runs = re.findall(r"[0-9]+", match.group(0))
    if runs and max(len(run) for run in runs) <= 5:
        return PHONE_PLACEHOLDER
    return match.group(0)


# Same order and shapes as backend/masking.py; the parity test asserts this.
_REPLACEMENTS: tuple[tuple[re.Pattern[str], _Replacement], ...] = (
    (_EMAIL_PATTERN, EMAIL_PLACEHOLDER),
    (_ROLL_NO_PATTERN, ROLL_NO_PLACEHOLDER),
    (_PHONE_PATTERN, PHONE_PLACEHOLDER),
    (_INTERNATIONAL_PHONE, PHONE_PLACEHOLDER),
    (_INDIAN_PHONE_PREFIXED, _indian_flexible),
    (_INDIAN_PHONE_BARE, _indian_flexible),
    (_AADHAAR_PATTERN, GOV_ID_PLACEHOLDER),
    (_PAN_PATTERN, GOV_ID_PLACEHOLDER),
)
_PII_RULES = _REPLACEMENTS


def mask_pii(text: str) -> str:
    """Mask PII shapes before an AI call; the input string is not modified."""
    masked = text
    for pattern, replacement in _REPLACEMENTS:
        masked = pattern.sub(replacement, masked)
    return masked


def has_raw_discord_identifier(text: str) -> bool:
    return any(pattern.search(text) for pattern in _RAW_IDENTIFIER_PATTERNS)


def redact_text(text: str) -> str:
    """Mask PII and replace raw Discord identifiers for stored/rendered text."""
    redacted = mask_pii(text)
    for pattern in _RAW_IDENTIFIER_PATTERNS:
        redacted = pattern.sub(DISCORD_ID_PLACEHOLDER, redacted)
    return redacted


def _sanitize_text(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    masked = mask_pii(value)
    if has_raw_discord_identifier(masked):
        raise UnsafeRequestError(f"{label} still contains a raw Discord identifier")
    return masked


def _sanitize_preserved_text(value: str, label: str) -> str:
    if has_raw_discord_identifier(value):
        raise UnsafeRequestError(f"{label} still contains a raw Discord identifier")
    return value


def _copy_handles(value: object, label: str) -> object:
    if not isinstance(value, list):
        return value
    for handle in value:
        if isinstance(handle, str):
            _sanitize_preserved_text(handle, label)
    return list(value)


def _sanitize_relevance_message(message: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(message)
    result["sender_name"] = _sanitize_text(message.get("sender_name"), "sender_name")
    result["event_timestamp"] = _sanitize_text(
        message.get("event_timestamp"), "event_timestamp"
    )
    result["masked_content"] = _sanitize_text(message.get("masked_content"), "masked_content")
    if "mention_handles" in message:
        result["mention_handles"] = _copy_handles(
            message.get("mention_handles"), "mention_handle"
        )
    return result


def _sanitize_proposal_message(message: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(message)
    result["sender_name"] = _sanitize_text(message.get("sender_name"), "sender_name")
    result["event_timestamp"] = _sanitize_text(
        message.get("event_timestamp"), "event_timestamp"
    )
    result["content"] = _sanitize_text(message.get("content"), "content")
    if "mention_handles" in message:
        result["mention_handles"] = _copy_handles(
            message.get("mention_handles"), "mention_handle"
        )
    return result


def _sanitize_relevance_input(payload: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(payload)
    result["vertical_name"] = _sanitize_text(payload.get("vertical_name"), "vertical_name")
    result["instructions"] = _sanitize_text(payload.get("instructions"), "instructions")
    if "group_handle" in payload and isinstance(payload.get("group_handle"), str):
        result["group_handle"] = _sanitize_preserved_text(
            payload["group_handle"], "group_handle"
        )
    messages = payload.get("messages")
    if isinstance(messages, list):
        result["messages"] = [
            _sanitize_relevance_message(message) if isinstance(message, Mapping) else message
            for message in messages
        ]
    return result


def _sanitize_proposal_input(payload: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(payload)
    result["vertical_name"] = _sanitize_text(payload.get("vertical_name"), "vertical_name")
    result["instructions"] = _sanitize_text(payload.get("instructions"), "instructions")
    for key in ("candidate_messages", "context_messages"):
        messages = payload.get(key)
        if isinstance(messages, list):
            result[key] = [
                _sanitize_proposal_message(message)
                if isinstance(message, Mapping)
                else message
                for message in messages
            ]
    return result


def sanitize_request(stage: str, input_payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return a masked, identifier-free copy of one local stage request."""
    if stage == "relevance":
        return _sanitize_relevance_input(input_payload)
    if stage == "proposals":
        return _sanitize_proposal_input(input_payload)
    raise ConfigError("stage must be relevance or proposals")


__all__ = [
    "DISCORD_ID_PLACEHOLDER",
    "EMAIL_PLACEHOLDER",
    "GOV_ID_PLACEHOLDER",
    "PHONE_PLACEHOLDER",
    "ROLL_NO_PLACEHOLDER",
    "has_raw_discord_identifier",
    "mask_pii",
    "redact_text",
    "sanitize_request",
]
