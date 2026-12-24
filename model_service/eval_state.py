"""Shared resumable evaluation-state I/O and cache validation (schema v2).

State files are explicit, versioned and kind-tagged so ``compare`` and
``realcheck`` can never read or silently migrate each other's caches. A state
file whose envelope is structurally invalid, legacy or foreign is rejected with
``ConfigError`` and is never rewritten or deleted. Individually malformed
entries are not fatal: they are treated as cache misses and are replaced on the
next successful recomputation.
"""

from __future__ import annotations

import json
import math
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TypeGuard

from model_service.errors import ConfigError

STATE_VERSION = 2
DECISIONS = frozenset({"RELEVANT", "IRRELEVANT"})
PTYPES = frozenset({"TASK", "ANNOUNCEMENT"})
ASSIGNMENT_MODES = frozenset({"EXPLICIT", "OPEN", "NONE"})
TASK_TYPES = frozenset({"INTERNAL", "CROSS_VERTICAL"})
COMPARE_ERROR_KINDS = frozenset({"timeout", "invalid_output", "upstream", "contract"})
REALCHECK_ERROR_KINDS = frozenset({"invalid_json", "schema", "timeout", "upstream", "contract"})

_STATE_KEYS = frozenset({"version", "kind", "entries"})


def is_plain_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def is_finite_number(value: object) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def is_nonnegative_latency(value: object) -> TypeGuard[int]:
    return is_plain_int(value) and value >= 0


def is_string_list(value: object) -> TypeGuard[list[str]]:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _reject_constant(value: str) -> Any:
    raise ValueError(f"invalid JSON constant: {value}")


def _parse_finite_float(value: str) -> float:
    try:
        parsed = float(value)
    except (ValueError, OverflowError) as error:
        raise ValueError("invalid JSON number") from error
    if not is_finite_number(parsed):
        raise ValueError("non-finite JSON number")
    return parsed


def load_entries(path: Path, *, kind: str, label: str) -> dict[str, Any]:
    """Load one v2 state file, preserving malformed dict entries for recompute."""
    if not path.exists():
        return {}
    try:
        raw = json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=_reject_constant,
            parse_float=_parse_finite_float,
        )
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as error:
        raise ConfigError(f"{label} state file is unreadable") from error
    if (
        not isinstance(raw, dict)
        or set(raw) != _STATE_KEYS
        or not is_plain_int(raw.get("version"))
        or raw.get("version") != STATE_VERSION
        or raw.get("kind") != kind
        or not isinstance(raw.get("entries"), dict)
    ):
        raise ConfigError(f"{label} state file has an invalid shape")
    entries: dict[str, Any] = {}
    for key, value in raw["entries"].items():
        if isinstance(key, str) and isinstance(value, dict):
            entries[key] = value
    return entries


def _write_state_file(
    path: Path, payload: Mapping[str, Any], *, error_message: str
) -> None:
    """Write one JSON document atomically through a unique sibling temp file.

    A unique temporary name lets concurrent writers in separate processes save
    without sharing the same ``.tmp`` file. The final replace is atomic, so a
    crashed or interrupted writer never leaves a partially written state file;
    concurrent writers still resolve last-writer-wins, so use one state file per
    active run.
    """
    temporary: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                    allow_nan=False,
                )
            )
        temporary.replace(path)
    except (OSError, TypeError, ValueError) as error:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        raise ConfigError(error_message) from error


def save_entries(
    path: Path,
    entries: Mapping[str, Any],
    *,
    kind: str,
    label: str,
) -> None:
    _write_state_file(
        path,
        {"version": STATE_VERSION, "kind": kind, "entries": entries},
        error_message=f"{label} state file is not writable",
    )


def _valid_decisions(value: object, expected_ids: set[int]) -> bool:
    if not isinstance(value, list):
        return False
    seen: set[int] = set()
    for item in value:
        if not isinstance(item, dict):
            return False
        if set(item) != {"message_id", "decision"}:
            return False
        message_id = item.get("message_id")
        decision = item.get("decision")
        if not is_plain_int(message_id) or message_id in seen:
            return False
        if not isinstance(decision, str) or decision not in DECISIONS:
            return False
        seen.add(message_id)
    return seen == expected_ids


def validate_compare_cached_entry(
    value: object, stage: str, expected_ids: set[int]
) -> dict[str, Any] | None:
    if not isinstance(value, dict) or stage not in {"relevance", "proposals"}:
        return None
    valid = value.get("valid")
    # Failed calls are reported for the current run but never cached, so any
    # persisted failure entry is treated as a cache miss and recomputed.
    if valid is not True or not is_nonnegative_latency(value.get("latency_ms")):
        return None
    if stage == "relevance":
        if set(value) != {"valid", "latency_ms", "decisions"}:
            return None
        if not _valid_decisions(value.get("decisions"), expected_ids):
            return None
        return value
    if set(value) != {"valid", "latency_ms", "proposals"}:
        return None
    proposals = value.get("proposals")
    if not isinstance(proposals, list):
        return None
    for item in proposals:
        if not isinstance(item, dict):
            return None
        if set(item) != {
            "primary_message_id",
            "ptype",
            "assignment_mode",
            "proposed_assignees",
        }:
            return None
        primary = item.get("primary_message_id")
        if not is_plain_int(primary) or primary not in expected_ids:
            return None
        ptype = item.get("ptype")
        if not isinstance(ptype, str) or ptype not in PTYPES:
            return None
        mode = item.get("assignment_mode")
        if not isinstance(mode, str) or mode not in ASSIGNMENT_MODES:
            return None
        assignees = item.get("proposed_assignees")
        if assignees is not None and not is_string_list(assignees):
            return None
    return value


def _valid_realcheck_proposals(value: object, expected_ids: set[int]) -> bool:
    if not isinstance(value, list):
        return False
    for item in value:
        if not isinstance(item, dict):
            return False
        if set(item) != {
            "primary_message_id",
            "ptype",
            "assignment_mode",
            "assignee_count",
            "has_description",
            "people_needed",
            "people_needed_unlimited",
            "task_type",
            "has_suggested_vertical",
            "affected_vertical_count",
            "attribute_count",
        }:
            return False
        primary = item.get("primary_message_id")
        if not is_plain_int(primary) or primary not in expected_ids:
            return False
        ptype = item.get("ptype")
        if not isinstance(ptype, str) or ptype not in PTYPES:
            return False
        mode = item.get("assignment_mode")
        if not isinstance(mode, str) or mode not in ASSIGNMENT_MODES:
            return False
        assignee_count = item.get("assignee_count")
        if not is_plain_int(assignee_count) or assignee_count < 0:
            return False
        if not isinstance(item.get("has_description"), bool):
            return False
        people_needed = item.get("people_needed")
        if people_needed is not None and (
            not is_plain_int(people_needed) or people_needed <= 0
        ):
            return False
        unlimited = item.get("people_needed_unlimited")
        if not is_plain_int(unlimited) or unlimited not in (0, 1):
            return False
        if people_needed is not None and unlimited == 1:
            return False
        task_type = item.get("task_type")
        if not isinstance(task_type, str) or task_type not in TASK_TYPES:
            return False
        if not isinstance(item.get("has_suggested_vertical"), bool):
            return False
        for count_key in ("affected_vertical_count", "attribute_count"):
            count = item.get(count_key)
            if not is_plain_int(count) or count < 0:
                return False
    return True


def validate_realcheck_cached_entry(
    value: object, stage: str, expected_ids: set[int]
) -> dict[str, Any] | None:
    if not isinstance(value, dict) or stage not in {"relevance", "proposals"}:
        return None
    valid = value.get("valid")
    if valid is not True or not is_nonnegative_latency(value.get("latency_ms")):
        return None
    model_version = value.get("model_version")
    if not isinstance(model_version, str) or model_version.strip() == "":
        return None
    if stage == "relevance":
        if set(value) != {"valid", "latency_ms", "model_version", "decisions"}:
            return None
        if not _valid_decisions(value.get("decisions"), expected_ids):
            return None
        return value
    if set(value) != {"valid", "latency_ms", "model_version", "proposals"}:
        return None
    if not _valid_realcheck_proposals(value.get("proposals"), expected_ids):
        return None
    return value


__all__ = [
    "ASSIGNMENT_MODES",
    "COMPARE_ERROR_KINDS",
    "DECISIONS",
    "PTYPES",
    "REALCHECK_ERROR_KINDS",
    "STATE_VERSION",
    "TASK_TYPES",
    "is_finite_number",
    "is_nonnegative_latency",
    "is_plain_int",
    "is_string_list",
    "load_entries",
    "save_entries",
    "validate_compare_cached_entry",
    "validate_realcheck_cached_entry",
]
