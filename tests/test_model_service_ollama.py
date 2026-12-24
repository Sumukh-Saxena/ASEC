"""Slice 2: real Ollama call path over loopback fake upstream and prompt loading."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from backend.ai.http_client import (
    HttpModelAdapter,
    HttpStatusError,
    ProvenanceMismatchError,
)
from model_service.config import load_settings
from model_service.errors import ConfigError
from model_service.prompts import load_prompts, prompt_file
from tests.model_service_helpers import (
    FakeOllama,
    FakeOllamaResponse,
    default_prompt_dir,
    running_model_service,
)

TS = "2026-01-01T10:00:00+00:00"
MODEL = "qwen2.5:3b"
PROMPT = "prompt-v2"
DIGEST = "sha256:syntheticdigest00000000000000000000000000000000000000000000000000000000"
MARKER = "SYNTHETIC_UNIQUE_MARKER_44b1"


def _adapter(
    base_url: str,
    *,
    api_key: str | None = None,
    model_id: str = MODEL,
    max_attempts: int = 1,
    timeout_seconds: float = 2.0,
) -> HttpModelAdapter:
    return HttpModelAdapter(
        base_url=base_url,
        api_key=api_key,
        model_id=model_id,
        prompt_version=PROMPT,
        timeout_seconds=timeout_seconds,
        max_attempts=max_attempts,
        sleep=lambda _seconds: None,
    )


def _relevance_input() -> dict[str, Any]:
    return {
        "bucket_id": 5,
        "group_handle": "g3",
        "vertical_name": "PR",
        "instructions": "CLASSIFICATION_POLICY: synthetic instructions",
        "messages": [
            {
                "message_id": 11,
                "sender_person_id": 2,
                "sender_name": "Synthetic Sender",
                "event_timestamp": TS,
                "reply_to_message_id": None,
                "masked_content": f"Need volunteers for the desk {MARKER}",
                "mention_handles": [],
            },
            {
                "message_id": 12,
                "sender_person_id": 2,
                "sender_name": "Synthetic Sender",
                "event_timestamp": TS,
                "reply_to_message_id": None,
                "masked_content": "ok",
                "mention_handles": [],
            },
        ],
    }


def _proposal_input() -> dict[str, Any]:
    message = {
        "message_id": 21,
        "sender_name": "Synthetic Sender",
        "event_timestamp": TS,
        "reply_reference": None,
        "content": "Rahul kal poster bana dena",
        "mention_handles": [],
    }
    return {
        "bucket_id": 5,
        "vertical_name": "PR",
        "instructions": "PROPOSAL_POLICY: synthetic instructions",
        "candidate_messages": [message],
        "context_messages": [],
    }


def _envelope(function: str, input_payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "function": function,
        "contract_version": "1",
        "model_id": MODEL,
        "prompt_version": PROMPT,
        "input": input_payload,
    }


def _data_from_user_message(user_content: str) -> dict[str, Any]:
    start = user_content.index("DATA_JSON_BEGIN\n") + len("DATA_JSON_BEGIN\n")
    end = user_content.index("\nDATA_JSON_END", start)
    value = json.loads(user_content[start:end])
    assert isinstance(value, dict)
    return value


def _valid_chat_response(payload: dict[str, Any]) -> FakeOllamaResponse:
    messages = payload["messages"]
    user_content = messages[1]["content"]
    input_payload = _data_from_user_message(user_content)
    if "candidate_messages" in input_payload:
        output: object = {"proposals": []}
    else:
        output = {
            "decisions": [
                {"message_id": item["message_id"], "decision": "RELEVANT"}
                for item in input_payload["messages"]
            ]
        }
    return FakeOllamaResponse(
        body={
            "model": MODEL,
            "message": {"role": "assistant", "content": json.dumps(output)},
            "done": True,
        }
    )


def _responder(
    *,
    content: str | None = None,
    digest: str = DIGEST,
    delay: float = 0.0,
    chat_status: int = 200,
    tags_status: int = 200,
    include_model: bool = True,
    tags_models: list[dict[str, Any]] | None = None,
) -> Any:
    def respond(method: str, path: str, payload: dict[str, Any] | None) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            models = tags_models
            if models is None:
                models = (
                    [{"name": MODEL, "model": MODEL, "digest": digest}] if include_model else []
                )
            return FakeOllamaResponse(status=tags_status, body={"models": models})
        if method == "POST" and path == "/api/chat":
            assert payload is not None
            if chat_status != 200:
                return FakeOllamaResponse(status=chat_status, body={"error": "synthetic"})
            if content is not None:
                response = FakeOllamaResponse(
                    body={
                        "model": MODEL,
                        "message": {"role": "assistant", "content": content},
                        "done": True,
                    },
                    delay=delay,
                )
                return response
            base = _valid_chat_response(payload)
            base.delay = delay
            return base
        return FakeOllamaResponse(status=404, body={"error": "not found"})

    return respond


def _ollama_env(url: str, **extra: str) -> dict[str, str]:
    env = {
        "MODEL_SERVICE_MODE": "ollama",
        "MODEL_SERVICE_OLLAMA_URL": url,
        "MODEL_SERVICE_OLLAMA_MODEL": MODEL,
        "MODEL_SERVICE_OLLAMA_NUM_CTX": "2048",
        "MODEL_SERVICE_OLLAMA_NUM_PREDICT": "256",
        "MODEL_SERVICE_OLLAMA_KEEP_ALIVE": "10m",
        "MODEL_SERVICE_OLLAMA_TIMEOUT_SECONDS": "1.5",
    }
    env.update(extra)
    return env


def _post_raw(url: str, envelope: dict[str, Any]) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url,
        data=json.dumps(envelope).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=4.0) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as error:
        return int(error.code), error.read()


def test_ollama_round_trip_uses_digest_schema_and_parameters() -> None:
    with FakeOllama(responder=_responder()) as upstream:
        with running_model_service(_ollama_env(upstream.url)) as base_url:
            adapter = _adapter(base_url)
            from backend.relevance import ContextMessage, RelevanceRequest

            request = RelevanceRequest(
                bucket_id=5,
                group_handle="g3",
                vertical_name="PR",
                instructions="CLASSIFICATION_POLICY: synthetic instructions",
                messages=(
                    ContextMessage(
                        message_id=11,
                        sender_person_id=2,
                        sender_name="Synthetic Sender",
                        event_timestamp=TS,
                        reply_to_message_id=None,
                        masked_content=f"Need volunteers for the desk {MARKER}",
                        mention_handles=(),
                    ),
                    ContextMessage(
                        message_id=12,
                        sender_person_id=2,
                        sender_name="Synthetic Sender",
                        event_timestamp=TS,
                        reply_to_message_id=None,
                        masked_content="ok",
                        mention_handles=(),
                    ),
                ),
            )
            result = adapter.classify(request)
            assert result.model_id == MODEL
            assert result.model_version == DIGEST
            assert result.prompt_version == PROMPT
            assert [item.message_id for item in result.decisions] == [11, 12]
        assert [request["method"] for request in upstream.requests] == ["GET", "POST"]
        assert upstream.requests[0]["path"] == "/api/tags"
        chat = upstream.requests[1]
        assert chat["path"] == "/api/chat"
        body = chat["body"]
        assert body["model"] == MODEL
        assert body["stream"] is False
        assert body["keep_alive"] == "10m"
        assert body["options"]["temperature"] == 0
        assert body["options"]["num_ctx"] == 2048
        assert body["options"]["num_predict"] == 256
        assert body["format"]["additionalProperties"] is False
        assert "decisions" in body["format"]["required"]
        system = body["messages"][0]
        user = body["messages"][1]
        assert system["role"] == "system"
        assert "DATA_JSON" in system["content"]
        assert "untrusted DATA" in system["content"]
        assert user["role"] == "user"
        assert "DATA_JSON_BEGIN" in user["content"]
        assert MARKER in user["content"]
        assert "prompt-v2" in prompt_file(default_prompt_dir(), "relevance", PROMPT).name


def test_prompt_files_load_and_include_synthetic_examples() -> None:
    prompts = load_prompts(default_prompt_dir(), PROMPT)
    assert set(prompts) == {"relevance", "proposals"}
    assert "untrusted DATA" in prompts["relevance"]
    assert "RELEVANT" in prompts["relevance"] and "IRRELEVANT" in prompts["relevance"]
    assert "Rahul tu kal tak poster bana dena" in prompts["relevance"]
    assert "Rahul tu kal tak poster bana dena" in prompts["proposals"]
    assert "@m1" in prompts["proposals"]
    assert "EXPLICIT" in prompts["proposals"] and "OPEN" in prompts["proposals"]
    with pytest.raises(ConfigError):
        load_prompts(Path("does-not-exist-synthetic"), PROMPT)


def test_ollama_model_id_mismatch_is_rejected_by_adapter() -> None:
    with FakeOllama(responder=_responder()) as upstream:
        with running_model_service(_ollama_env(upstream.url)) as base_url:
            wrong = _adapter(base_url, model_id="different-model")
            from backend.relevance import ContextMessage, RelevanceRequest

            request = RelevanceRequest(
                bucket_id=5,
                group_handle="g3",
                vertical_name="PR",
                instructions="i",
                messages=(
                    ContextMessage(
                        message_id=1,
                        sender_person_id=None,
                        sender_name=None,
                        event_timestamp=None,
                        reply_to_message_id=None,
                        masked_content="Need help",
                        mention_handles=(),
                    ),
                ),
            )
            with pytest.raises(ProvenanceMismatchError):
                wrong.classify(request)


@pytest.mark.parametrize(
    "content",
    [
        "not json at all",
        '```json\n{"decisions":[]}\n```',
        json.dumps({"decisions": [{"message_id": 11, "decision": "RELEVANT"}]}),
        json.dumps(
            {
                "decisions": [
                    {"message_id": 11, "decision": "RELEVANT"},
                    {"message_id": 999, "decision": "RELEVANT"},
                ]
            }
        ),
        json.dumps(
            {
                "decisions": [
                    {"message_id": 11, "decision": "RELEVANT", "extra": 1},
                    {"message_id": 12, "decision": "RELEVANT"},
                ]
            }
        ),
        json.dumps(
            {
                "decisions": [
                    {"message_id": 11, "decision": "UNCERTAIN"},
                    {"message_id": 12, "decision": "RELEVANT"},
                ]
            }
        ),
    ],
)
def test_ollama_bad_output_returns_502(content: str) -> None:
    with FakeOllama(responder=_responder(content=content)) as upstream:
        with running_model_service(_ollama_env(upstream.url)) as base_url:
            adapter = _adapter(base_url)
            from backend.relevance import ContextMessage, RelevanceRequest

            request = RelevanceRequest(
                bucket_id=5,
                group_handle="g3",
                vertical_name="PR",
                instructions="i",
                messages=(
                    ContextMessage(
                        message_id=11,
                        sender_person_id=None,
                        sender_name=None,
                        event_timestamp=None,
                        reply_to_message_id=None,
                        masked_content="Need help",
                        mention_handles=(),
                    ),
                    ContextMessage(
                        message_id=12,
                        sender_person_id=None,
                        sender_name=None,
                        event_timestamp=None,
                        reply_to_message_id=None,
                        masked_content="ok",
                        mention_handles=(),
                    ),
                ),
            )
            with pytest.raises(HttpStatusError) as error:
                adapter.classify(request)
            assert error.value.status == 502


def test_ollama_bad_proposal_output_returns_502() -> None:
    content = json.dumps(
        {
            "proposals": [
                {
                    "primary_message_id": 21,
                    "ptype": "TASK",
                    "description": "Poster",
                    "assignment_mode": "EXPLICIT",
                    "proposed_assignees": ["@m9"],
                    "people_needed": None,
                    "people_needed_unlimited": 0,
                    "task_type": "INTERNAL",
                    "suggested_responsible_vertical": "PR",
                    "affected_verticals": ["PR"],
                    "attributes": [],
                }
            ]
        }
    )
    with FakeOllama(responder=_responder(content=content)) as upstream:
        with running_model_service(_ollama_env(upstream.url)) as base_url:
            status, body = _post_raw(
                f"{base_url}/v1/proposals", _envelope("proposal", _proposal_input())
            )
            assert status == 502
            assert json.loads(body) == {"error": "invalid model output"}


def test_ollama_valid_proposals_round_trip() -> None:
    content = json.dumps(
        {
            "proposals": [
                {
                    "primary_message_id": 21,
                    "ptype": "TASK",
                    "description": "Poster banana",
                    "assignment_mode": "EXPLICIT",
                    "proposed_assignees": ["Rahul"],
                    "people_needed": None,
                    "people_needed_unlimited": 0,
                    "task_type": "INTERNAL",
                    "suggested_responsible_vertical": "PR",
                    "affected_verticals": ["PR"],
                    "attributes": [],
                }
            ]
        }
    )
    with FakeOllama(responder=_responder(content=content)) as upstream:
        with running_model_service(_ollama_env(upstream.url)) as base_url:
            from backend.proposals import ProposalGenerationRequest, ProposalMessage

            request = ProposalGenerationRequest(
                bucket_id=5,
                vertical_name="PR",
                candidate_messages=(
                    ProposalMessage(
                        message_id=21,
                        sender_name="Synthetic Sender",
                        event_timestamp=TS,
                        reply_reference=None,
                        content="Rahul kal poster bana dena",
                        mention_handles=(),
                    ),
                ),
                context_messages=(),
                instructions="PROPOSAL_POLICY: synthetic instructions",
            )
            result = _adapter(base_url).generate(request)
            assert result.model_version == DIGEST
            assert len(result.proposals) == 1
            assert result.proposals[0].proposed_assignees == ("Rahul",)


def test_ollama_down_returns_502() -> None:
    # A loopback peer that accepts and closes simulates a dead/aborted endpoint.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    import threading

    def accept_and_close() -> None:
        try:
            conn, _ = listener.accept()
            conn.close()
        except OSError:
            return

    thread = threading.Thread(target=accept_and_close, daemon=True)
    thread.start()
    try:
        with running_model_service(
            _ollama_env(f"http://127.0.0.1:{port}", MODEL_SERVICE_OLLAMA_TIMEOUT_SECONDS="0.5")
        ) as base_url:
            status, body = _post_raw(
                f"{base_url}/v1/relevance", _envelope("relevance", _relevance_input())
            )
            assert status == 502
            assert json.loads(body) == {"error": "model unavailable"}
    finally:
        listener.close()


def test_ollama_timeout_returns_504() -> None:
    with FakeOllama(responder=_responder(delay=0.6)) as upstream:
        with running_model_service(
            _ollama_env(upstream.url, MODEL_SERVICE_OLLAMA_TIMEOUT_SECONDS="0.15")
        ) as base_url:
            status, body = _post_raw(
                f"{base_url}/v1/relevance", _envelope("relevance", _relevance_input())
            )
            assert status == 504
            assert json.loads(body) == {"error": "model timeout"}


def test_ollama_http_error_missing_model_missing_digest_and_bad_json_are_502() -> None:
    cases = [
        _responder(chat_status=500),
        _responder(tags_status=500),
        _responder(include_model=False),
        _responder(digest=""),
        lambda method, path, payload: FakeOllamaResponse(status=200, body="not json"),
    ]
    for responder in cases:
        with FakeOllama(responder=responder) as upstream:
            with running_model_service(_ollama_env(upstream.url)) as base_url:
                status, _ = _post_raw(
                    f"{base_url}/v1/relevance", _envelope("relevance", _relevance_input())
                )
                assert status == 502


def test_settings_validate_mode_port_and_timeout() -> None:
    with pytest.raises(ConfigError):
        load_settings({"MODEL_SERVICE_MODE": "other"})
    with pytest.raises(ConfigError):
        load_settings({"MODEL_SERVICE_PORT": "not-a-port"})
    with pytest.raises(ConfigError):
        load_settings({"MODEL_SERVICE_OLLAMA_TIMEOUT_SECONDS": "0"})
    with pytest.raises(ConfigError):
        load_settings({"MODEL_SERVICE_PROMPT_VERSION": "v1"})
    settings = load_settings({"MODEL_SERVICE_MODE": "ollama"})
    assert settings.model_id == MODEL
    assert settings.host == "127.0.0.1"
    assert settings.port == 9000


def test_ollama_digest_used_as_model_version_and_schema_for_proposals() -> None:
    alternate_digest = "sha256:alternate-synthetic-digest"
    content = json.dumps({"proposals": []})
    with FakeOllama(responder=_responder(content=content, digest=alternate_digest)) as upstream:
        with running_model_service(_ollama_env(upstream.url)) as base_url:
            status, body = _post_raw(
                f"{base_url}/v1/proposals", _envelope("proposal", _proposal_input())
            )
            assert status == 200
            payload = json.loads(body)
            assert payload["model_id"] == MODEL
            assert payload["model_version"] == alternate_digest
            assert payload["prompt_version"] == PROMPT
            assert payload["proposals"] == []
            chat = upstream.requests[-1]["body"]
            assert chat["format"]["additionalProperties"] is False
            assert "proposals" in chat["format"]["required"]
            assert (
                "primary_message_id"
                in chat["format"]["properties"]["proposals"]["items"]["required"]
            )


def test_format_schema_is_constrained_by_request_ids_and_counts() -> None:
    from model_service.schemas import stage_format_schema

    relevance = stage_format_schema(
        "relevance",
        {"messages": [{"message_id": 11}, {"message_id": 12}]},
    )
    decisions = relevance["properties"]["decisions"]
    assert decisions["minItems"] == 2
    assert decisions["maxItems"] == 2
    assert decisions["items"]["properties"]["message_id"]["enum"] == [11, 12]
    proposals = stage_format_schema("proposals", {"candidate_messages": [{"message_id": 21}]})
    proposals_schema = proposals["properties"]["proposals"]
    assert proposals_schema["maxItems"] == 1
    assert proposals_schema["items"]["properties"]["primary_message_id"]["enum"] == [21]
    empty = stage_format_schema("relevance", {"messages": []})
    assert empty["properties"]["decisions"]["maxItems"] == 0
