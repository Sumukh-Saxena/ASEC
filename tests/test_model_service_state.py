"""S2 tests: shared resumable state v2 envelope, strict JSON and cache entry validation."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from model_service.errors import ConfigError
from model_service.eval_dataset import write_canonical_dataset
from model_service.eval_state import (
    COMPARE_ERROR_KINDS,
    REALCHECK_ERROR_KINDS,
    STATE_VERSION,
    validate_compare_cached_entry,
    validate_realcheck_cached_entry,
)
from model_service.realcheck import _load_state as load_realcheck_state
from model_service.realcheck import _save_state as save_realcheck_state
from model_service.realcheck import run_realcheck
from model_service.tooling import _load_state as load_compare_state
from model_service.tooling import _save_state as save_compare_state
from model_service.tooling import run_compare

LOADERS: tuple[tuple[str, str, Callable[[Path], dict[str, Any]]], ...] = (
    ("compare", "compare", load_compare_state),
    ("realcheck", "realcheck", load_realcheck_state),
)
SAVERS: tuple[tuple[str, str, Callable[[Path, Mapping[str, Any]], None]], ...] = (
    ("compare", "compare", save_compare_state),
    ("realcheck", "realcheck", save_realcheck_state),
)


def _envelope(kind: str, entries: object) -> dict[str, Any]:
    return {"version": STATE_VERSION, "kind": kind, "entries": entries}


@pytest.mark.parametrize(("label", "kind", "save_state"), SAVERS)
def test_state_writer_writes_exact_v2_envelope_and_roundtrips(
    tmp_path: Path,
    label: str,
    kind: str,
    save_state: Callable[[Path, Mapping[str, Any]], None],
) -> None:
    state = tmp_path / f"{label}.json"
    entries = {"key": {"latency_ms": 5}}
    save_state(state, entries)
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved == _envelope(kind, entries)
    assert set(saved) == {"version", "kind", "entries"}
    assert saved["version"] == 2
    assert type(saved["version"]) is int
    loader = dict((name, func) for name, _, func in LOADERS)[label]
    assert loader(state) == entries
    assert loader(tmp_path / "missing.json") == {}


@pytest.mark.parametrize(("label", "kind", "load_state"), LOADERS)
def test_state_loader_rejects_legacy_and_foreign_envelopes_without_touching_file(
    tmp_path: Path,
    label: str,
    kind: str,
    load_state: Callable[[Path], dict[str, Any]],
) -> None:
    state = tmp_path / f"{label}-invalid.json"
    payloads: list[object] = [
        {"version": 1, "entries": {}},
        {"version": 1, "kind": kind, "entries": {}},
        {"version": 2, "kind": "other" if kind == "compare" else "compare", "entries": {}},
        {"version": 2, "entries": {}},
        {"version": 2, "kind": kind},
        {"version": 2, "kind": kind, "entries": {}, "extra": True},
        {"version": 2, "kind": kind, "entries": []},
        {"version": 2, "kind": kind, "entries": None},
        {"version": True, "kind": kind, "entries": {}},
        {"version": 2.0, "kind": kind, "entries": {}},
        {"version": "2", "kind": kind, "entries": {}},
        {"version": 2, "kind": [kind], "entries": {}},
        [],
        "state",
        None,
    ]
    for payload in payloads:
        state.write_text(json.dumps(payload), encoding="utf-8")
        before = state.read_bytes()
        with pytest.raises(ConfigError, match=f"{label} state file has an invalid shape"):
            load_state(state)
        assert state.read_bytes() == before
        assert [item.name for item in tmp_path.iterdir() if item.is_file()] == [state.name]


@pytest.mark.parametrize(("label", "kind", "load_state"), LOADERS)
@pytest.mark.parametrize(
    "raw",
    [
        "{not valid json",
        '{"version":2,"kind":"KIND","entries":{"k":{"latency_ms":NaN}}}',
        '{"version":2,"kind":"KIND","entries":{"k":{"latency_ms":Infinity}}}',
        '{"version":2,"kind":"KIND","entries":{"k":{"latency_ms":-Infinity}}}',
        '{"version":2,"kind":"KIND","entries":{"k":{"latency_ms":1e400}}}',
        '{"version":2,"kind":"KIND","entries":{"k":{"latency_ms":1e309}}}',
        '{"version":2,"kind":"KIND","entries":{"k":{"latency_ms":-1e400}}}',
    ],
)
def test_state_loader_rejects_non_finite_and_malformed_json_as_unreadable(
    tmp_path: Path,
    label: str,
    kind: str,
    load_state: Callable[[Path], dict[str, Any]],
    raw: str,
) -> None:
    state = tmp_path / f"{label}-unreadable.json"
    text = raw.replace("KIND", kind)
    state.write_text(text, encoding="utf-8")
    before = state.read_bytes()
    with pytest.raises(ConfigError, match=f"{label} state file is unreadable"):
        load_state(state)
    assert state.read_bytes() == before


@pytest.mark.parametrize(("label", "kind", "load_state"), LOADERS)
def test_state_loader_rejects_unreadable_encoding(
    tmp_path: Path,
    label: str,
    kind: str,
    load_state: Callable[[Path], dict[str, Any]],
) -> None:
    state = tmp_path / f"{label}-bytes.json"
    state.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ConfigError, match=f"{label} state file is unreadable"):
        load_state(state)
    assert state.read_bytes() == b"\xff\xfe\x00"


@pytest.mark.parametrize(("label", "kind", "load_state"), LOADERS)
def test_state_loader_ignores_non_dict_entries_and_keeps_malformed_dict_entries(
    tmp_path: Path,
    label: str,
    kind: str,
    load_state: Callable[[Path], dict[str, Any]],
) -> None:
    state = tmp_path / f"{label}-entries.json"
    state.write_text(
        json.dumps(
            _envelope(
                kind,
                {
                    "good": {"latency_ms": 1},
                    "not_object": 5,
                    "list_value": [],
                    "malformed_dict": {"latency_ms": "bad"},
                },
            )
        ),
        encoding="utf-8",
    )
    assert load_state(state) == {
        "good": {"latency_ms": 1},
        "malformed_dict": {"latency_ms": "bad"},
    }


@pytest.mark.parametrize(("label", "kind", "save_state"), SAVERS)
@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), float("-inf")])
def test_state_writer_rejects_non_finite_values_and_removes_temp_file(
    tmp_path: Path,
    label: str,
    kind: str,
    save_state: Callable[[Path, Mapping[str, Any]], None],
    bad_value: float,
) -> None:
    state = tmp_path / f"{label}-state.json"
    with pytest.raises(ConfigError, match=f"{label} state file is not writable"):
        save_state(state, {"key": {"latency_ms": bad_value}})
    assert list(tmp_path.iterdir()) == []


def test_compare_cli_rejects_legacy_state_and_leaves_file_unchanged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from model_service.__main__ import main

    state = tmp_path / "legacy.json"
    state.write_text(json.dumps({"version": 1, "entries": {}}), encoding="utf-8")
    before = state.read_bytes()
    assert main(["compare", "--dry-run", "--state", str(state)]) == 2
    assert "configuration error" in capsys.readouterr().err
    assert state.read_bytes() == before


def _compare_relevance_entry() -> dict[str, Any]:
    return {
        "valid": True,
        "latency_ms": 12,
        "decisions": [{"message_id": 1, "decision": "RELEVANT"}],
    }


def _compare_proposals_entry() -> dict[str, Any]:
    return {
        "valid": True,
        "latency_ms": 3,
        "proposals": [
            {
                "primary_message_id": 1,
                "ptype": "TASK",
                "assignment_mode": "EXPLICIT",
                "proposed_assignees": ["[PHONE]"],
            }
        ],
    }


def _realcheck_relevance_entry() -> dict[str, Any]:
    return {
        "valid": True,
        "latency_ms": 5,
        "model_version": "fake-1",
        "decisions": [{"message_id": 1, "decision": "RELEVANT"}],
    }


def _realcheck_proposals_entry() -> dict[str, Any]:
    return {
        "valid": True,
        "latency_ms": 4,
        "model_version": "fake-1",
        "proposals": [
            {
                "primary_message_id": 1,
                "ptype": "TASK",
                "assignment_mode": "EXPLICIT",
                "assignee_count": 1,
                "has_description": True,
                "people_needed": 2,
                "people_needed_unlimited": 0,
                "task_type": "INTERNAL",
                "has_suggested_vertical": False,
                "affected_vertical_count": 0,
                "attribute_count": 0,
            }
        ],
    }


def test_compare_cache_entry_validators_accept_valid_entries() -> None:
    relevance = _compare_relevance_entry()
    proposals = _compare_proposals_entry()
    assert validate_compare_cached_entry(relevance, "relevance", {1}) == relevance
    assert validate_compare_cached_entry(proposals, "proposals", {1}) == proposals


@pytest.mark.parametrize("error", sorted(COMPARE_ERROR_KINDS))
@pytest.mark.parametrize("stage", ["relevance", "proposals"])
def test_compare_cache_entry_rejects_failed_call_entries(stage: str, error: str) -> None:
    entry = {"valid": False, "latency_ms": 1, "error": error}
    assert validate_compare_cached_entry(entry, stage, {1}) is None


@pytest.mark.parametrize(
    "bad_latency",
    [True, False, 1.0, 0.5, -1, float("nan"), float("inf"), float("-inf"), "1", None],
)
@pytest.mark.parametrize("stage", ["relevance", "proposals"])
def test_compare_cache_entry_rejects_non_plain_nonnegative_latency(
    stage: str, bad_latency: object
) -> None:
    entry = (
        _compare_relevance_entry() if stage == "relevance" else _compare_proposals_entry()
    )
    entry["latency_ms"] = bad_latency
    assert validate_compare_cached_entry(entry, stage, {1}) is None


def test_compare_cache_entry_rejects_bad_decisions_proposals_and_errors() -> None:
    duplicate = _compare_relevance_entry()
    duplicate["decisions"] = [
        {"message_id": 1, "decision": "RELEVANT"},
        {"message_id": 1, "decision": "IRRELEVANT"},
    ]
    assert validate_compare_cached_entry(duplicate, "relevance", {1}) is None
    assert validate_compare_cached_entry(_compare_relevance_entry(), "relevance", {1, 2}) is None
    extra_id = _compare_relevance_entry()
    extra_id["decisions"][0]["message_id"] = 2
    assert validate_compare_cached_entry(extra_id, "relevance", {1}) is None
    bad_decision = _compare_relevance_entry()
    bad_decision["decisions"][0]["decision"] = "MAYBE"
    assert validate_compare_cached_entry(bad_decision, "relevance", {1}) is None
    bad_ptype = _compare_proposals_entry()
    bad_ptype["proposals"][0]["ptype"] = "OTHER"
    assert validate_compare_cached_entry(bad_ptype, "proposals", {1}) is None
    bad_mode = _compare_proposals_entry()
    bad_mode["proposals"][0]["assignment_mode"] = "OTHER"
    assert validate_compare_cached_entry(bad_mode, "proposals", {1}) is None
    bad_assignees = _compare_proposals_entry()
    bad_assignees["proposals"][0]["proposed_assignees"] = ["ok", 3]
    assert validate_compare_cached_entry(bad_assignees, "proposals", {1}) is None
    bad_primary = _compare_proposals_entry()
    bad_primary["proposals"][0]["primary_message_id"] = 2
    assert validate_compare_cached_entry(bad_primary, "proposals", {1}) is None
    bad_error = {"valid": False, "latency_ms": 1, "error": "unknown"}
    assert validate_compare_cached_entry(bad_error, "relevance", {1}) is None
    extra_key = _compare_relevance_entry()
    extra_key["extra"] = 1
    assert validate_compare_cached_entry(extra_key, "relevance", {1}) is None


def test_realcheck_cache_entry_validators_accept_valid_entries() -> None:
    relevance = _realcheck_relevance_entry()
    proposals = _realcheck_proposals_entry()
    assert validate_realcheck_cached_entry(relevance, "relevance", {1}) == relevance
    assert validate_realcheck_cached_entry(proposals, "proposals", {1}) == proposals


@pytest.mark.parametrize("error", sorted(REALCHECK_ERROR_KINDS))
@pytest.mark.parametrize("stage", ["relevance", "proposals"])
def test_realcheck_cache_entry_rejects_failed_call_entries(stage: str, error: str) -> None:
    entry = {
        "valid": False,
        "latency_ms": 1,
        "error": error,
        "model_version": None,
    }
    assert validate_realcheck_cached_entry(entry, stage, {1}) is None


@pytest.mark.parametrize(
    "bad_latency",
    [True, False, 1.0, 0.5, -1, float("nan"), float("inf"), float("-inf"), "1", None],
)
@pytest.mark.parametrize("stage", ["relevance", "proposals"])
def test_realcheck_cache_entry_rejects_non_plain_nonnegative_latency(
    stage: str, bad_latency: object
) -> None:
    entry = (
        _realcheck_relevance_entry() if stage == "relevance" else _realcheck_proposals_entry()
    )
    entry["latency_ms"] = bad_latency
    assert validate_realcheck_cached_entry(entry, stage, {1}) is None


def test_realcheck_cache_entry_rejects_bad_ids_versions_proposals_and_errors() -> None:
    duplicate = _realcheck_relevance_entry()
    duplicate["decisions"] = [
        {"message_id": 1, "decision": "RELEVANT"},
        {"message_id": 1, "decision": "IRRELEVANT"},
    ]
    assert validate_realcheck_cached_entry(duplicate, "relevance", {1}) is None
    assert (
        validate_realcheck_cached_entry(_realcheck_relevance_entry(), "relevance", {1, 2})
        is None
    )
    bad_decision = _realcheck_relevance_entry()
    bad_decision["decisions"][0]["decision"] = "MAYBE"
    assert validate_realcheck_cached_entry(bad_decision, "relevance", {1}) is None
    blank_version = _realcheck_relevance_entry()
    blank_version["model_version"] = " "
    assert validate_realcheck_cached_entry(blank_version, "relevance", {1}) is None
    missing_version = _realcheck_relevance_entry()
    del missing_version["model_version"]
    assert validate_realcheck_cached_entry(missing_version, "relevance", {1}) is None
    bad_error = {
        "valid": False,
        "latency_ms": 1,
        "error": "unknown",
        "model_version": None,
    }
    assert validate_realcheck_cached_entry(bad_error, "relevance", {1}) is None
    bad_primary = _realcheck_proposals_entry()
    bad_primary["proposals"][0]["primary_message_id"] = 2
    assert validate_realcheck_cached_entry(bad_primary, "proposals", {1}) is None
    for field, value in (
        ("ptype", "OTHER"),
        ("assignment_mode", "OTHER"),
        ("assignee_count", -1),
        ("assignee_count", True),
        ("has_description", 1),
        ("people_needed", 0),
        ("people_needed_unlimited", 2),
        ("task_type", "OTHER"),
        ("has_suggested_vertical", "no"),
        ("affected_vertical_count", -1),
        ("attribute_count", -1),
    ):
        item = _realcheck_proposals_entry()
        item["proposals"][0][field] = value
        assert validate_realcheck_cached_entry(item, "proposals", {1}) is None
    conflict = _realcheck_proposals_entry()
    conflict["proposals"][0]["people_needed_unlimited"] = 1
    assert validate_realcheck_cached_entry(conflict, "proposals", {1}) is None
    extra_key = _realcheck_proposals_entry()
    extra_key["proposals"][0]["extra"] = 1
    assert validate_realcheck_cached_entry(extra_key, "proposals", {1}) is None


def test_compare_malformed_entry_is_recomputed_and_repaired_durably(tmp_path: Path) -> None:
    state = tmp_path / "compare-repair.json"
    assert run_compare(dry_run=True, state=str(state), env={}) == 0
    saved = json.loads(state.read_text(encoding="utf-8"))
    first_key = next(iter(saved["entries"]))
    saved["entries"][first_key]["latency_ms"] = "broken"
    state.write_text(json.dumps(saved), encoding="utf-8")
    assert run_compare(dry_run=True, state=str(state), env={}) == 0
    repaired = json.loads(state.read_text(encoding="utf-8"))["entries"][first_key]
    assert type(repaired["latency_ms"]) is int
    assert repaired["latency_ms"] >= 0
    assert repaired["valid"] is True


def _repair_dataset(path: Path) -> Path:
    document = {
        "format": "asec-realcheck-dataset",
        "version": 1,
        "dataset": {"id": "state-repair", "version": "1"},
        "metadata": {
            "vertical_name": "PR",
            "categories": {"supply": {"description": None, "requires_context": False}},
            "roles": {"AH": {"description": None}},
            "relevance_labels": {"ACCEPT": True, "REJECT": False},
            "assignment_modes": {"DIRECT": "EXPLICIT", "ANYONE": "OPEN"},
        },
        "records": [
            {
                "id": "repair-1",
                "date": "2026-01-20",
                "sender": {"id": "41", "role": "AH"},
                "content": "Please set up the synthetic stall",
                "annotations": {
                    "relevance": "ACCEPT",
                    "assignment_mode": "DIRECT",
                    "category": "supply",
                    "label": "synthetic",
                },
                "source": {"file": "state-repair.json", "line": 1},
            }
        ],
    }
    write_canonical_dataset(document, path)
    return path


def test_realcheck_malformed_entry_is_recomputed_and_repaired_durably(tmp_path: Path) -> None:
    dataset = _repair_dataset(tmp_path / "repair.canonical.json")
    state = tmp_path / "realcheck-repair.json"
    assert (
        run_realcheck(
            dataset=str(dataset), dry_run=True, state=str(state), env={}
        )
        == 0
    )
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["version"] == 2
    assert saved["kind"] == "realcheck"
    first_key = next(iter(saved["entries"]))
    saved["entries"][first_key]["latency_ms"] = "broken"
    state.write_text(json.dumps(saved), encoding="utf-8")
    assert (
        run_realcheck(
            dataset=str(dataset), dry_run=True, state=str(state), env={}
        )
        == 0
    )
    repaired = json.loads(state.read_text(encoding="utf-8"))["entries"][first_key]
    assert type(repaired["latency_ms"]) is int
    assert repaired["latency_ms"] >= 0
    assert repaired["valid"] is True
