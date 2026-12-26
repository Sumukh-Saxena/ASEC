"""The one-command demo pipeline (FR-ING..FR-NOT; project demo slice).

The demo drives the real ingestion, bucketing, relevance, proposal, review,
task, approval and delivery services with scripted fake model objects. These
tests pin the three refusal gates, the exact stage counts, determinism, the
recorded retry and denial evidence, the ambiguous-name rule, the volunteer
candidate rule and the role dashboards the finished database produces.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.config import Config  # noqa: E402
from backend.demo import DemoError, run_demo  # noqa: E402
from backend.notification_delivery import (  # noqa: E402
    ConsoleOtpSender,
    RecordingOtpSender,
)
from tests.api_fixtures import (  # noqa: E402
    ApiHarness,
    Clock,
    build_app,
    query,
)

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent

#: A strict phone-number shape: at least ten digits in three separated groups.
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?\(?\d{3,5}\)?[\s.-]?"
    r"\d{3,5}[\s.-]?\d{3,5}(?!\d)"
)

STAGE_EXPECTATIONS = {
    "ingest-group-1": {
        "messages": 10,
        "groups": 1,
        "buckets_open": 0,
        "buckets_processed": 0,
        "buckets_awaiting_recovery": 0,
        "relevance_relevant": 0,
        "relevance_irrelevant": 0,
        "relevance_failed": 0,
        "proposals_pending": 0,
        "tasks": 0,
        "denials": 0,
    },
    "tick-1": {
        "messages": 10,
        "groups": 1,
        "buckets_open": 1,
        "buckets_processed": 0,
        "buckets_awaiting_recovery": 0,
        "relevance_relevant": 0,
        "relevance_irrelevant": 0,
        "relevance_failed": 0,
        "proposals_pending": 0,
    },
    "tick-2": {
        "messages": 10,
        "groups": 1,
        "buckets_open": 0,
        "buckets_processed": 0,
        "buckets_awaiting_recovery": 1,
        "relevance_relevant": 0,
        "relevance_irrelevant": 0,
        "relevance_failed": 1,
        "proposals_pending": 0,
    },
    "ingest-group-2": {
        "messages": 20,
        "groups": 2,
    },
    "tick-3": {
        "messages": 20,
        "groups": 2,
        "buckets_open": 1,
        "buckets_processed": 1,
        "buckets_awaiting_recovery": 0,
        "relevance_relevant": 7,
        "relevance_irrelevant": 3,
        "relevance_failed": 1,
        "proposals_pending": 4,
    },
    "ingest-group-3": {
        "messages": 30,
        "groups": 3,
    },
    "tick-4": {
        "messages": 30,
        "groups": 3,
        "buckets_open": 1,
        "buckets_processed": 2,
        "relevance_relevant": 13,
        "relevance_irrelevant": 7,
        "relevance_failed": 1,
        "proposals_pending": 8,
    },
    "tick-5": {
        "messages": 30,
        "groups": 3,
        "buckets_open": 0,
        "buckets_processed": 3,
        "relevance_relevant": 19,
        "relevance_irrelevant": 11,
        "relevance_failed": 1,
        "proposals_pending": 12,
        "tasks": 0,
    },
    "human-actions": {
        "proposals_pending": 2,
        "proposals_accepted": 9,
        "proposals_rejected": 1,
        "tasks": 8,
        "assignments_awaiting": 0,
        "assignments_accepted": 12,
        "denials": 1,
    },
    "delivery-1": {
        "notifications_failed": 1,
    },
    "delivery-2": {
        "notifications_pending": 0,
        "notifications_failed": 0,
    },
}


@pytest.fixture()
def result(tmp_path: Path):
    database = tmp_path / "demo.db"
    return run_demo(database, out=io.StringIO())


def _stage(result, name):
    return result.stage(name)


def test_refuses_database_inside_repository_and_writes_nothing() -> None:
    database = REPOSITORY_ROOT / "demo-should-not-exist.db"
    assert not database.exists()
    try:
        with pytest.raises(DemoError):
            run_demo(database, out=io.StringIO())
        assert not database.exists()
    finally:
        database.unlink(missing_ok=True)


def test_refuses_existing_database_and_leaves_it_untouched(tmp_path: Path) -> None:
    database = tmp_path / "existing.db"
    database.write_bytes(b"not a demo database")
    with pytest.raises(DemoError):
        run_demo(database, out=io.StringIO())
    assert database.read_bytes() == b"not a demo database"


def test_refuses_when_asec_production_is_set(tmp_path: Path) -> None:
    database = tmp_path / "production.db"
    with pytest.raises(DemoError):
        run_demo(
            database,
            config=Config({"ASEC_PRODUCTION": "1"}),
            out=io.StringIO(),
        )
    assert not database.exists()


def test_every_stage_has_the_expected_counts(result) -> None:
    seen = {stage.name: stage for stage in result.stages}
    assert set(seen) == set(STAGE_EXPECTATIONS)
    for name, expected in STAGE_EXPECTATIONS.items():
        stage = seen[name]
        for field, value in expected.items():
            assert getattr(stage, field) == value, (name, field)


def test_two_runs_produce_the_same_trace_and_structure(tmp_path: Path) -> None:
    first_database = tmp_path / "first.db"
    second_database = tmp_path / "second.db"
    first = run_demo(first_database, out=io.StringIO())
    second = run_demo(second_database, out=io.StringIO())
    assert first.stages == second.stages
    assert first.evidence == second.evidence
    assert first.trace.replace(str(first_database), "<db>") == second.trace.replace(
        str(second_database), "<db>"
    )


def test_retry_evidence_and_failure_never_irrelevant(result) -> None:
    first_settle = _stage(result, "tick-2")
    assert first_settle.relevance_failed == 1
    assert first_settle.relevance_relevant == 0
    assert first_settle.relevance_irrelevant == 0

    attempts = query(
        result.database,
        "SELECT outcome FROM processing_attempt"
        " WHERE stage = 'RELEVANCE_CLASSIFICATION' ORDER BY id",
    )
    outcomes = [str(row["outcome"]) for row in attempts]
    assert outcomes.count("FAILED_RETRYABLE") == 1
    assert "SUCCEEDED" in outcomes

    bucket_one_irrelevant = query(
        result.database,
        "SELECT COUNT(*) AS n FROM relevance_decision"
        " WHERE bucket_id = 1 AND decision = 'IRRELEVANT'",
    )[0]["n"]
    assert bucket_one_irrelevant == 3

    first_delivery = _stage(result, "delivery-1")
    final_delivery = _stage(result, "delivery-2")
    assert first_delivery.notifications_failed == 1
    assert final_delivery.notifications_failed == 0
    attempted = query(
        result.database,
        "SELECT notification_id, outcome FROM notification_attempt ORDER BY id",
    )
    failed_ids = {
        int(row["notification_id"])
        for row in attempted
        if str(row["outcome"]) == "FAILED"
    }
    sent_ids = {
        int(row["notification_id"])
        for row in attempted
        if str(row["outcome"]) == "SENT"
    }
    assert len(failed_ids) == 1
    assert failed_ids <= sent_ids


def test_ambiguous_rahul_does_not_accept_or_assign(result) -> None:
    assert result.evidence_value("rahul_proposals") == 0
    assert result.evidence_value("rahul_tasks") == 0
    assert result.evidence_value("rahul_awaiting_assignments") == 2
    rows = query(
        result.database,
        "SELECT COUNT(*) AS n FROM proposal AS p"
        " JOIN source_message AS m ON m.id = p.primary_message_id"
        " WHERE m.source_message_id = 'demo-g1-04'",
    )
    assert int(rows[0]["n"]) == 0


def test_relevant_volunteer_message_yields_no_proposal(result) -> None:
    decision = query(
        result.database,
        "SELECT rd.decision FROM relevance_decision AS rd"
        " JOIN source_message AS m ON m.id = rd.message_id"
        " WHERE m.source_message_id = 'demo-g2-10'",
    )
    assert [str(row["decision"]) for row in decision] == ["RELEVANT"]
    proposals = query(
        result.database,
        "SELECT COUNT(*) AS n FROM proposal AS p"
        " JOIN source_message AS m ON m.id = p.primary_message_id"
        " WHERE m.source_message_id = 'demo-g2-10'",
    )
    assert int(proposals[0]["n"]) == 0


def test_recorded_denial_from_the_unauthorized_attempt(result) -> None:
    rows = query(
        result.database,
        "SELECT operation, reason, subject_type FROM authorization_denial",
    )
    assert len(rows) == 1
    assert str(rows[0]["operation"]) == "PROPOSAL_REVIEW"
    assert str(rows[0]["subject_type"]) == "PROPOSAL"


def test_trace_never_prints_a_phone_number(result) -> None:
    # The demo trace includes a command hint containing its temporary database
    # path. Pytest's per-test directory can contain arbitrary digit sequences,
    # so mask that path before checking phone-shaped output.
    trace = result.trace.replace(str(result.database), "<temporary-database>")
    assert PHONE_PATTERN.search(trace) is None


def test_console_otp_sender_accepts_the_resulting_database(result) -> None:
    rows = query(
        result.database,
        "SELECT roll_number, discord_user_id FROM person"
        " WHERE discord_user_id IS NOT NULL ORDER BY id",
    )
    people = [(str(row["roll_number"]), str(row["discord_user_id"])) for row in rows]
    assert people
    assert all(discord.startswith("fake-") for _roll, discord in people)
    ConsoleOtpSender(production=False, people=people)


def test_role_dashboards_expose_the_demo_state(result) -> None:
    database = Path(result.database)
    clock = Clock("2026-12-01T12:00:00+00:00")
    sender = RecordingOtpSender()
    app = build_app(database, clock=clock, sender=sender)
    harness = ApiHarness(app=app, clock=clock, sender=sender, database=database)

    def get(roll_number: str, path: str):
        token = harness.sign_in(roll_number)
        return harness.call(
            "GET", path, headers={"authorization": f"Bearer {token}"}
        )

    ah = get("fake-AH-PR-01", "/dashboard/ah")
    assert ah.status == 200
    ah_body = ah.json()
    assert ah_body["counts"]["review_queue"] == 2
    assert ah_body["counts"]["created_tasks"] == 5
    assert ah_body["counts"]["volunteers"] > 0

    volunteer = get("fake-VOL-PR-01-01", "/dashboard/volunteer")
    assert volunteer.status == 200
    volunteer_body = volunteer.json()
    assert volunteer_body["counts"]["tasks"] == 2
    assert volunteer_body["counts"]["open_tasks"] == 2
    assert volunteer_body["counts"]["notifications"] > 0

    head = get("fake-HEAD-PR", "/dashboard/head")
    assert head.status == 200
    head_body = head.json()
    assert head_body["counts"]["people"] == 6
    assert head_body["counts"]["tasks"] == 6
    assert head_body["counts"]["cross_vertical_tasks"] >= 1

    fc_overview = get("fake-FC-01", "/festival/overview")
    assert fc_overview.status == 200
    overview = fc_overview.json()
    assert [vertical["name"] for vertical in overview["verticals"]] == [
        "PR",
        "ATS",
        "Security",
    ]
    assert [head["name"] for head in overview["verticals"][0]["heads"]] == [
        "Fake PR Head"
    ]
    assert overview["verticals"][0]["task_progress"]["total"] > 0

    fco_heads = get("fake-FCO-01", "/festival/heads")
    assert fco_heads.status == 200
    heads = fco_heads.json()["heads"]
    assert [head["name"] for head in heads] == [
        "Fake PR Head",
        "Fake ATS Head",
        "Fake Security Head",
    ]
    assert [head["verticals"][0]["name"] for head in heads] == [
        "PR",
        "ATS",
        "Security",
    ]

    assert get("fake-FCO-01", "/festival/overview").status == 200
    assert get("fake-FC-01", "/festival/heads").status == 200

    for roll in (
        "fake-FC-01",
        "fake-FCO-01",
        "fake-AH-PR-01",
        "fake-HEAD-PR",
        "fake-VOL-PR-01-01",
    ):
        refused = get(roll, "/dashboard/admin")
        assert refused.status == 403
        assert refused.json()["error"]["code"] == "FORBIDDEN"
