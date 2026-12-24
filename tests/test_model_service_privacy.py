"""S1: one privacy boundary for local direct-to-Engine requests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from backend.ai.http_client import UnsafeRequestError as BackendUnsafeRequestError
from backend.ai.http_client import assert_safe_request
from backend.proposals import ProposalGenerationRequest, ProposalMessage
from backend.relevance import ContextMessage as BackendContextMessage
from backend.relevance import RelevanceRequest
from model_service.errors import ConfigError
from model_service.eval_dataset import write_canonical_dataset
from model_service.golden_cases import DEFAULT_INSTRUCTIONS
from model_service.privacy import mask_pii, redact_text, sanitize_request
from model_service.realcheck import run_realcheck
from model_service.tooling import run_compare, run_try
from tests.model_service_helpers import FakeOllama, FakeOllamaResponse

MODEL = "qwen2.5:3b"
DIGEST = "sha256:syntheticdigest"
PHONE = "+91 98765 43210"
EMAIL = "synthetic.person@example.test"
GOV_ID = "2345 6789 0123"
ROLL = "B25CS1044"
RAW_ID = "<@123456789012345678>"


def _relevance_payload() -> dict[str, Any]:
    return {
        "bucket_id": 7,
        "group_handle": "g2",
        "vertical_name": f"PR {PHONE}",
        "instructions": f"Use only the data {EMAIL}",
        "messages": [
            {
                "message_id": 11,
                "sender_person_id": 41,
                "sender_name": f"Synthetic {ROLL}",
                "event_timestamp": f"2026-01-01T10:00:00 {PHONE}",
                "reply_to_message_id": 10,
                "masked_content": f"Mail {EMAIL} or call {PHONE} id {GOV_ID}",
                "mention_handles": ["@m1"],
            }
        ],
    }


def _proposal_payload() -> dict[str, Any]:
    message = {
        "message_id": 21,
        "sender_name": f"Synthetic {ROLL}",
        "event_timestamp": f"2026-01-01T10:00:00 {PHONE}",
        "reply_reference": 20,
        "content": f"Mail {EMAIL} id {GOV_ID}",
        "mention_handles": ["@m1"],
    }
    return {
        "bucket_id": 7,
        "vertical_name": f"PR {PHONE}",
        "instructions": f"Use only the data {EMAIL}",
        "candidate_messages": [dict(message)],
        "context_messages": [dict(message, message_id=22)],
    }


def test_sanitize_relevance_request_masks_all_text_fields_without_mutation() -> None:
    original = _relevance_payload()
    snapshot = json.loads(json.dumps(original))
    sanitized = sanitize_request("relevance", original)
    assert original == snapshot
    assert sanitized is not original
    assert sanitized["vertical_name"] == "PR [PHONE]"
    assert sanitized["instructions"] == "Use only the data [EMAIL]"
    message = sanitized["messages"][0]
    assert message["sender_name"] == "Synthetic [ROLL_NO]"
    assert message["event_timestamp"] == "2026-01-01T10:00:00 [PHONE]"
    assert message["masked_content"] == "Mail [EMAIL] or call [PHONE] id [GOV_ID]"
    # Non-text fields are preserved unchanged.
    assert message["message_id"] == 11
    assert message["sender_person_id"] == 41
    assert message["reply_to_message_id"] == 10
    assert message["mention_handles"] == ["@m1"]
    assert message["mention_handles"] is not original["messages"][0]["mention_handles"]
    assert sanitized["bucket_id"] == 7
    assert sanitized["group_handle"] == "g2"


def test_sanitize_proposal_request_masks_candidates_and_context_without_mutation() -> None:
    original = _proposal_payload()
    snapshot = json.loads(json.dumps(original))
    sanitized = sanitize_request("proposals", original)
    assert original == snapshot
    assert sanitized["vertical_name"] == "PR [PHONE]"
    assert sanitized["instructions"] == "Use only the data [EMAIL]"
    for key, expected_id in (("candidate_messages", 21), ("context_messages", 22)):
        message = sanitized[key][0]
        assert message["message_id"] == expected_id
        assert message["sender_name"] == "Synthetic [ROLL_NO]"
        assert message["event_timestamp"] == "2026-01-01T10:00:00 [PHONE]"
        assert message["content"] == "Mail [EMAIL] id [GOV_ID]"
        assert message["reply_reference"] == 20
        assert message["mention_handles"] == ["@m1"]


def test_sanitizer_field_behavior_matches_backend_adapter() -> None:
    relevance = _relevance_payload()
    message = relevance["messages"][0]
    backend_safe = assert_safe_request(
        RelevanceRequest(
            bucket_id=7,
            group_handle="g2",
            vertical_name=relevance["vertical_name"],
            instructions=relevance["instructions"],
            messages=(
                BackendContextMessage(
                    message_id=11,
                    sender_person_id=41,
                    sender_name=message["sender_name"],
                    event_timestamp=message["event_timestamp"],
                    reply_to_message_id=10,
                    masked_content=message["masked_content"],
                    mention_handles=("@m1",),
                ),
            ),
        )
    )
    local = sanitize_request("relevance", relevance)
    assert local["vertical_name"] == backend_safe.vertical_name
    assert local["instructions"] == backend_safe.instructions
    assert local["messages"][0]["sender_name"] == backend_safe.messages[0].sender_name
    assert local["messages"][0]["event_timestamp"] == backend_safe.messages[0].event_timestamp
    assert local["messages"][0]["masked_content"] == backend_safe.messages[0].masked_content

    proposals = _proposal_payload()
    candidate = proposals["candidate_messages"][0]
    backend_safe_proposals = assert_safe_request(
        ProposalGenerationRequest(
            bucket_id=7,
            vertical_name=proposals["vertical_name"],
            candidate_messages=(
                ProposalMessage(
                    message_id=21,
                    sender_name=candidate["sender_name"],
                    event_timestamp=candidate["event_timestamp"],
                    reply_reference=20,
                    content=candidate["content"],
                    mention_handles=("@m1",),
                ),
            ),
            context_messages=(),
            instructions=proposals["instructions"],
        )
    )
    local_proposals = sanitize_request("proposals", proposals)
    assert local_proposals["vertical_name"] == backend_safe_proposals.vertical_name
    assert local_proposals["instructions"] == backend_safe_proposals.instructions
    assert (
        local_proposals["candidate_messages"][0]["sender_name"]
        == backend_safe_proposals.candidate_messages[0].sender_name
    )
    assert (
        local_proposals["candidate_messages"][0]["event_timestamp"]
        == backend_safe_proposals.candidate_messages[0].event_timestamp
    )
    assert (
        local_proposals["candidate_messages"][0]["content"]
        == backend_safe_proposals.candidate_messages[0].content
    )


@pytest.mark.parametrize(
    "field",
    ["vertical_name", "instructions", "sender_name", "event_timestamp", "content"],
)
def test_raw_discord_identifiers_are_rejected_in_every_relevance_text_field(
    field: str,
) -> None:
    payload = _relevance_payload()
    message = payload["messages"][0]
    if field in {"sender_name", "event_timestamp"}:
        message[field] = f"{message[field]} {RAW_ID}"
    elif field == "content":
        message["masked_content"] = f"{message['masked_content']} {RAW_ID}"
    else:
        payload[field] = f"{payload[field]} {RAW_ID}"
    with pytest.raises(ConfigError) as local_error:
        sanitize_request("relevance", payload)
    assert RAW_ID not in str(local_error.value)
    assert "PR" not in str(local_error.value)
    with pytest.raises(BackendUnsafeRequestError):
        assert_safe_request(
            RelevanceRequest(
                bucket_id=payload["bucket_id"],
                group_handle=payload["group_handle"],
                vertical_name=payload["vertical_name"],
                instructions=payload["instructions"],
                messages=(
                    BackendContextMessage(
                        message_id=message["message_id"],
                        sender_person_id=message["sender_person_id"],
                        sender_name=message["sender_name"],
                        event_timestamp=message["event_timestamp"],
                        reply_to_message_id=message["reply_to_message_id"],
                        masked_content=message["masked_content"],
                        mention_handles=("@m1",),
                    ),
                ),
            )
        )


@pytest.mark.parametrize(
    "field",
    ["vertical_name", "instructions", "sender_name", "event_timestamp", "content"],
)
def test_raw_discord_identifiers_are_rejected_in_every_proposal_text_field(
    field: str,
) -> None:
    payload = _proposal_payload()
    candidate = payload["candidate_messages"][0]
    if field in {"sender_name", "event_timestamp"}:
        candidate[field] = f"{candidate[field]} {RAW_ID}"
    elif field == "content":
        candidate["content"] = f"{candidate['content']} {RAW_ID}"
    else:
        payload[field] = f"{payload[field]} {RAW_ID}"
    with pytest.raises(ConfigError) as local_error:
        sanitize_request("proposals", payload)
    assert RAW_ID not in str(local_error.value)
    with pytest.raises(BackendUnsafeRequestError):
        assert_safe_request(
            ProposalGenerationRequest(
                bucket_id=payload["bucket_id"],
                vertical_name=payload["vertical_name"],
                candidate_messages=(
                    ProposalMessage(
                        message_id=candidate["message_id"],
                        sender_name=candidate["sender_name"],
                        event_timestamp=candidate["event_timestamp"],
                        reply_reference=candidate["reply_reference"],
                        content=candidate["content"],
                        mention_handles=("@m1",),
                    ),
                ),
                context_messages=(),
                instructions=payload["instructions"],
            )
        )


def test_mask_pii_and_redact_text_cover_synthetic_shapes() -> None:
    text = f"Mail {EMAIL}, call {PHONE}, id {GOV_ID}, roll {ROLL}, raw {RAW_ID}"
    masked = mask_pii(text)
    assert EMAIL not in masked
    assert PHONE not in masked
    assert GOV_ID not in masked
    assert ROLL not in masked
    redacted = redact_text(text)
    assert RAW_ID not in redacted
    assert "[DISCORD_ID]" in redacted
    assert EMAIL not in redacted
    assert PHONE not in redacted
    assert GOV_ID not in redacted
    assert ROLL not in redacted


def test_try_sanitizes_model_request_and_leaves_bucket_unchanged(tmp_path: Path) -> None:
    bucket = tmp_path / "local-privacy.scratch.json"
    payload = {
        "id": "99-local-privacy",
        "synthetic": True,
        "vertical_name": f"PR {PHONE}",
        "messages": [
            {
                "message_id": 1,
                "sender_name": f"Synthetic {EMAIL}",
                "content": f"Need help call {PHONE} id {GOV_ID} roll {ROLL}",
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
                    "assignee_contains": "Synthetic",
                }
            ],
        },
    }
    bucket.write_text(json.dumps(payload), encoding="utf-8")
    original_bytes = bucket.read_bytes()
    captured: list[dict[str, Any]] = []

    def responder(
        method: str, path: str, body: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        if method == "POST" and path == "/api/chat":
            assert body is not None
            content = body["messages"][1]["content"]
            start = content.index("DATA_JSON_BEGIN\n") + len("DATA_JSON_BEGIN\n")
            end = content.index("\nDATA_JSON_END", start)
            data = json.loads(content[start:end])
            captured.append(data)
            return FakeOllamaResponse(
                body={
                    "model": MODEL,
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(
                            {"decisions": [{"message_id": 1, "decision": "RELEVANT"}]}
                        ),
                    },
                    "done": True,
                }
            )
        return FakeOllamaResponse(status=404, body={"error": "not found"})

    with FakeOllama(responder=responder) as upstream:
        assert (
            run_try(
                file=str(bucket),
                stage="relevance",
                model=MODEL,
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
    assert bucket.read_bytes() == original_bytes
    assert len(captured) == 1
    data = captured[0]
    assert data["vertical_name"] == "PR [PHONE]"
    assert data["instructions"] == DEFAULT_INSTRUCTIONS
    message = data["messages"][0]
    assert message["sender_name"] == "Synthetic [EMAIL]"
    assert message["masked_content"] == (
        "Need help call [PHONE] id [GOV_ID] roll [ROLL_NO]"
    )
    assert message["message_id"] == 1
    serialized = json.dumps(captured)
    for secret in (PHONE, EMAIL, GOV_ID, ROLL):
        assert secret not in serialized


def test_try_rejects_raw_discord_identifier_before_any_model_call(
    tmp_path: Path,
) -> None:
    bucket = tmp_path / "local-raw-id.scratch.json"
    payload = {
        "id": "99-local-raw-id",
        "synthetic": True,
        "vertical_name": "PR",
        "messages": [
            {
                "message_id": 1,
                "sender_name": "Synthetic Sender",
                "content": f"Please help {RAW_ID} privately",
            }
        ],
        "expected": {
            "relevant_ids": [1],
            "irrelevant_ids": [],
            "proposal_count": 0,
            "proposals": [],
        },
    }
    bucket.write_text(json.dumps(payload), encoding="utf-8")
    original_bytes = bucket.read_bytes()

    def fail_if_called(
        method: str, path: str, body: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        raise AssertionError("model must not be called for an unsafe request")

    with FakeOllama(responder=fail_if_called) as upstream:
        with pytest.raises(ConfigError) as error:
            run_try(
                file=str(bucket),
                stage="relevance",
                model=MODEL,
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
        assert upstream.requests == []
    assert RAW_ID not in str(error.value)
    assert "privately" not in str(error.value)
    assert bucket.read_bytes() == original_bytes


def _canonical_dataset(path: Path, *, vertical_name: str) -> Path:
    document = {
        "format": "asec-realcheck-dataset",
        "version": 1,
        "dataset": {"id": "privacy-synthetic", "version": "1"},
        "metadata": {
            "vertical_name": vertical_name,
            "categories": {"supply": {"description": None, "requires_context": False}},
            "roles": {"AH": {"description": None}},
            "relevance_labels": {"ACCEPT": True, "REJECT": False},
            "assignment_modes": {"DIRECT": "EXPLICIT", "ANYONE": "OPEN"},
        },
        "records": [
            {
                "id": "privacy-1",
                "date": "2026-01-20",
                "sender": {"id": "98765 43210", "role": "AH"},
                "content": f"Mail {EMAIL} call {PHONE} id {GOV_ID} roll {ROLL}",
                "annotations": {
                    "relevance": "ACCEPT",
                    "assignment_mode": "DIRECT",
                    "category": "supply",
                    "label": "synthetic",
                },
                "source": {"file": "privacy-synthetic.json", "line": 1},
            }
        ],
    }
    write_canonical_dataset(document, path)
    return path


def test_realcheck_masks_sender_metadata_vertical_and_inputs_in_model_requests(
    tmp_path: Path,
) -> None:
    dataset_path = _canonical_dataset(
        tmp_path / "privacy.canonical.json", vertical_name=f"PR {PHONE}"
    )
    state = tmp_path / "privacy-state.json"
    captured: list[dict[str, Any]] = []

    def responder(
        method: str, path: str, body: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        if method == "POST" and path == "/api/chat":
            assert body is not None
            content = body["messages"][1]["content"]
            start = content.index("DATA_JSON_BEGIN\n") + len("DATA_JSON_BEGIN\n")
            end = content.index("\nDATA_JSON_END", start)
            data = json.loads(content[start:end])
            captured.append(data)
            if "candidate_messages" in data:
                output: dict[str, Any] = {"proposals": []}
            else:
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

    with FakeOllama(responder=responder) as upstream:
        assert (
            run_realcheck(
                dataset=str(dataset_path),
                models=MODEL,
                dry_run=False,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
    relevance = [data for data in captured if "messages" in data]
    assert relevance
    payload = relevance[0]
    assert payload["vertical_name"] == "PR [PHONE]"
    assert payload["instructions"] == DEFAULT_INSTRUCTIONS
    message = payload["messages"][0]
    assert message["sender_name"] == "[PHONE] (AH)"
    assert message["masked_content"] == (
        "Mail [EMAIL] call [PHONE] id [GOV_ID] roll [ROLL_NO]"
    )
    serialized = json.dumps(captured)
    for secret in (PHONE, EMAIL, GOV_ID, ROLL, "98765", "43210"):
        assert secret not in serialized


def test_realcheck_report_and_state_redact_pii_and_raw_identifiers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dataset_path = _canonical_dataset(
        tmp_path / "privacy.canonical.json", vertical_name=f"PR {PHONE}"
    )
    state = tmp_path / "privacy-state.json"
    assert (
        run_realcheck(
            dataset=str(dataset_path),
            dry_run=True,
            state=str(state),
            env={},
        )
        == 0
    )
    report = capsys.readouterr().out
    for forbidden in (PHONE, "98765", "43210", EMAIL, GOV_ID, ROLL):
        assert forbidden not in report
    assert "PR [PHONE]" in report
    # Fake output descriptions contain the masked content only, never raw PII.
    state_text = state.read_text(encoding="utf-8")
    for forbidden in (PHONE, "98765", "43210", EMAIL, GOV_ID, ROLL):
        assert forbidden not in state_text
    assert json.loads(state_text)["entries"]


def test_compare_state_redacts_model_generated_personal_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "compare-privacy-state.json"

    def responder(
        method: str, path: str, body: dict[str, Any] | None
    ) -> FakeOllamaResponse:
        if method == "GET" and path == "/api/tags":
            return FakeOllamaResponse(
                body={"models": [{"name": MODEL, "model": MODEL, "digest": DIGEST}]}
            )
        if method == "POST" and path == "/api/chat":
            assert body is not None
            content = body["messages"][1]["content"]
            start = content.index("DATA_JSON_BEGIN\n") + len("DATA_JSON_BEGIN\n")
            end = content.index("\nDATA_JSON_END", start)
            data = json.loads(content[start:end])
            if "candidate_messages" in data:
                candidates = data["candidate_messages"]
                output = {
                    "proposals": [
                        {
                            "primary_message_id": candidates[0]["message_id"],
                            "ptype": "TASK",
                            "description": f"Call {PHONE} mail {EMAIL}",
                            "assignment_mode": "EXPLICIT",
                            "proposed_assignees": [
                                f"{PHONE}",
                                EMAIL,
                                ROLL,
                                RAW_ID,
                            ],
                            "people_needed": None,
                            "people_needed_unlimited": 0,
                            "task_type": "INTERNAL",
                            "suggested_responsible_vertical": data["vertical_name"],
                            "affected_verticals": [data["vertical_name"]],
                            "attributes": [],
                        }
                    ]
                    if candidates
                    else []
                }
            else:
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

    with FakeOllama(responder=responder) as upstream:
        assert (
            run_compare(
                models=MODEL,
                state=str(state),
                env={"MODEL_SERVICE_OLLAMA_URL": upstream.url},
            )
            == 0
        )
    report = capsys.readouterr().out
    state_text = state.read_text(encoding="utf-8")
    for forbidden in (PHONE, "98765", "43210", EMAIL, ROLL, RAW_ID):
        assert forbidden not in state_text
        assert forbidden not in report
    assert "[PHONE]" in state_text
    assert "[EMAIL]" in state_text
    assert "[ROLL_NO]" in state_text
    assert "[DISCORD_ID]" in state_text
