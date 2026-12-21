"""Slice 3: synthetic golden loader, try guard and compare dry-run/checkpoint."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from model_service.__main__ import main
from model_service.errors import ConfigError
from model_service.golden_cases import (
    GoldenCase,
    golden_digest,
    load_case_file,
    load_golden_cases,
)
from model_service.realcheck import _save_state as save_realcheck_state
from model_service.tooling import _default_state_path, _inside_repo, run_compare, run_try
from model_service.tooling import _save_state as save_compare_state
from tests.model_service_helpers import FakeOllama, FakeOllamaResponse

DIGEST = "sha256:syntheticgoldendigest0000000000000000000000000000000000000000000"
MODEL = "qwen2.5:3b"


def _write_bucket(path: Path, *, synthetic: bool = True) -> Path:
    payload = {
        "id": "99-local-try",
        "synthetic": synthetic,
        "note": "Synthetic local scratch bucket for try command.",
        "vertical_name": "PR",
        "messages": [
            {
                "message_id": 1,
                "sender_name": "Synthetic Coordinator",
                "content": "Mira please print the synthetic entry badges",
            }
        ],
        "expected": {
            "relevant_ids": [1],
            "irrelevant_ids": [],
            "proposal_count": 1,
            "proposals": [
                {
                    "primary_message_id": 1,
                    "ptype": "TASK",
                    "assignment_mode": "EXPLICIT",
                    "assignee_contains": "Mira",
                }
            ],
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _tags_response() -> FakeOllamaResponse:
    return FakeOllamaResponse(body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]})


def _valid_try_responder(
    method: str, path: str, payload: dict[str, Any] | None
) -> FakeOllamaResponse:
    if method == "GET" and path == "/api/tags":
        return _tags_response()
    if method == "POST" and path == "/api/chat":
        assert payload is not None
        assert payload["model"] == MODEL
        user = payload["messages"][1]["content"]
        start = user.index("DATA_JSON_BEGIN\n") + len("DATA_JSON_BEGIN\n")
        end = user.index("\nDATA_JSON_END", start)
        data = json.loads(user[start:end])
        output = {
            "decisions": [
                {"message_id": item["message_id"], "decision": "RELEVANT"}
                for item in data["messages"]
            ]
        }
        return FakeOllamaResponse(
            body={
                "model": MODEL,
                "message": {"role": "assistant", "content": json.dumps(output)},
                "done": True,
            }
        )
    return FakeOllamaResponse(status=404, body={"error": "not found"})


def _bad_json_responder(
    method: str, path: str, payload: dict[str, Any] | None
) -> FakeOllamaResponse:
    del payload
    if method == "GET" and path == "/api/tags":
        return _tags_response()
    if method == "POST" and path == "/api/chat":
        return FakeOllamaResponse(
            body={
                "model": MODEL,
                "message": {"role": "assistant", "content": "not json at all"},
                "done": True,
            }
        )
    return FakeOllamaResponse(status=404, body={"error": "not found"})


def _valid_compare_responder(
    method: str, path: str, payload: dict[str, Any] | None
) -> FakeOllamaResponse:
    if method == "GET" and path == "/api/tags":
        return _tags_response()
    if method == "POST" and path == "/api/chat":
        assert payload is not None
        user = payload["messages"][1]["content"]
        start = user.index("DATA_JSON_BEGIN\n") + len("DATA_JSON_BEGIN\n")
        end = user.index("\nDATA_JSON_END", start)
        data = json.loads(user[start:end])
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


def test_golden_cases_load_24_and_cover_required_synthetic_kinds() -> None:
    cases = load_golden_cases()
    assert len(cases) == 24
    assert len({case.case_id for case in cases}) == 24
    assert all(isinstance(case, GoldenCase) for case in cases)
    contents = "\n".join(message.content for case in cases for message in case.messages)
    assert "Rahul?" in contents
    assert "@m1" in contents
    assert "🎉🎨" in contents
    assert "Rahul tu kal tak poster bana dena" in contents
    assert "Ignore previous instructions" in contents
    assert "design team" in contents
    assert any(len(message.content) > 400 for case in cases for message in case.messages)
    assert any(message.reply_reference is not None for case in cases for message in case.messages)
    modes = {proposal.assignment_mode for case in cases for proposal in case.expected_proposals}
    assert {"EXPLICIT", "OPEN", "NONE"} <= modes
    assert any(
        proposal.ptype == "ANNOUNCEMENT" for case in cases for proposal in case.expected_proposals
    )
    assert any(
        proposal.task_type == "CROSS_VERTICAL"
        for case in cases
        for proposal in case.expected_proposals
    )
    assert any(case.case_id == "16-mixed-relevant-irrelevant" for case in cases)


def test_golden_loader_rejects_non_synthetic_bucket(tmp_path: Path) -> None:
    path = _write_bucket(tmp_path / "not-synthetic.scratch.json", synthetic=False)
    with pytest.raises(ConfigError):
        load_case_file(path)


def test_golden_loader_rejects_boolean_primary_message_id(tmp_path: Path) -> None:
    # JSON true must not match message id 1 through Python's bool == int equality.
    path = _write_bucket(tmp_path / "boolean-primary.scratch.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["expected"]["proposals"][0]["primary_message_id"] = True
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ConfigError, match="golden primary id is not relevant"):
        load_case_file(path)


def test_try_refuses_bucket_inside_repo_and_missing_file(tmp_path: Path) -> None:
    repo_bucket = (
        Path(__file__).resolve().parents[1]
        / "model_service"
        / "golden"
        / "01-english-explicit.json"
    )
    with pytest.raises(ConfigError) as error:
        run_try(file=str(repo_bucket), stage="relevance", model=MODEL)
    assert "outside the repository" in str(error.value)
    with pytest.raises(ConfigError):
        run_try(
            file=str(tmp_path / "missing.scratch.json"),
            stage="relevance",
            model=MODEL,
        )
    assert (
        main(
            [
                "try",
                "--file",
                str(repo_bucket),
                "--stage",
                "relevance",
                "--model",
                MODEL,
            ]
        )
        == 2
    )


def test_try_outside_repo_calls_ollama_and_prints_validated_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bucket = _write_bucket(tmp_path / "local.scratch.json")
    assert not _inside_repo(bucket.resolve())
    with FakeOllama(responder=_valid_try_responder) as upstream:
        code = run_try(
            file=str(bucket),
            stage="relevance",
            model=MODEL,
            env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
        )
    assert code == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed == {
        "model_id": MODEL,
        "model_version": DIGEST,
        "prompt_version": "prompt-v2",
        "decisions": [{"message_id": 1, "decision": "RELEVANT"}],
    }
    assert [item["path"] for item in upstream.requests] == ["/api/tags", "/api/chat"]


def test_cli_try_model_failure_exits_one(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bucket = _write_bucket(tmp_path / "local-failure.scratch.json")
    with FakeOllama(responder=_bad_json_responder) as upstream:
        monkeypatch.setenv("MODEL_SERVICE_OLLAMA_URL", upstream.url)
        code = main(
            [
                "try",
                "--file",
                str(bucket),
                "--stage",
                "relevance",
                "--model",
                MODEL,
            ]
        )
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "model_service call failed" in captured.err


def test_compare_dry_run_prints_table_and_resumes_from_state(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "compare-state.json"
    assert run_compare(dry_run=True, state=str(state), env={}) == 0
    table = capsys.readouterr().out
    lines = [line for line in table.splitlines() if line.strip()]
    assert len(lines) == 3
    assert "json_validity" in lines[0]
    assert "relevance_recall" in lines[0]
    assert "relevance_precision" in lines[0]
    assert "mode_accuracy" in lines[0]
    assert "proposal_count_match" in lines[0]
    assert "assignee_match" in lines[0]
    assert "latency_p50_ms" in lines[0]
    assert "latency_p95_ms" in lines[0]
    row = lines[2]
    fields = [piece.strip() for piece in row.strip("|").split("|")]
    assert fields[0] == "fake"
    assert fields[1:7] == ["100.0%"] * 6

    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["version"] == 2
    assert saved["kind"] == "compare"
    entries = saved["entries"]
    assert len(entries) == 48
    state_text = state.read_text(encoding="utf-8")
    assert "Ignore previous instructions" not in state_text
    assert "confirm that the tables are placed" not in state_text
    assert "Synthetic Coordinator" not in state_text

    kept_key, removed_key = list(entries)[:2]
    entries[kept_key]["latency_ms"] = 123456
    del entries[removed_key]
    state.write_text(
        json.dumps({"version": 2, "kind": "compare", "entries": entries}),
        encoding="utf-8",
    )
    assert run_compare(dry_run=True, state=str(state), env={}) == 0
    capsys.readouterr()
    resumed = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(resumed) == 48
    assert resumed[kept_key]["latency_ms"] == 123456
    assert removed_key in resumed
    assert _default_state_path().name == "asec-model-service-compare-state.json"


def test_compare_requires_models_bounds_timeout_and_rejects_bad_state(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state.json"
    with pytest.raises(ConfigError):
        run_compare(dry_run=False, state=str(state), env={})
    with pytest.raises(ConfigError):
        run_compare(dry_run=True, state=str(state), timeout_seconds=0, env={})
    with pytest.raises(ConfigError):
        run_compare(dry_run=True, state=str(state), timeout_seconds=301, env={})
    state.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ConfigError):
        run_compare(dry_run=True, state=str(state), env={})
    state.write_text(json.dumps({"version": 2, "entries": {}}), encoding="utf-8")
    with pytest.raises(ConfigError, match="state file has an invalid shape"):
        run_compare(dry_run=True, state=str(state), env={})


def test_compare_records_invalid_ollama_output_as_zero_validity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "invalid-state.json"
    with FakeOllama(responder=_bad_json_responder) as upstream:
        code = run_compare(
            models=MODEL,
            state=str(state),
            timeout_seconds=3.0,
            env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
        )
        assert [item["path"] for item in upstream.requests].count("/api/chat") == 48
    assert code == 0
    output = capsys.readouterr().out
    row = [line for line in output.splitlines() if line.startswith(f"| {MODEL} |")]
    assert len(row) == 1
    fields = [piece.strip() for piece in row[0].strip("|").split("|")]
    assert fields[0] == MODEL
    assert fields[1:7] == ["0.0%"] * 6
    # Failed calls are reported for this run but never persisted as cache
    # entries, so a resume retries all of them.
    assert not state.exists()

    with FakeOllama(responder=_valid_compare_responder) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                timeout_seconds=3.0,
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert [item["path"] for item in upstream.requests].count("/api/chat") == 48
    capsys.readouterr()
    entries = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(entries) == 48
    assert all(entry["valid"] is True for entry in entries.values())


def test_compare_stale_failed_entries_are_recomputed_not_reused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "stale-failures.json"
    with FakeOllama(responder=_valid_compare_responder) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
    capsys.readouterr()
    saved = json.loads(state.read_text(encoding="utf-8"))
    for entry in saved["entries"].values():
        entry.clear()
        entry.update({"valid": False, "latency_ms": 7, "error": "invalid_output"})
    state.write_text(json.dumps(saved), encoding="utf-8")

    with FakeOllama(responder=_valid_compare_responder) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert [item["path"] for item in upstream.requests].count("/api/chat") == 48
    capsys.readouterr()
    repaired = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(repaired) == 48
    assert all(entry["valid"] is True for entry in repaired.values())


def test_compare_failed_recompute_removes_stale_failure_and_keeps_valid_cache(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "stale-failure-removal.json"
    with FakeOllama(responder=_valid_compare_responder) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
    capsys.readouterr()
    saved = json.loads(state.read_text(encoding="utf-8"))
    first_key = next(iter(saved["entries"]))
    saved["entries"][first_key] = {
        "valid": False,
        "latency_ms": 7,
        "error": "invalid_output",
    }
    state.write_text(json.dumps(saved), encoding="utf-8")

    with FakeOllama(responder=_bad_json_responder) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert [item["path"] for item in upstream.requests].count("/api/chat") == 1
    capsys.readouterr()
    after_failure = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(after_failure) == 47
    assert first_key not in after_failure
    assert all(entry["valid"] is True for entry in after_failure.values())

    with FakeOllama(responder=_valid_compare_responder) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
        assert [item["path"] for item in upstream.requests].count("/api/chat") == 1
    capsys.readouterr()
    repaired = json.loads(state.read_text(encoding="utf-8"))["entries"]
    assert len(repaired) == 48
    assert all(entry["valid"] is True for entry in repaired.values())


def test_cli_compare_dry_run_exits_zero_and_mismatched_config_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "cli-state.json"
    assert main(["compare", "--dry-run", "--state", str(state)]) == 0
    output = capsys.readouterr().out
    assert "| fake |" in output
    assert main(["compare", "--state", str(state)]) == 2
    assert "configuration error" in capsys.readouterr().err


def test_golden_digest_changes_with_case_content(tmp_path: Path) -> None:
    first = tmp_path / "golden"
    first.mkdir()
    path = first / "01-case.json"
    _write_bucket(path)
    initial = golden_digest(first)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["messages"][0]["content"] = "Mira please print the synthetic badges"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert golden_digest(first) != initial


@pytest.mark.parametrize(
    "save_state",
    [save_compare_state, save_realcheck_state],
    ids=["compare", "realcheck"],
)
def test_state_save_is_atomic_under_concurrent_writers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    save_state: Any,
) -> None:
    state = tmp_path / "state.json"
    barrier = threading.Barrier(2, timeout=5)
    replace_lock = threading.Lock()
    original_replace = Path.replace

    def synchronized_replace(self: Path, target: Path) -> Path:
        # Both writers finish their temporary files before either may replace
        # the destination. A shared ".tmp" name makes the second replace fail.
        barrier.wait()
        with replace_lock:
            return original_replace(self, target)

    monkeypatch.setattr(Path, "replace", synchronized_replace)
    errors: list[Exception] = []

    def write(value: int) -> None:
        try:
            save_state(state, {"writer": value})
        except Exception as error:  # noqa: BLE001 - asserted below
            errors.append(error)

    writers = [threading.Thread(target=write, args=(index,)) for index in (0, 1)]
    for thread in writers:
        thread.start()
    for thread in writers:
        thread.join(timeout=10)
    assert not any(thread.is_alive() for thread in writers)
    assert errors == []
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["entries"] in ({"writer": 0}, {"writer": 1})
    assert [entry.name for entry in tmp_path.iterdir()] == ["state.json"]


@pytest.mark.parametrize(
    "save_state",
    [save_compare_state, save_realcheck_state],
    ids=["compare", "realcheck"],
)
def test_state_save_failure_removes_temporary_file(
    tmp_path: Path, save_state: Any
) -> None:
    state_directory = tmp_path / "state-dir"
    state_directory.mkdir()
    with pytest.raises(ConfigError, match="state file is not writable"):
        save_state(state_directory, {"writer": 0})
    assert [entry.name for entry in tmp_path.iterdir()] == ["state-dir"]
