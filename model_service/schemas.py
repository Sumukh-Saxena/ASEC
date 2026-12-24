"""Exact wire request/response validation for the model service."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from model_service.errors import OutputError, RequestError

CONTRACT_VERSION = "1"
_FUNCTIONS = {"relevance": "relevance", "proposals": "proposal"}
_ENVELOPE_KEYS = frozenset({"function", "contract_version", "model_id", "prompt_version", "input"})
_RELEVANCE_INPUT_KEYS = frozenset(
    {"bucket_id", "group_handle", "vertical_name", "instructions", "messages"}
)
_RELEVANCE_MESSAGE_KEYS = frozenset(
    {
        "message_id",
        "sender_person_id",
        "sender_name",
        "event_timestamp",
        "reply_to_message_id",
        "masked_content",
        "mention_handles",
    }
)
_PROPOSAL_INPUT_KEYS = frozenset(
    {
        "bucket_id",
        "vertical_name",
        "instructions",
        "candidate_messages",
        "context_messages",
    }
)
_PROPOSAL_MESSAGE_KEYS = frozenset(
    {
        "message_id",
        "sender_name",
        "event_timestamp",
        "reply_reference",
        "content",
        "mention_handles",
    }
)
_DECISION_KEYS = frozenset({"message_id", "decision"})
_PROPOSAL_ITEM_KEYS = frozenset(
    {
        "primary_message_id",
        "ptype",
        "description",
        "assignment_mode",
        "proposed_assignees",
        "people_needed",
        "people_needed_unlimited",
        "task_type",
        "suggested_responsible_vertical",
        "affected_verticals",
        "attributes",
    }
)
_HANDLE_RE = re.compile(r"^@m[0-9]+$")
_HANDLE_SHAPED_RE = re.compile(r"^@m[0-9]+$")

MAX_MESSAGES = 100
MAX_HANDLES = 50
MAX_TEXT = 8000
MAX_SHORT_TEXT = 500
MAX_DESCRIPTION = 2000
MAX_PROPOSALS = 20
MAX_ASSIGNEES = 20
MAX_ATTRIBUTES = 20
MAX_AFFECTED = 20
MAX_PEOPLE = 1000
ALLOWED_DECISIONS = frozenset({"RELEVANT", "IRRELEVANT"})
ALLOWED_PTYPES = frozenset({"TASK", "ANNOUNCEMENT"})
ALLOWED_MODES = frozenset({"EXPLICIT", "OPEN", "NONE"})
ALLOWED_TASK_TYPES = frozenset({"INTERNAL", "CROSS_VERTICAL"})


def _plain_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_object(value: object, error: type[Exception], label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise error(f"{label} must be a JSON object")
    return value


def _exact_keys(
    value: Mapping[str, Any], expected: frozenset[str], error: type[Exception], label: str
) -> None:
    keys = set(value)
    if keys != expected:
        raise error(f"{label} does not match the exact contract keys")


def _text(
    value: object,
    *,
    allow_none: bool,
    allow_blank: bool,
    max_length: int,
    error: type[Exception],
    label: str,
) -> str | None:
    if value is None and allow_none:
        return None
    if not isinstance(value, str):
        raise error(f"{label} must be a string")
    if len(value) > max_length:
        raise error(f"{label} exceeds the length cap")
    if not allow_blank and value.strip() == "":
        raise error(f"{label} must be non-blank")
    return value


def _flags(value: object, *, error: type[Exception], label: str) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_HANDLES:
        raise error(f"{label} must be a bounded array")
    for item in value:
        if not isinstance(item, str) or not _HANDLE_RE.fullmatch(item):
            raise error(f"{label} contains an invalid handle")
    return list(value)


def _validated_relevance_input(raw: object) -> dict[str, Any]:
    data = _require_object(raw, RequestError, "input")
    _exact_keys(data, _RELEVANCE_INPUT_KEYS, RequestError, "input")
    if not _plain_int(data["bucket_id"]):
        raise RequestError("bucket_id must be an integer")
    _text(
        data["group_handle"],
        allow_none=False,
        allow_blank=False,
        max_length=200,
        error=RequestError,
        label="group_handle",
    )
    _text(
        data["vertical_name"],
        allow_none=True,
        allow_blank=False,
        max_length=MAX_SHORT_TEXT,
        error=RequestError,
        label="vertical_name",
    )
    _text(
        data["instructions"],
        allow_none=False,
        allow_blank=False,
        max_length=MAX_TEXT,
        error=RequestError,
        label="instructions",
    )
    messages = data["messages"]
    if not isinstance(messages, list) or len(messages) > MAX_MESSAGES:
        raise RequestError("messages must be a bounded array")
    seen: set[int] = set()
    normalized: list[dict[str, Any]] = []
    for message in messages:
        item = _require_object(message, RequestError, "message")
        _exact_keys(item, _RELEVANCE_MESSAGE_KEYS, RequestError, "message")
        if not _plain_int(item["message_id"]) or item["message_id"] in seen:
            raise RequestError("message_id must be a unique integer")
        seen.add(item["message_id"])
        if item["sender_person_id"] is not None and not _plain_int(item["sender_person_id"]):
            raise RequestError("sender_person_id must be an integer or null")
        if item["reply_to_message_id"] is not None and not _plain_int(item["reply_to_message_id"]):
            raise RequestError("reply_to_message_id must be an integer or null")
        normalized.append(
            {
                "message_id": item["message_id"],
                "sender_person_id": item["sender_person_id"],
                "sender_name": _text(
                    item["sender_name"],
                    allow_none=True,
                    allow_blank=True,
                    max_length=MAX_SHORT_TEXT,
                    error=RequestError,
                    label="sender_name",
                ),
                "event_timestamp": _text(
                    item["event_timestamp"],
                    allow_none=True,
                    allow_blank=True,
                    max_length=MAX_SHORT_TEXT,
                    error=RequestError,
                    label="event_timestamp",
                ),
                "reply_to_message_id": item["reply_to_message_id"],
                "masked_content": _text(
                    item["masked_content"],
                    allow_none=True,
                    allow_blank=True,
                    max_length=MAX_TEXT,
                    error=RequestError,
                    label="masked_content",
                ),
                "mention_handles": _flags(
                    item["mention_handles"], error=RequestError, label="mention_handles"
                ),
            }
        )
    result = dict(data)
    result["messages"] = normalized
    return result


def _validated_proposal_messages(raw: object, label: str) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) > MAX_MESSAGES:
        raise RequestError(f"{label} must be a bounded array")
    normalized: list[dict[str, Any]] = []
    seen: set[int] = set()
    for message in raw:
        item = _require_object(message, RequestError, label)
        _exact_keys(item, _PROPOSAL_MESSAGE_KEYS, RequestError, label)
        if not _plain_int(item["message_id"]) or item["message_id"] in seen:
            raise RequestError("proposal message_id must be a unique integer")
        seen.add(item["message_id"])
        if item["reply_reference"] is not None and not _plain_int(item["reply_reference"]):
            raise RequestError("reply_reference must be an integer or null")
        normalized.append(
            {
                "message_id": item["message_id"],
                "sender_name": _text(
                    item["sender_name"],
                    allow_none=True,
                    allow_blank=True,
                    max_length=MAX_SHORT_TEXT,
                    error=RequestError,
                    label="sender_name",
                ),
                "event_timestamp": _text(
                    item["event_timestamp"],
                    allow_none=True,
                    allow_blank=True,
                    max_length=MAX_SHORT_TEXT,
                    error=RequestError,
                    label="event_timestamp",
                ),
                "reply_reference": item["reply_reference"],
                "content": _text(
                    item["content"],
                    allow_none=True,
                    allow_blank=True,
                    max_length=MAX_TEXT,
                    error=RequestError,
                    label="content",
                ),
                "mention_handles": _flags(
                    item["mention_handles"], error=RequestError, label="mention_handles"
                ),
            }
        )
    return normalized


def _validated_proposal_input(raw: object) -> dict[str, Any]:
    data = _require_object(raw, RequestError, "input")
    _exact_keys(data, _PROPOSAL_INPUT_KEYS, RequestError, "input")
    if not _plain_int(data["bucket_id"]):
        raise RequestError("bucket_id must be an integer")
    _text(
        data["vertical_name"],
        allow_none=True,
        allow_blank=False,
        max_length=MAX_SHORT_TEXT,
        error=RequestError,
        label="vertical_name",
    )
    _text(
        data["instructions"],
        allow_none=False,
        allow_blank=False,
        max_length=MAX_TEXT,
        error=RequestError,
        label="instructions",
    )
    candidates = _validated_proposal_messages(data["candidate_messages"], "candidate_messages")
    if not isinstance(data["context_messages"], list):
        raise RequestError("context_messages must be an array")
    context = _validated_proposal_messages(data["context_messages"], "context_messages")
    result = dict(data)
    result["candidate_messages"] = candidates
    result["context_messages"] = context
    return result


def validate_stage_input(stage: str, raw: object) -> dict[str, Any]:
    """Validate and normalize one stage input object."""
    if stage == "relevance":
        return _validated_relevance_input(raw)
    if stage == "proposals":
        return _validated_proposal_input(raw)
    raise RequestError("unknown stage")


def parse_envelope(
    raw_body: bytes,
    *,
    stage: str,
    expected_prompt_version: str,
) -> dict[str, Any]:
    """Parse and strictly validate one POST body for a stage."""
    if stage not in _FUNCTIONS:
        raise RequestError("unknown stage")
    try:
        decoded = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RequestError("request body is not valid JSON") from error
    envelope = _require_object(decoded, RequestError, "request")
    _exact_keys(envelope, _ENVELOPE_KEYS, RequestError, "request")
    if envelope["function"] != _FUNCTIONS[stage]:
        raise RequestError("function does not match the endpoint")
    if envelope["contract_version"] != CONTRACT_VERSION:
        raise RequestError("unsupported contract version")
    _text(
        envelope["model_id"],
        allow_none=False,
        allow_blank=False,
        max_length=MAX_SHORT_TEXT,
        error=RequestError,
        label="model_id",
    )
    prompt_version = _text(
        envelope["prompt_version"],
        allow_none=False,
        allow_blank=False,
        max_length=200,
        error=RequestError,
        label="prompt_version",
    )
    if prompt_version != expected_prompt_version:
        raise RequestError("prompt_version does not match the loaded prompt")
    return validate_stage_input(stage, envelope["input"])


def parse_model_json(content: str) -> dict[str, Any]:
    """Parse model text as a pure JSON object; no markdown or prose allowed."""
    if not isinstance(content, str) or content.strip() == "":
        raise OutputError("model output is empty")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as error:
        raise OutputError("model output is not valid JSON") from error
    if not isinstance(parsed, dict):
        raise OutputError("model output must be a JSON object")
    return parsed


def validate_model_relevance(raw: object, request_input: Mapping[str, Any]) -> dict[str, Any]:
    data = _require_object(raw, OutputError, "relevance output")
    _exact_keys(data, frozenset({"decisions"}), OutputError, "relevance output")
    decisions = data["decisions"]
    if not isinstance(decisions, list):
        raise OutputError("decisions must be an array")
    messages = request_input.get("messages", [])
    expected_ids = [item["message_id"] for item in messages]
    expected_set = set(expected_ids)
    covered: dict[int, str] = {}
    for item in decisions:
        entry = _require_object(item, OutputError, "decision")
        _exact_keys(entry, _DECISION_KEYS, OutputError, "decision")
        message_id = entry["message_id"]
        decision = entry["decision"]
        if not _plain_int(message_id) or message_id not in expected_set:
            raise OutputError("decision message_id is not in the request")
        if message_id in covered:
            raise OutputError("duplicate decision message_id")
        if decision not in ALLOWED_DECISIONS:
            raise OutputError("decision is outside the allowed vocabulary")
        covered[message_id] = decision
    if set(covered) != expected_set:
        raise OutputError("decisions do not cover every input message")
    ordered = [
        {"message_id": message_id, "decision": covered[message_id]} for message_id in expected_ids
    ]
    return {"decisions": ordered}


def _validate_proposal_item(
    raw: object,
    *,
    candidate_ids: set[int],
    known_handles: set[str],
) -> dict[str, Any]:
    item = _require_object(raw, OutputError, "proposal")
    _exact_keys(item, _PROPOSAL_ITEM_KEYS, OutputError, "proposal")
    primary = item["primary_message_id"]
    if not _plain_int(primary) or primary not in candidate_ids:
        raise OutputError("primary_message_id is not a candidate message id")
    ptype = item["ptype"]
    if ptype not in ALLOWED_PTYPES:
        raise OutputError("invalid ptype")
    description = _text(
        item["description"],
        allow_none=True,
        allow_blank=False,
        max_length=MAX_DESCRIPTION,
        error=OutputError,
        label="description",
    )
    mode = item["assignment_mode"]
    if mode not in ALLOWED_MODES:
        raise OutputError("invalid assignment_mode")
    raw_assignees = item["proposed_assignees"]
    if raw_assignees is None:
        assignees: list[str] | None = None
        tokens: list[str] = []
    else:
        if not isinstance(raw_assignees, list) or len(raw_assignees) > MAX_ASSIGNEES:
            raise OutputError("proposed_assignees must be a bounded array or null")
        tokens = []
        for token in raw_assignees:
            if not isinstance(token, str) or token.strip() == "" or len(token) > MAX_SHORT_TEXT:
                raise OutputError("proposed assignee must be a non-blank bounded string")
            tokens.append(token)
        assignees = tokens
    for token in tokens:
        if _HANDLE_SHAPED_RE.fullmatch(token) and token not in known_handles:
            raise OutputError("assignee mentions an unknown handle")
    people_needed = item["people_needed"]
    if people_needed is not None and (
        not _plain_int(people_needed) or people_needed <= 0 or people_needed > MAX_PEOPLE
    ):
        raise OutputError("people_needed must be a positive bounded integer or null")
    unlimited = item["people_needed_unlimited"]
    if not _plain_int(unlimited) or unlimited not in (0, 1):
        raise OutputError("people_needed_unlimited must be 0 or 1")
    if people_needed is not None and unlimited == 1:
        raise OutputError("people_needed conflicts with people_needed_unlimited")
    task_type = item["task_type"]
    if task_type not in ALLOWED_TASK_TYPES:
        raise OutputError("invalid task_type")
    suggested = _text(
        item["suggested_responsible_vertical"],
        allow_none=True,
        allow_blank=False,
        max_length=200,
        error=OutputError,
        label="suggested_responsible_vertical",
    )
    affected_raw = item["affected_verticals"]
    if not isinstance(affected_raw, list) or len(affected_raw) > MAX_AFFECTED:
        raise OutputError("affected_verticals must be a bounded array")
    affected: list[str] = []
    for name in affected_raw:
        if not isinstance(name, str) or name.strip() == "" or len(name) > 200:
            raise OutputError("affected_verticals entries must be non-blank bounded strings")
        affected.append(name)
    attributes_raw = item["attributes"]
    if not isinstance(attributes_raw, list) or len(attributes_raw) > MAX_ATTRIBUTES:
        raise OutputError("attributes must be a bounded array")
    attributes: list[list[str | None]] = []
    attribute_keys: set[str] = set()
    for entry in attributes_raw:
        if not isinstance(entry, list) or len(entry) != 2:
            raise OutputError("attribute must be a two-item array")
        key, value = entry
        if not isinstance(key, str) or key.strip() == "" or len(key) > 200:
            raise OutputError("attribute key must be a non-blank bounded string")
        if key in attribute_keys:
            raise OutputError("duplicate attribute key")
        attribute_keys.add(key)
        if value is not None and (
            not isinstance(value, str) or value.strip() == "" or len(value) > 1000
        ):
            raise OutputError("attribute value must be a non-blank bounded string or null")
        attributes.append([key, value])
    if ptype == "ANNOUNCEMENT":
        if mode != "NONE" or tokens:
            raise OutputError("announcements require assignment_mode NONE and no assignees")
    elif mode == "NONE":
        raise OutputError("tasks cannot use assignment_mode NONE")
    if mode == "EXPLICIT" and not tokens:
        raise OutputError("EXPLICIT requires at least one assignee")
    if mode in {"OPEN", "NONE"} and tokens:
        raise OutputError("OPEN/NONE must not name assignees")
    return {
        "primary_message_id": primary,
        "ptype": ptype,
        "description": description,
        "assignment_mode": mode,
        "proposed_assignees": assignees,
        "people_needed": people_needed,
        "people_needed_unlimited": unlimited,
        "task_type": task_type,
        "suggested_responsible_vertical": suggested,
        "affected_verticals": affected,
        "attributes": attributes,
    }


def validate_model_proposals(raw: object, request_input: Mapping[str, Any]) -> dict[str, Any]:
    data = _require_object(raw, OutputError, "proposal output")
    _exact_keys(data, frozenset({"proposals"}), OutputError, "proposal output")
    proposals = data["proposals"]
    if not isinstance(proposals, list) or len(proposals) > MAX_PROPOSALS:
        raise OutputError("proposals must be a bounded array")
    candidate_ids = {item["message_id"] for item in request_input.get("candidate_messages", [])}
    known_handles: set[str] = set()
    for key in ("candidate_messages", "context_messages"):
        for message in request_input.get(key, []):
            known_handles.update(message.get("mention_handles", ()))
    validated = [
        _validate_proposal_item(item, candidate_ids=candidate_ids, known_handles=known_handles)
        for item in proposals
    ]
    return {"proposals": validated}


def build_response(
    *,
    stage: str,
    validated_output: Mapping[str, Any],
    model_id: str,
    model_version: str,
    prompt_version: str,
) -> dict[str, Any]:
    for label, value in (
        ("model_id", model_id),
        ("model_version", model_version),
        ("prompt_version", prompt_version),
    ):
        if not isinstance(value, str) or value.strip() == "" or value != value.strip():
            raise OutputError(f"{label} must be a non-blank trimmed string")
    if stage == "relevance":
        return {
            "model_id": model_id,
            "model_version": model_version,
            "prompt_version": prompt_version,
            "decisions": validated_output["decisions"],
        }
    return {
        "model_id": model_id,
        "model_version": model_version,
        "prompt_version": prompt_version,
        "proposals": validated_output["proposals"],
    }


def relevance_format_schema() -> dict[str, Any]:
    """Ollama JSON-schema format for the relevance model output."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["decisions"],
        "properties": {
            "decisions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["message_id", "decision"],
                    "properties": {
                        "message_id": {"type": "integer"},
                        "decision": {"type": "string", "enum": ["RELEVANT", "IRRELEVANT"]},
                    },
                },
            }
        },
    }


def proposal_format_schema() -> dict[str, Any]:
    """Ollama JSON-schema format for the proposal model output."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["proposals"],
        "properties": {
            "proposals": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": sorted(_PROPOSAL_ITEM_KEYS),
                    "properties": {
                        "primary_message_id": {"type": "integer"},
                        "ptype": {"type": "string", "enum": ["TASK", "ANNOUNCEMENT"]},
                        "description": {"type": ["string", "null"]},
                        "assignment_mode": {
                            "type": "string",
                            "enum": ["EXPLICIT", "OPEN", "NONE"],
                        },
                        "proposed_assignees": {
                            "type": ["array", "null"],
                            "items": {"type": "string"},
                        },
                        "people_needed": {"type": ["integer", "null"]},
                        "people_needed_unlimited": {"type": "integer", "enum": [0, 1]},
                        "task_type": {
                            "type": "string",
                            "enum": ["INTERNAL", "CROSS_VERTICAL"],
                        },
                        "suggested_responsible_vertical": {"type": ["string", "null"]},
                        "affected_verticals": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "attributes": {
                            "type": "array",
                            "items": {
                                "type": "array",
                                "minItems": 2,
                                "maxItems": 2,
                                "items": {"type": ["string", "null"]},
                            },
                        },
                    },
                },
            }
        },
    }


def _constrain_format_schema(
    schema: dict[str, Any], stage: str, input_payload: Mapping[str, Any] | None
) -> dict[str, Any]:
    if input_payload is None:
        return schema
    if stage == "relevance":
        ids = [
            item["message_id"]
            for item in input_payload.get("messages", [])
            if _plain_int(item.get("message_id"))
        ]
        decisions_schema = schema["properties"]["decisions"]
        decisions_schema["minItems"] = len(ids)
        decisions_schema["maxItems"] = len(ids)
        if ids:
            decisions_schema["items"]["properties"]["message_id"]["enum"] = ids
        return schema
    candidate_ids = [
        item["message_id"]
        for item in input_payload.get("candidate_messages", [])
        if _plain_int(item.get("message_id"))
    ]
    proposals_schema = schema["properties"]["proposals"]
    proposals_schema["maxItems"] = len(candidate_ids)
    if candidate_ids:
        proposals_schema["items"]["properties"]["primary_message_id"]["enum"] = candidate_ids
    return schema


def stage_format_schema(
    stage: str, input_payload: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    if stage == "relevance":
        return _constrain_format_schema(relevance_format_schema(), stage, input_payload)
    if stage == "proposals":
        return _constrain_format_schema(proposal_format_schema(), stage, input_payload)
    raise RequestError("unknown stage")
