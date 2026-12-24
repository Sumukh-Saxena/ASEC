"""Server-side festival-scoped consent enforcement across API, context, and AI."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.__main__ import PRODUCTION_DB_PATH_KEY, main
from backend.ai_context import bucket_message_entries
from backend.bucket_lifecycle import BucketState, bucket_processing_state
from backend.config import Config
from backend.db.connection import connect
from backend.privacy import (
    ConsentPolicy,
    load_privacy_notice,
)
from backend.proposals import (
    ProposalGenerationRequest,
    ProposalPolicy,
    ProposalResponse,
    run_proposal_pass,
)
from backend.relevance import (
    MessageDecision,
    RelevanceOutcome,
    RelevanceRequest,
    RelevanceResponse,
    run_relevance_pass,
)
from tests.api_fixtures import (
    AH_ROLL,
    VOLUNTEER_ROLL,
    api_config,
    build_app,
    build_harness,
)
from tests.test_run_live import FakeTransport, _entry, _http, _json

NOTICE_VERSION = "notice-2026-v1"
NOTICE_TEXT = "Approved festival privacy notice.\n"


class RecordingClassifier:
    def __init__(self) -> None:
        self.requests: list[RelevanceRequest] = []

    def classify(self, request: RelevanceRequest) -> RelevanceResponse:
        self.requests.append(request)
        return RelevanceResponse(
            decisions=tuple(
                MessageDecision(message_id=m.message_id, decision="RELEVANT")
                for m in request.messages
            ),
            model_id="test-model",
            model_version="1.0",
            prompt_version="rel-v1",
        )


class RecordingGenerator:
    def __init__(self) -> None:
        self.requests: list[ProposalGenerationRequest] = []

    def generate(self, request: ProposalGenerationRequest) -> ProposalResponse:
        self.requests.append(request)
        return ProposalResponse(
            proposals=(),
            model_id="test-model",
            model_version="1.0",
            prompt_version="prop-v1",
        )


def _notice_file(tmp_path: Path, text: str = NOTICE_TEXT) -> Path:
    path = tmp_path / "privacy-notice.txt"
    path.write_text(text, encoding="utf-8")
    return path


def _seed_bucket(connection: sqlite3.Connection) -> tuple[int, int, int, int]:
    connection.execute(
        "INSERT INTO source_group (id, vertical_id, discord_channel_id)"
        " VALUES (1, 1, 'chan-1')"
    )
    connection.execute(
        "INSERT INTO bucket (id, group_id, start_event_timestamp,"
        " end_event_timestamp, processing_state)"
        " VALUES (1, 1, '2026-12-01T10:00:00+00:00', '2026-12-01T10:05:00+00:00', 'CLOSED')"
    )
    ah_id = int(
        connection.execute(
            "SELECT id FROM person WHERE roll_number = ?", (AH_ROLL,)
        ).fetchone()[0]
    )
    vol_id = int(
        connection.execute(
            "SELECT id FROM person WHERE roll_number = ?", (VOLUNTEER_ROLL,)
        ).fetchone()[0]
    )
    messages = [
        (101, 1, "m-101", ah_id, "AH task: stage lights by 5pm"),
        (102, 1, "m-102", vol_id, "Volunteer unconsented secret chat"),
        (103, 1, "m-103", None, "Unknown sender discord chat"),
    ]
    for mid, gid, smid, sender_id, content in messages:
        connection.execute(
            "INSERT INTO source_message"
            " (id, group_id, source, source_message_id, sender_person_id,"
            "  event_timestamp, received_at, content, flag_unknown_sender)"
            " VALUES (?, ?, 'discord', ?, ?, '2026-12-01T10:01:00+00:00',"
            "  '2026-12-01T10:01:00+00:00', ?, ?)",
            (mid, gid, smid, sender_id, content, 1 if sender_id is None else 0),
        )
        connection.execute(
            "INSERT INTO bucket_message (bucket_id, message_id, group_id) VALUES (1, ?, 1)",
            (mid,),
        )
    connection.execute(
        "INSERT INTO message_mention (message_id, mentioned_discord_user_id, position)"
        " VALUES (102, '999999999999999999', 0)"
    )
    connection.commit()
    return 1, 101, 102, 103


def test_one_time_consent_for_festival_allows_ai_and_excludes_ineligible_messages(
    tmp_path: Path,
) -> None:
    notice_path = _notice_file(tmp_path)
    cfg = api_config(
        {
            "FESTIVAL_ID": "fest-2026",
            "PRIVACY_NOTICE_VERSION": NOTICE_VERSION,
            "PRIVACY_NOTICE_FILE": str(notice_path),
        }
    )
    harness = build_harness(tmp_path, config=cfg)

    ah_headers = {"authorization": f"Bearer {harness.sign_in(AH_ROLL)}"}
    first = harness.call(
        "POST",
        "/me/consent",
        headers=ah_headers,
        json_body={"notice_version": NOTICE_VERSION},
    )
    assert first.status == 201
    # Repeating acceptance for the same festival is idempotent (no duplicate needed)
    second = harness.call(
        "POST",
        "/me/consent",
        headers=ah_headers,
        json_body={"notice_version": NOTICE_VERSION},
    )
    assert second.status == 200

    notice = load_privacy_notice(cfg)
    assert notice is not None
    policy = ConsentPolicy(
        festival_id="fest-2026",
        notice_version=notice.version,
        text_sha256=notice.text_sha256,
    )

    connection = connect(harness.database)
    try:
        bucket_id, ah_msg_id, vol_msg_id, unknown_msg_id = _seed_bucket(connection)
        entries, handle_map = bucket_message_entries(
            connection, bucket_id, consent_policy=policy
        )
        assert [e.message_id for e in entries] == [ah_msg_id]
        assert handle_map == ()

        classifier = RecordingClassifier()
        rel = run_relevance_pass(connection, classifier, consent_policy=policy)
        assert len(rel.outcomes) == 1
        assert [m.message_id for m in classifier.requests[0].messages] == [ah_msg_id]

        generator = RecordingGenerator()
        run_proposal_pass(
            connection,
            generator,
            policy=ProposalPolicy(require_source_vertical_membership=False),
            consent_policy=policy,
        )
        assert [m.message_id for m in generator.requests[0].context_messages] == [ah_msg_id]
        assert [m.message_id for m in generator.requests[0].candidate_messages] == [ah_msg_id]
        assert vol_msg_id not in [m.message_id for m in generator.requests[0].context_messages]
        assert unknown_msg_id not in [m.message_id for m in generator.requests[0].context_messages]
    finally:
        connection.close()


def test_previous_festival_consent_does_not_count_for_current_festival(
    tmp_path: Path,
) -> None:
    notice_path = _notice_file(tmp_path)
    harness = build_harness(
        tmp_path,
        config=api_config(
            {
                "FESTIVAL_ID": "fest-2025",
                "PRIVACY_NOTICE_VERSION": NOTICE_VERSION,
                "PRIVACY_NOTICE_FILE": str(notice_path),
            }
        ),
    )
    ah_headers = {"authorization": f"Bearer {harness.sign_in(AH_ROLL)}"}
    assert (
        harness.call(
            "POST",
            "/me/consent",
            headers=ah_headers,
            json_body={"notice_version": NOTICE_VERSION},
        ).status
        == 201
    )

    # Switch active festival to fest-2026: API must show accepted_version=None
    cfg_2026 = api_config(
        {
            "FESTIVAL_ID": "fest-2026",
            "PRIVACY_NOTICE_VERSION": NOTICE_VERSION,
            "PRIVACY_NOTICE_FILE": str(notice_path),
        }
    )
    harness.app = build_app(
        harness.database,
        clock=harness.clock,
        sender=harness.sender,
        config=cfg_2026,
    )
    status = harness.call("GET", "/me/consent", headers=ah_headers)
    assert status.status == 200
    assert status.json()["accepted_version"] is None

    notice = load_privacy_notice(cfg_2026)
    assert notice is not None
    policy_2026 = ConsentPolicy(
        festival_id="fest-2026",
        notice_version=notice.version,
        text_sha256=notice.text_sha256,
    )
    connection = connect(harness.database)
    try:
        bucket_id, *_rest = _seed_bucket(connection)
        entries, _ = bucket_message_entries(
            connection, bucket_id, consent_policy=policy_2026
        )
        assert entries == ()
    finally:
        connection.close()


def test_production_run_live_refuses_to_start_without_privacy_notice(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    harness = build_harness(tmp_path, config=api_config())
    transport = FakeTransport([_http(_json([_entry("1", "hi")]))])

    code = main(
        ["run-live", "--once"],
        config=Config(
            {
                "ASEC_PRODUCTION": "true",
                "DISCORD_BOT_TOKEN": "test-token",
                PRODUCTION_DB_PATH_KEY: str(harness.database),
            }
        ),
        transport=transport,
    )

    captured = capsys.readouterr()
    assert code == 2
    assert "PRIVACY_NOTICE_VERSION" in captured.err


def test_missing_consent_for_one_user_does_not_block_other_consented_user(
    tmp_path: Path,
) -> None:
    notice_path = _notice_file(tmp_path)
    cfg = api_config(
        {
            "FESTIVAL_ID": "fest-2026",
            "PRIVACY_NOTICE_VERSION": NOTICE_VERSION,
            "PRIVACY_NOTICE_FILE": str(notice_path),
        }
    )
    harness = build_harness(tmp_path, config=cfg)
    vol_headers = {"authorization": f"Bearer {harness.sign_in(VOLUNTEER_ROLL)}"}
    assert (
        harness.call(
            "POST",
            "/me/consent",
            headers=vol_headers,
            json_body={"notice_version": NOTICE_VERSION},
        ).status
        == 201
    )
    notice = load_privacy_notice(cfg)
    assert notice is not None
    policy = ConsentPolicy(
        festival_id="fest-2026",
        notice_version=notice.version,
        text_sha256=notice.text_sha256,
    )
    connection = connect(harness.database)
    try:
        bucket_id, _ah_id, vol_id, _unk_id = _seed_bucket(connection)
        entries, _ = bucket_message_entries(
            connection, bucket_id, consent_policy=policy
        )
        assert [e.message_id for e in entries] == [vol_id]
    finally:
        connection.close()


def test_all_unconsented_bucket_is_withheld_without_a_model_call(
    tmp_path: Path,
) -> None:
    """Consent excluding every member message never records a fake AI pass."""
    notice_path = _notice_file(tmp_path)
    cfg = api_config(
        {
            "FESTIVAL_ID": "fest-2026",
            "PRIVACY_NOTICE_VERSION": NOTICE_VERSION,
            "PRIVACY_NOTICE_FILE": str(notice_path),
        }
    )
    harness = build_harness(tmp_path, config=cfg)
    notice = load_privacy_notice(cfg)
    assert notice is not None
    policy = ConsentPolicy(
        festival_id="fest-2026",
        notice_version=notice.version,
        text_sha256=notice.text_sha256,
    )
    connection = connect(harness.database)
    try:
        bucket_id, ah_msg_id, _vol_msg_id, _unknown_msg_id = _seed_bucket(connection)
        # No consent recorded yet: AH, volunteer and unknown sender are all
        # ineligible, so the bucket has members but zero eligible messages.
        classifier = RecordingClassifier()
        result = run_relevance_pass(connection, classifier, consent_policy=policy)

        assert classifier.requests == []
        (outcome,) = result.outcomes
        assert outcome.status is RelevanceOutcome.WITHHELD
        assert outcome.attempt_ids == ()
        assert outcome.decision_count == 0
        assert bucket_processing_state(connection, bucket_id) is BucketState.CLOSED
        assert (
            connection.execute("SELECT COUNT(*) FROM processing_attempt").fetchone()[0]
            == 0
        )
        assert (
            connection.execute("SELECT COUNT(*) FROM relevance_decision").fetchone()[0]
            == 0
        )
        flags = connection.execute(
            "SELECT flag_unclassified FROM source_message"
        ).fetchall()
        assert all(int(row["flag_unclassified"]) == 0 for row in flags)

        # Consent later recorded: the same bucket is classified normally.
        ah_id = int(
            connection.execute(
                "SELECT sender_person_id FROM source_message WHERE id = ?",
                (ah_msg_id,),
            ).fetchone()[0]
        )
        connection.execute(
            "INSERT INTO consent_record (person_id, festival_id, notice_version,"
            " accepted_at, text_sha256) VALUES (?, ?, ?, ?, ?)",
            (
                ah_id,
                policy.festival_id,
                policy.notice_version,
                "2026-12-01T10:06:00+00:00",
                policy.text_sha256,
            ),
        )
        connection.commit()
        second = run_relevance_pass(connection, classifier, consent_policy=policy)

        assert [m.message_id for m in classifier.requests[0].messages] == [ah_msg_id]
        assert second.outcomes[0].status is RelevanceOutcome.CLASSIFIED
        assert bucket_processing_state(connection, bucket_id) is BucketState.PROCESSED
    finally:
        connection.close()
