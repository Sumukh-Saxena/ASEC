"""S4 tests: versioned canonical cache identity and model-version preflight."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import model_service.identity as identity_module
from model_service.__main__ import main
from model_service.config import Settings, load_settings
from model_service.errors import UpstreamFailure, UpstreamTimeout
from model_service.eval_dataset import write_canonical_dataset
from model_service.identity import CACHE_IDENTITY_VERSION, REQUEST_SCHEMA_VERSION, cache_key
from model_service.realcheck import run_realcheck
from model_service.tooling import run_compare
from tests.model_service_helpers import FakeOllama, FakeOllamaResponse

MODEL = "qwen2.5:3b"
OTHER_MODEL = "synthetic-other:1b"
DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64
KEY_SHAPE = re.compile(r"^[0-9a-f]{64}$")
Responder = Callable[[str, str, dict[str, Any] | None], FakeOllamaResponse]


def _settings(**overrides: Any) -> Settings:
    return replace(load_settings({}), **overrides)


def _key_args(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "kind": "compare",
        "settings": _settings(),
        "model_label": "synthetic-label",
        "model_version": DIGEST_A,
        "prompt_hash": "prompt-digest-a",
        "input_payload": {
            "bucket_id": 1,
            "vertical_name": "PR",
            "instructions": "Synthetic instructions A",
            "messages": [{"message_id": 1, "masked_content": "Synthetic content A"}],
        },
        "evaluation": {
            "golden_hash": "golden-a",
            "case_id": "01-synthetic",
            "stage": "relevance",
        },
    }
    payload.update(overrides)
    return payload


def test_cache_key_is_canonical_hex_digest_and_omits_input_text() -> None:
    key = cache_key(**_key_args())
    assert KEY_SHAPE.fullmatch(key)
    assert "synthetic-label" not in key
    assert "Synthetic content A" not in key
    reordered = _key_args()
    reordered["input_payload"] = {
        "messages": [{"masked_content": "Synthetic content A", "message_id": 1}],
        "instructions": "Synthetic instructions A",
        "vertical_name": "PR",
        "bucket_id": 1,
    }
    reordered["evaluation"] = {
        "stage": "relevance",
        "case_id": "01-synthetic",
        "golden_hash": "golden-a",
    }
    assert cache_key(**reordered) == key


def test_cache_key_changes_with_identity_contract_and_request_schema_versions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = cache_key(**_key_args())
    with monkeypatch.context() as patch:
        patch.setattr(identity_module, "CACHE_IDENTITY_VERSION", CACHE_IDENTITY_VERSION + 1)
        assert cache_key(**_key_args()) != base
    with monkeypatch.context() as patch:
        patch.setattr(identity_module, "CONTRACT_VERSION", "next-contract")
        assert cache_key(**_key_args()) != base
    with monkeypatch.context() as patch:
        patch.setattr(identity_module, "REQUEST_SCHEMA_VERSION", REQUEST_SCHEMA_VERSION + "-next")
        assert cache_key(**_key_args()) != base


def _changed_input(field: str, value: object) -> dict[str, Any]:
    payload = dict(_key_args()["input_payload"])
    if field == "content":
        payload["messages"] = [{"message_id": 1, "masked_content": value}]
    else:
        payload[field] = value
    return payload


@pytest.mark.parametrize(
    ("component", "overrides"),
    [
        ("kind", {"kind": "realcheck"}),
        ("mode", {"settings": _settings(mode="ollama")}),
        ("model-label", {"model_label": "other-label"}),
        ("model-version", {"model_version": DIGEST_B}),
        ("prompt-hash", {"prompt_hash": "prompt-digest-b"}),
        ("prompt-version", {"settings": _settings(prompt_version="prompt-v3")}),
        ("num-ctx", {"settings": _settings(num_ctx=2048)}),
        ("num-predict", {"settings": _settings(num_predict=256)}),
        ("keep-alive", {"settings": _settings(keep_alive="10m")}),
        ("timeout", {"settings": _settings(upstream_timeout=90.0)}),
        (
            "masked-request",
            {"input_payload": _changed_input("content", "Synthetic content B")},
        ),
        (
            "instructions",
            {"input_payload": _changed_input("instructions", "Synthetic instructions B")},
        ),
        (
            "evaluation",
            {
                "evaluation": {
                    "golden_hash": "golden-a",
                    "case_id": "02-synthetic",
                    "stage": "relevance",
                }
            },
        ),
    ],
)
def test_cache_key_changes_when_any_identity_component_changes(
    component: str, overrides: dict[str, Any]
) -> None:
    base = cache_key(**_key_args())
    assert cache_key(**_key_args(**overrides)) != base, component


def _valid_responder(digests: Mapping[str, str]) -> Responder:
    def responder(
        method: str, path: str, payload: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(
                body={
                    "models": [
                        {"name": name, "model": name, "digest": digest}
                        for name, digest in digests.items()
                    ]
                }
            )
        if method == "POST" and path == "/api/chat":
            assert payload is not None
            content = payload["messages"][1]["content"]
            start = content.index("DATA_JSON_BEGIN\n") + len("DATA_JSON_BEGIN\n")
            end = content.index("\nDATA_JSON_END", start)
            data = json.loads(content[start:end])
            if "candidate_messages" in data:
                output: dict[str, Any] = {"proposals": []}
            else:
                output = {
                    "decisions": [
                        {"message_id": item["message_id"], "decision": "IRRELEVANT"}
                        for item in data["messages"]
                    ]
                }
            return FakeOllamaResponse(
                body={
                    "model": payload["model"],
                    "message": {"role": "assistant", "content": json.dumps(output)},
                    "done": True,
                }
            )
        return FakeOllamaResponse(status=404, body={"error": "not found"})

    return responder


def _canonical_dataset(path: Path) -> Path:
    document = {
        "format": "asec-realcheck-dataset",
        "version": 1,
        "dataset": {"id": "identity-synthetic", "version": "1"},
        "metadata": {
            "vertical_name": "PR",
            "categories": {"supply": {"description": None, "requires_context": False}},
            "roles": {"AH": {"description": None}},
            "relevance_labels": {"REJECT": False},
            "assignment_modes": {},
        },
        "records": [
            {
                "id": "id-1",
                "date": "2026-01-20",
                "sender": {"id": "41", "role": "AH"},
                "content": "Synthetic identity message",
                "annotations": {"relevance": "REJECT"},
                "source": {"file": "identity-synthetic.json", "line": 1},
            }
        ],
    }
    write_canonical_dataset(document, path)
    return path


def _paths(requests: list[dict[str, Any]]) -> list[str]:
    return [item["path"] for item in requests]


def test_compare_preflights_once_per_model_before_chat_and_omits_labels_from_state(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "compare-preflight.json"
    responder = _valid_responder({MODEL: DIGEST_A, OTHER_MODEL: DIGEST_B})
    with FakeOllama(responder=responder) as upstream:
        assert (
            run_compare(
                models=f"{MODEL},{OTHER_MODEL}",
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        paths = _paths(upstream.requests)
    capsys.readouterr()
    assert paths[:2] == ["/api/tags", "/api/tags"]
    assert paths.count("/api/tags") == 2
    assert paths.count("/api/chat") == 96
    state_text = state.read_text(encoding="utf-8")
    entries = json.loads(state_text)["entries"]
    assert len(entries) == 96
    assert all(KEY_SHAPE.fullmatch(key) for key in entries)
    assert MODEL not in state_text
    assert OTHER_MODEL not in state_text

    with FakeOllama(responder=responder) as upstream:
        assert (
            run_compare(
                models=f"{MODEL},{OTHER_MODEL}",
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        resumed_paths = _paths(upstream.requests)
    capsys.readouterr()
    assert resumed_paths == ["/api/tags", "/api/tags"]
    assert json.loads(state.read_text(encoding="utf-8"))["entries"] == entries


def test_compare_digest_change_re_evaluates_cached_calls(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "compare-digest.json"
    with FakeOllama(responder=_valid_responder({MODEL: DIGEST_A})) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _paths(upstream.requests).count("/api/chat") == 48
    capsys.readouterr()
    first = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(first) == 48

    with FakeOllama(responder=_valid_responder({MODEL: DIGEST_B})) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _paths(upstream.requests) == ["/api/tags"] + ["/api/chat"] * 48
    capsys.readouterr()
    second = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(second) == 96
    assert len(set(second) - set(first)) == 48
    assert all(second[key] == value for key, value in first.items())

    with FakeOllama(responder=_valid_responder({MODEL: DIGEST_B})) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _paths(upstream.requests) == ["/api/tags"]
    capsys.readouterr()
    assert json.loads(state.read_text(encoding="utf-8"))["entries"] == second


def test_compare_dry_run_and_ollama_same_label_never_collide(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "compare-mode.json"
    assert run_compare(models=MODEL, dry_run=True, state=str(state), env={}) == 0
    capsys.readouterr()
    dry_entries = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(dry_entries) == 48

    with FakeOllama(responder=_valid_responder({MODEL: DIGEST_A})) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _paths(upstream.requests) == ["/api/tags"] + ["/api/chat"] * 48
    capsys.readouterr()
    combined = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(combined) == 96
    assert set(dry_entries) < set(combined)
    assert all(combined[key] == value for key, value in dry_entries.items())

    with FakeOllama(responder=_valid_responder({MODEL: DIGEST_A})) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _paths(upstream.requests) == ["/api/tags"]
    capsys.readouterr()
    assert json.loads(state.read_text(encoding="utf-8"))["entries"] == combined


def test_compare_timeout_change_invalidates_dry_run_cache(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "compare-timeout.json"
    assert (
        run_compare(models="fake", dry_run=True, timeout_seconds=5.0, state=str(state), env={})
        == 0
    )
    capsys.readouterr()
    first = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(first) == 48

    assert (
        run_compare(models="fake", dry_run=True, timeout_seconds=5.0, state=str(state), env={})
        == 0
    )
    capsys.readouterr()
    assert json.loads(state.read_text(encoding="utf-8"))["entries"] == first

    assert (
        run_compare(models="fake", dry_run=True, timeout_seconds=7.0, state=str(state), env={})
        == 0
    )
    capsys.readouterr()
    second = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(second) == 96
    assert len(set(second) - set(first)) == 48
    assert all(second[key] == value for key, value in first.items())


def test_compare_preflight_failure_never_writes_state_even_for_later_model(
    tmp_path: Path,
) -> None:
    state = tmp_path / "compare-preflight-failure.json"
    sentinel = {
        "version": 2,
        "kind": "compare",
        "entries": {
            "keep": {
                "valid": True,
                "latency_ms": 1,
                "decisions": [{"message_id": 1, "decision": "RELEVANT"}],
            }
        },
    }
    state.write_text(json.dumps(sentinel), encoding="utf-8")
    before = state.read_bytes()

    # First model resolves; second model is absent from tags. No chat may run
    # and the existing state bytes must stay untouched.
    responder = _valid_responder({MODEL: DIGEST_A})
    with FakeOllama(responder=responder) as upstream:
        with pytest.raises(UpstreamFailure, match="was not found"):
            run_compare(
                models=f"{MODEL},{OTHER_MODEL}",
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
        assert set(_paths(upstream.requests)) == {"/api/tags"}
        assert "/api/chat" not in _paths(upstream.requests)
    assert state.read_bytes() == before
    assert sorted(item.name for item in tmp_path.iterdir()) == [state.name]


@pytest.mark.parametrize("failure", ["http-500", "missing-model", "timeout"])
def test_compare_preflight_failure_modes_propagate_without_state_writes(
    tmp_path: Path, failure: str
) -> None:
    state = tmp_path / f"compare-{failure}.json"
    state.write_text(
        json.dumps({"version": 2, "kind": "compare", "entries": {}}), encoding="utf-8"
    )
    before = state.read_bytes()

    def responder(
        method: str, path: str, payload: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        assert method == "GET" and path == "/api/tags" and payload is None
        if failure == "http-500":
            return FakeOllamaResponse(status=500, body={"error": "synthetic"})
        if failure == "missing-model":
            return FakeOllamaResponse(body={"models": []})
        return FakeOllamaResponse(
            body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST_A}]},
            delay=0.5,
        )

    expected_error = UpstreamTimeout if failure == "timeout" else UpstreamFailure
    with FakeOllama(responder=responder) as upstream:
        with pytest.raises(expected_error):
            run_compare(
                models=MODEL,
                state=str(state),
                timeout_seconds=0.15 if failure == "timeout" else None,
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
        assert _paths(upstream.requests) == ["/api/tags"]
    assert state.read_bytes() == before
    assert sorted(item.name for item in tmp_path.iterdir()) == [state.name]


def test_cli_compare_preflight_failure_exits_one_without_creating_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    state = tmp_path / "cli-preflight-failure.json"

    def responder(
        method: str, path: str, payload: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(status=503, body={"error": "synthetic"})
        raise AssertionError(f"unexpected model request: {method} {path}")

    with FakeOllama(responder=responder) as upstream:
        monkeypatch.setenv("MODEL_SERVICE_OLLAMA_URL", upstream.url)
        code = main(["compare", "--models", MODEL, "--state", str(state)])
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "model_service call failed" in captured.err
    assert not state.exists()


def test_realcheck_digest_change_re_evaluates_cached_calls(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dataset = _canonical_dataset(tmp_path / "identity.canonical.json")
    state = tmp_path / "realcheck-digest.json"
    with FakeOllama(responder=_valid_responder({MODEL: DIGEST_A})) as upstream:
        assert (
            run_realcheck(
                dataset=str(dataset),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _paths(upstream.requests) == ["/api/tags", "/api/chat"]
    capsys.readouterr()
    first = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(first) == 1

    with FakeOllama(responder=_valid_responder({MODEL: DIGEST_A})) as upstream:
        assert (
            run_realcheck(
                dataset=str(dataset),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _paths(upstream.requests) == ["/api/tags"]
    capsys.readouterr()

    with FakeOllama(responder=_valid_responder({MODEL: DIGEST_B})) as upstream:
        assert (
            run_realcheck(
                dataset=str(dataset),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert _paths(upstream.requests) == ["/api/tags", "/api/chat"]
    capsys.readouterr()
    second = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(second) == 2
    assert len(set(second) - set(first)) == 1
    assert all(second[key] == value for key, value in first.items())
    versions = {
        entry["model_version"]
        for entry in second.values()
        if isinstance(entry, dict) and entry.get("valid") is True
    }
    assert versions == {DIGEST_A, DIGEST_B}
    assert all(KEY_SHAPE.fullmatch(key) for key in second)


def test_realcheck_preflights_once_per_model_before_any_chat(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dataset = _canonical_dataset(tmp_path / "identity-models.canonical.json")
    state = tmp_path / "realcheck-preflight.json"
    responder = _valid_responder({MODEL: DIGEST_A, OTHER_MODEL: DIGEST_B})
    with FakeOllama(responder=responder) as upstream:
        assert (
            run_realcheck(
                dataset=str(dataset),
                models=f"{MODEL},{OTHER_MODEL}",
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        paths = _paths(upstream.requests)
    capsys.readouterr()
    assert paths[:2] == ["/api/tags", "/api/tags"]
    assert paths.count("/api/tags") == 2
    assert paths.count("/api/chat") == 2
    entries = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(entries) == 2
    versions = {
        entry["model_version"]
        for entry in entries.values()
        if isinstance(entry, dict) and entry.get("valid") is True
    }
    assert versions == {DIGEST_A, DIGEST_B}


def test_realcheck_preflight_failure_exits_one_and_keeps_state_unchanged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    dataset = _canonical_dataset(tmp_path / "identity-failure.canonical.json")
    state = tmp_path / "realcheck-preflight-failure.json"
    sentinel = {"version": 2, "kind": "realcheck", "entries": {"keep": {"latency_ms": 1}}}
    state.write_text(json.dumps(sentinel), encoding="utf-8")
    before = state.read_bytes()

    def responder(
        method: str, path: str, payload: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(status=500, body={"error": "synthetic"})
        raise AssertionError(f"unexpected model request: {method} {path}")

    with FakeOllama(responder=responder) as upstream:
        with pytest.raises(UpstreamFailure):
            run_realcheck(
                dataset=str(dataset),
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
        monkeypatch.setenv("MODEL_SERVICE_OLLAMA_URL", upstream.url)
        code = main(
            [
                "realcheck",
                "--dataset",
                str(dataset),
                "--models",
                MODEL,
                "--state",
                str(state),
            ]
        )
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "model_service call failed" in captured.err
    assert state.read_bytes() == before
    assert sorted(item.name for item in tmp_path.iterdir()) == [
        "identity-failure.canonical.json",
        state.name,
    ]
