"""Configuration-only AI model selection and the optional AI stages.

The AI layer must stay interchangeable by configuration: a model, its endpoint
and its paths change without code changes, and with no AI_* variables the
pipeline runs exactly as before. These tests cover the settings resolution, the
half-set refusals, the two-stage factory, a real loopback model server built on
the standard library, provenance failure handling, and the secret boundary.

Traceability: AI-01/02, EIR-03, NFR-SEC-01/04, NFR-REL-07/08.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from backend.ai.factory import build_ai_adapters, describe_ai_status, log_ai_status
from backend.ai.http_client import HttpModelAdapter, HttpStatusError
from backend.bucketing import BucketParams
from backend.config import (
    AiSettings,
    ConfigError,
    load_ai_settings,
    load_config,
)
from backend.db.connection import connect
from backend.db.migrations import apply_migrations
from backend.orchestration import pipeline_backlog, processing_queue
from backend.relevance import RelevanceRequest
from backend.worker import TickResult, run_pipeline_tick

_TS = "2026-01-01T10:00:00+00:00"
_NOW = "2026-01-01T10:00:20+00:00"
_PARAMS = BucketParams(10, 5, 30, 3)
_API_KEY = "sk-test-0123456789abcdefghij"


def _settings(values: Mapping[str, str]) -> AiSettings:
    return load_ai_settings(load_config(dict(values)))


def _full_shared(base_url: str = "http://127.0.0.1:9/model") -> dict[str, str]:
    return {
        "AI_BASE_URL": base_url,
        "AI_MODEL_ID": "shared-model",
        "AI_PROMPT_VERSION": "prompt-v1",
    }


def test_no_ai_configuration_is_off_and_builds_no_adapter() -> None:
    settings = _settings({})

    assert settings.mode == "OFF"
    adapters = build_ai_adapters(settings)
    assert adapters.classifier is None
    assert adapters.generator is None
    assert adapters.status.as_payload() == {
        "mode": "OFF",
        "relevance": {"configured": False, "model_id": None},
        "proposal": {"configured": False, "model_id": None},
    }


def test_shared_settings_apply_to_both_stages_and_overrides_win() -> None:
    settings = _settings(
        {
            "AI_BASE_URL": "http://shared.example/",
            "AI_API_KEY": "shared-key",
            "AI_MODEL_ID": "shared-model",
            "AI_PROMPT_VERSION": "prompt-v1",
            "AI_RELEVANCE_MODEL_ID": "relevance-model",
            "AI_PROPOSAL_BASE_URL": "http://proposal.example/",
            "AI_PROPOSAL_MODEL_ID": "proposal-model",
            "AI_PROPOSAL_API_KEY": "proposal-key",
            "AI_PROPOSAL_PATH": "/custom/proposals",
            "AI_TIMEOUT_SECONDS": "7.5",
            "AI_MAX_ATTEMPTS": "4",
        }
    )

    relevance = settings.resolved_relevance()
    proposal = settings.resolved_proposal()
    assert relevance.base_url == "http://shared.example/"
    assert relevance.api_key == "shared-key"
    assert relevance.model_id == "relevance-model"
    assert relevance.prompt_version == "prompt-v1"
    assert relevance.path is None
    assert proposal.base_url == "http://proposal.example/"
    assert proposal.api_key == "proposal-key"
    assert proposal.model_id == "proposal-model"
    assert proposal.prompt_version == "prompt-v1"
    assert proposal.path == "/custom/proposals"
    assert settings.timeout_seconds == 7.5
    assert settings.max_attempts == 4
    assert settings.mode == "FULL"


def test_blank_and_whitespace_values_count_as_unset() -> None:
    blank = _settings(
        {
            "AI_BASE_URL": "   ",
            "AI_MODEL_ID": "\t",
            "AI_PROMPT_VERSION": "",
        }
    )
    assert blank.mode == "OFF"

    shared = _settings(
        {
            **_full_shared(),
            "AI_RELEVANCE_MODEL_ID": "   ",
            "AI_RELEVANCE_PATH": "\t",
            "AI_API_KEY": "   ",
        }
    )
    relevance = shared.resolved_relevance()
    assert relevance.model_id == "shared-model"
    assert relevance.path is None
    assert relevance.api_key is None


def test_base_url_without_model_id_is_refused() -> None:
    base_url = "http://127.0.0.1:9/model"
    with pytest.raises(ConfigError) as raised:
        _settings({"AI_BASE_URL": base_url, "AI_PROMPT_VERSION": "p1"})

    message = str(raised.value)
    assert "AI_MODEL_ID" in message
    assert base_url not in message


def test_base_url_without_prompt_version_is_refused() -> None:
    base_url = "http://127.0.0.1:9/model"
    with pytest.raises(ConfigError) as raised:
        _settings({"AI_BASE_URL": base_url, "AI_MODEL_ID": "model"})

    message = str(raised.value)
    assert "AI_PROMPT_VERSION" in message
    assert base_url not in message


def test_non_positive_timeout_is_refused() -> None:
    with pytest.raises(ConfigError) as raised:
        _settings({**_full_shared(), "AI_TIMEOUT_SECONDS": "0"})

    message = str(raised.value)
    assert "AI_TIMEOUT_SECONDS" in message
    assert "0" not in message


def test_non_numeric_timeout_is_refused() -> None:
    with pytest.raises(ConfigError) as raised:
        _settings({**_full_shared(), "AI_TIMEOUT_SECONDS": "soon"})

    message = str(raised.value)
    assert "AI_TIMEOUT_SECONDS" in message
    assert "soon" not in message


def test_non_positive_attempts_is_refused() -> None:
    with pytest.raises(ConfigError) as raised:
        _settings({**_full_shared(), "AI_MAX_ATTEMPTS": "0"})

    message = str(raised.value)
    assert "AI_MAX_ATTEMPTS" in message
    assert "0" not in message


def test_non_numeric_attempts_is_refused() -> None:
    with pytest.raises(ConfigError) as raised:
        _settings({**_full_shared(), "AI_MAX_ATTEMPTS": "many"})

    message = str(raised.value)
    assert "AI_MAX_ATTEMPTS" in message
    assert "many" not in message


def test_proposal_stage_without_relevance_is_refused() -> None:
    proposal_url = "http://127.0.0.1:9/proposal"
    with pytest.raises(ConfigError) as raised:
        _settings(
            {
                "AI_PROPOSAL_BASE_URL": proposal_url,
                "AI_PROPOSAL_MODEL_ID": "proposal-model",
                "AI_PROMPT_VERSION": "p1",
            }
        )

    message = str(raised.value)
    assert "AI_RELEVANCE_BASE_URL" in message
    assert proposal_url not in message


def test_stage_setting_without_base_url_is_refused() -> None:
    with pytest.raises(ConfigError) as raised:
        _settings({"AI_RELEVANCE_MODEL_ID": "orphan-model"})

    message = str(raised.value)
    assert "AI_RELEVANCE_BASE_URL" in message
    assert "orphan-model" not in message


def test_relevance_only_mode_builds_only_the_classifier() -> None:
    settings = _settings(
        {
            "AI_RELEVANCE_BASE_URL": "http://127.0.0.1:9/model",
            "AI_RELEVANCE_MODEL_ID": "relevance-model",
            "AI_PROMPT_VERSION": "prompt-v1",
        }
    )

    assert settings.mode == "RELEVANCE_ONLY"
    adapters = build_ai_adapters(settings)
    assert isinstance(adapters.classifier, HttpModelAdapter)
    assert adapters.generator is None
    assert adapters.status.as_payload() == {
        "mode": "RELEVANCE_ONLY",
        "relevance": {"configured": True, "model_id": "relevance-model"},
        "proposal": {"configured": False, "model_id": None},
    }


def test_full_mode_builds_two_independent_adapters_with_their_own_models() -> None:
    settings = _settings(
        {
            **_full_shared(),
            "AI_RELEVANCE_MODEL_ID": "relevance-model",
            "AI_PROPOSAL_MODEL_ID": "proposal-model",
        }
    )

    assert settings.mode == "FULL"
    adapters = build_ai_adapters(settings)
    assert isinstance(adapters.classifier, HttpModelAdapter)
    assert isinstance(adapters.generator, HttpModelAdapter)
    assert adapters.classifier is not adapters.generator
    assert "relevance-model" in repr(adapters.classifier)
    assert "proposal-model" in repr(adapters.generator)
    assert adapters.status.as_payload() == {
        "mode": "FULL",
        "relevance": {"configured": True, "model_id": "relevance-model"},
        "proposal": {"configured": True, "model_id": "proposal-model"},
    }


class _ScriptedModelServer:
    """A loopback-only stdlib model server with scripted provenance per path."""

    def __init__(self, routes: Mapping[str, str]) -> None:
        self.routes = dict(routes)
        self.requests: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.requests.append({"path": self.path, "payload": payload})
                model_id = outer.routes.get(self.path)
                if model_id is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                encoded = json.dumps(outer._answer(model_id, payload)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, _format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def _answer(self, model_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        prompt_version = str(payload["prompt_version"])
        if payload["function"] == "relevance":
            messages = payload["input"]["messages"]
            return {
                "model_id": model_id,
                "model_version": f"{model_id}-v1",
                "prompt_version": prompt_version,
                "decisions": [
                    {"message_id": message["message_id"], "decision": "RELEVANT"}
                    for message in messages
                ],
            }
        candidates = payload["input"]["candidate_messages"]
        return {
            "model_id": model_id,
            "model_version": f"{model_id}-v1",
            "prompt_version": prompt_version,
            "proposals": [
                {
                    "primary_message_id": message["message_id"],
                    "ptype": "TASK",
                    "description": "Scripted task",
                    "assignment_mode": "OPEN",
                    "proposed_assignees": [],
                    "people_needed": 1,
                    "people_needed_unlimited": 0,
                    "task_type": "INTERNAL",
                    "suggested_responsible_vertical": None,
                    "affected_verticals": [],
                    "attributes": [],
                }
                for message in candidates
            ],
        }

    def __enter__(self) -> _ScriptedModelServer:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _database(tmp_path: Path, name: str) -> sqlite3.Connection:
    connection = connect(tmp_path / name)
    apply_migrations(connection)
    return connection


def _seed_closed_bucket(connection: sqlite3.Connection) -> int:
    connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Tech')")
    connection.execute(
        "INSERT INTO source_group (id, discord_channel_id, vertical_id)"
        " VALUES (1, 'chan-1', 1)"
    )
    connection.execute(
        "INSERT INTO person (id, name, discord_user_id, phone, role, active,"
        " roll_number) VALUES (1, 'Head Person', '900000000000000001',"
        " 'phone-1', 'Head', 1, 'roll-1')"
    )
    connection.execute(
        "INSERT INTO person_vertical (person_id, vertical_id) VALUES (1, 1)"
    )
    connection.execute(
        "INSERT INTO source_message (id, source, source_message_id, group_id,"
        " sender_person_id, event_timestamp, received_at, content)"
        " VALUES (1, 'discord', 'm-1', 1, 1, ?, ?,"
        " 'need help with stalls')",
        (_TS, _TS),
    )
    cursor = connection.execute(
        "INSERT INTO bucket (group_id, start_event_timestamp,"
        " end_event_timestamp, parameters_used, processing_state)"
        " VALUES (1, ?, ?, ?, 'CLOSED')",
        (
            _TS,
            _TS,
            '{"window_w": 10, "burst_gap_g": 5,'
            ' "max_duration_m": 30, "close_grace_c": 3}',
        ),
    )
    bucket_id = int(cursor.lastrowid or 0)
    connection.execute(
        "INSERT INTO bucket_message (bucket_id, message_id, group_id)"
        " VALUES (?, 1, 1)",
        (bucket_id,),
    )
    return bucket_id


def _state(connection: sqlite3.Connection, bucket_id: int) -> str:
    row = connection.execute(
        "SELECT processing_state FROM bucket WHERE id = ?", (bucket_id,)
    ).fetchone()
    assert row is not None
    return str(row["processing_state"])


def _run_tick(connection: sqlite3.Connection, settings: AiSettings) -> TickResult:
    adapters = build_ai_adapters(settings)
    return run_pipeline_tick(
        connection,
        now=_NOW,
        params=_PARAMS,
        classifier=adapters.classifier,
        generator=adapters.generator,
    )


def test_swapping_model_and_paths_needs_no_code_change(tmp_path: Path) -> None:
    routes = {
        "/v1/relevance": "model-a",
        "/v1/proposals": "model-a",
        "/alt/rel": "model-b",
        "/alt/prop": "model-b",
    }
    with _ScriptedModelServer(routes) as server:
        first = _database(tmp_path, "first.db")
        try:
            bucket_id = _seed_closed_bucket(first)
            _run_tick(
                first,
                _settings(
                    {
                        "AI_BASE_URL": server.base_url,
                        "AI_MODEL_ID": "model-a",
                        "AI_PROMPT_VERSION": "prompt-a",
                    }
                ),
            )
            assert _state(first, bucket_id) == "PROCESSED"
            assert first.execute(
                "SELECT COUNT(*) AS n FROM relevance_decision"
            ).fetchone()["n"] == 1
            assert first.execute(
                "SELECT COUNT(*) AS n FROM proposal"
            ).fetchone()["n"] == 1
        finally:
            first.close()

        second = _database(tmp_path, "second.db")
        try:
            bucket_id = _seed_closed_bucket(second)
            _run_tick(
                second,
                _settings(
                    {
                        "AI_BASE_URL": server.base_url,
                        "AI_MODEL_ID": "model-b",
                        "AI_PROMPT_VERSION": "prompt-b",
                        "AI_RELEVANCE_PATH": "/alt/rel",
                        "AI_PROPOSAL_PATH": "/alt/prop",
                    }
                ),
            )
            assert _state(second, bucket_id) == "PROCESSED"
            assert second.execute(
                "SELECT COUNT(*) AS n FROM relevance_decision"
            ).fetchone()["n"] == 1
            assert second.execute(
                "SELECT COUNT(*) AS n FROM proposal"
            ).fetchone()["n"] == 1
        finally:
            second.close()

    seen = {
        (request["path"], request["payload"]["model_id"])
        for request in server.requests
    }
    assert ("/v1/relevance", "model-a") in seen
    assert ("/v1/proposals", "model-a") in seen
    assert ("/alt/rel", "model-b") in seen
    assert ("/alt/prop", "model-b") in seen


def test_provenance_mismatch_fails_the_stage_and_never_marks_irrelevant(
    tmp_path: Path,
) -> None:
    with _ScriptedModelServer(
        {"/v1/relevance": "substituted-model", "/v1/proposals": "substituted-model"}
    ) as server:
        connection = _database(tmp_path, "provenance.db")
        try:
            bucket_id = _seed_closed_bucket(connection)
            _run_tick(
                connection,
                _settings(
                    {
                        "AI_BASE_URL": server.base_url,
                        "AI_MODEL_ID": "configured-model",
                        "AI_PROMPT_VERSION": "prompt-v1",
                    }
                ),
            )

            assert _state(connection, bucket_id) == "AWAITING_RECOVERY"
            attempts = connection.execute(
                "SELECT stage, outcome FROM processing_attempt"
                " WHERE bucket_id = ? ORDER BY id",
                (bucket_id,),
            ).fetchall()
            assert [
                (row["stage"], row["outcome"]) for row in attempts
            ] == [("RELEVANCE_CLASSIFICATION", "FAILED_RETRYABLE")]
            assert connection.execute(
                "SELECT COUNT(*) AS n FROM relevance_decision"
                " WHERE bucket_id = ?",
                (bucket_id,),
            ).fetchone()["n"] == 0
            assert connection.execute(
                "SELECT COUNT(*) AS n FROM relevance_decision"
                " WHERE decision = 'IRRELEVANT'"
            ).fetchone()["n"] == 0
            assert connection.execute(
                "SELECT flag_unclassified FROM source_message WHERE id = 1"
            ).fetchone()["flag_unclassified"] == 1
        finally:
            connection.close()

        assert all(
            request["payload"]["function"] != "proposal"
            for request in server.requests
        )


def test_no_model_pipeline_stores_messages_and_closes_buckets(
    tmp_path: Path,
) -> None:
    connection = _database(tmp_path, "off.db")
    try:
        connection.execute(
            "INSERT INTO source_group (id, discord_channel_id)"
            " VALUES (1, 'chan-1')"
        )
        connection.execute(
            "INSERT INTO source_message (id, source, source_message_id, group_id,"
            " event_timestamp, received_at, content)"
            " VALUES (1, 'discord', 'm-1', 1, ?, ?, 'content')",
            (_TS, _TS),
        )
        settings = _settings({})

        first = _run_tick(connection, settings)
        second = _run_tick(connection, settings)

        assert first.assigned == 1
        assert second.relevance is None
        assert second.proposals is None
        buckets = connection.execute(
            "SELECT id, processing_state FROM bucket ORDER BY id"
        ).fetchall()
        assert [row["processing_state"] for row in buckets] == ["CLOSED"]
        bucket_id = int(buckets[0]["id"])
        assert connection.execute(
            "SELECT COUNT(*) AS n FROM processing_attempt"
        ).fetchone()["n"] == 0
        assert connection.execute(
            "SELECT COUNT(*) AS n FROM bucket WHERE processing_state = 'FAILED'"
        ).fetchone()["n"] == 0
        assert processing_queue(connection).never_started == (bucket_id,)
        backlog = pipeline_backlog(connection)
        assert backlog.unassigned_messages == 0
        assert backlog.unprocessed_buckets == 1
    finally:
        connection.close()


def test_api_key_never_leaks_in_repr_logs_or_errors(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    key = _API_KEY
    with _ScriptedModelServer(
        {"/v1/relevance": "model", "/v1/proposals": "model"}
    ) as server:
        settings = _settings(
            {
                "AI_BASE_URL": server.base_url,
                "AI_API_KEY": key,
                "AI_MODEL_ID": "model",
                "AI_PROMPT_VERSION": "prompt-v1",
            }
        )

        for text in (repr(settings), str(settings), repr(settings.resolved_relevance())):
            assert key not in text

        adapters = build_ai_adapters(settings)
        assert key not in repr(adapters)
        assert key not in repr(describe_ai_status(settings))
        with caplog.at_level(logging.INFO, logger="asec.ai"):
            log_ai_status(adapters)
        assert "FULL" in caplog.text
        assert key not in caplog.text

        failing = build_ai_adapters(
            _settings(
                {
                    "AI_BASE_URL": server.base_url,
                    "AI_API_KEY": key,
                    "AI_MODEL_ID": "model",
                    "AI_PROMPT_VERSION": "prompt-v1",
                    "AI_RELEVANCE_PATH": "/missing",
                }
            )
        )
        assert failing.classifier is not None
        with pytest.raises(HttpStatusError) as raised:
            failing.classifier.classify(
                RelevanceRequest(
                    bucket_id=1,
                    group_handle="g1",
                    vertical_name="Tech",
                    instructions="policy",
                    messages=(),
                )
            )
        assert key not in str(raised.value)
