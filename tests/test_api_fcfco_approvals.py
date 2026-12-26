"""FCO authority on pending AH cross-vertical approval requests only."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.db.connection import connect  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    AH_ROLL,
    HEAD_ROLL,
    VOLUNTEER_ROLL,
    ApiHarness,
    add_person,
    build_harness,
    count,
    make_approval,
    make_task,
    query,
    seed_world,
)


def _global_person(harness: ApiHarness, person_id: int, role: str, roll: str) -> None:
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " active, roll_number) VALUES (?, ?, ?, ?, ?, 1, ?)",
            (person_id, f"{role} Coordinator", f"user-{person_id}",
             f"synthetic-phone-{person_id}", role, roll),
        )
        connection.commit()
    finally:
        connection.close()


def _harness(tmp_path: Path) -> ApiHarness:
    harness = build_harness(tmp_path)
    seed_world(harness.database)
    _global_person(harness, 20, "FC", "R-FC")
    _global_person(harness, 21, "FCO", "R-FCO")
    add_person(
        harness.database,
        person_id=8,
        name="Target Head",
        role="Head",
        roll_number="R-TARGET-HEAD",
        discord_id="100000000000000008",
        vertical_id=2,
    )
    add_person(
        harness.database,
        person_id=9,
        name="Target AH",
        role="AH",
        roll_number="R-TARGET-AH",
        discord_id="100000000000000009",
        vertical_id=2,
    )
    return harness


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _pending_request(
    harness: ApiHarness, *, source_vertical_id: int = 1, target_vertical_id: int = 2
) -> tuple[int, int]:
    task_id = make_task(
        harness.database,
        creator_id=3,
        source_vertical_id=source_vertical_id,
        responsible_vertical_id=target_vertical_id,
        approval_state="PENDING",
    )
    request_id = make_approval(
        harness.database,
        task_id,
        requested_by=3,
        recipients=(8, 9),
    )
    return task_id, request_id


def _escalate(harness: ApiHarness, request_id: int) -> None:
    raised = harness.call(
        "POST", "/coordination/escalations", headers=_headers(harness, "R-TARGET-AH"),
        json_body={
            "item_type": "APPROVAL_REQUEST", "item_id": request_id,
            "title": "Coordination requested", "description": "Receiving leaders requested review",
        },
    )
    assert raised.status == 201, raised.body


def test_fco_without_verticals_lists_reads_and_decides_cross_vertical_request(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id, request_id = _pending_request(harness)
    headers = _headers(harness, "R-FCO")

    listed = harness.call("GET", "/approvals", headers=headers)
    assert listed.status == 200, listed.body
    assert listed.json()["approvals"] == []
    read = harness.call("GET", f"/approvals/{request_id}", headers=headers)
    assert read.status == 200, read.body
    assert read.json()["approval"]["task_id"] == task_id
    assert read.json()["approval"]["can_decide"] is False
    refused = harness.call(
        "POST", f"/approvals/{request_id}/decision", headers=headers,
        json_body={"decision": "APPROVED"},
    )
    assert refused.status == 403
    assert count(harness.database, "approval_decision") == 0
    _escalate(harness, request_id)
    escalated = harness.call("GET", "/approvals", headers=headers).json()["approvals"]
    assert [item["request_id"] for item in escalated] == [request_id]
    assert escalated[0]["can_decide"] is True

    decided = harness.call(
        "POST",
        f"/approvals/{request_id}/decision",
        headers=headers,
        json_body={"decision": "APPROVED", "message": "Approved by festival"},
    )
    assert decided.status == 200, decided.body
    assert decided.json()["decision"] == "APPROVED"
    assert decided.json()["changed"] is True
    assert count(harness.database, "approval_decision") == 1
    decision = query(
        harness.database,
        "SELECT decided_by FROM approval_decision WHERE request_id = ?",
        (request_id,),
    )[0]
    assert decision["decided_by"] == 21
    history = query(
        harness.database,
        "SELECT actor_person_id, actor_role, actor_vertical_id"
        " FROM task_history WHERE task_id = ? AND field_name = 'approval_state'",
        (task_id,),
    )[0]
    assert (history["actor_person_id"], history["actor_role"]) == (21, "FCO")
    assert history["actor_vertical_id"] is None


def test_fco_decision_notifies_requester_and_target_head_ahs_with_fco_name(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    _task_id, request_id = _pending_request(harness)
    _escalate(harness, request_id)
    response = harness.call(
        "POST",
        f"/approvals/{request_id}/decision",
        headers=_headers(harness, "R-FCO"),
        json_body={"decision": "DENIED"},
    )
    assert response.status == 200, response.body

    notifications = query(
        harness.database,
        "SELECT event_type, recipient_person_id FROM notification"
        " WHERE approval_request_id = ? ORDER BY recipient_person_id",
        (request_id,),
    )
    assert [(row["event_type"], row["recipient_person_id"]) for row in notifications] == [
        ("CROSS_VERTICAL_DECISION", 3),
        ("CROSS_VERTICAL_DECISION", 8),
        ("CROSS_VERTICAL_DECISION", 9),
    ]

    requester_notifications = harness.call(
        "GET", "/notifications", headers=_headers(harness, AH_ROLL)
    ).json()["notifications"]
    decision_notice = next(
        notice for notice in requester_notifications
        if notice["event_type"] == "CROSS_VERTICAL_DECISION"
    )
    assert "FCO Coordinator" in decision_notice["body"]
    for target_roll in ("R-TARGET-HEAD", "R-TARGET-AH"):
        target_notifications = harness.call(
            "GET", "/notifications", headers=_headers(harness, target_roll)
        ).json()["notifications"]
        target_notice = next(
            notice for notice in target_notifications
            if notice["event_type"] == "CROSS_VERTICAL_DECISION"
        )
        assert "FCO Coordinator" in target_notice["body"]


@pytest.mark.parametrize("roll", ["R-FC", VOLUNTEER_ROLL])
def test_fc_and_volunteer_cannot_use_fco_approval_authority(
    tmp_path: Path, roll: str
) -> None:
    harness = _harness(tmp_path)
    _task_id, request_id = _pending_request(harness)
    headers = _headers(harness, roll)
    assert harness.call("GET", "/approvals", headers=headers).status == 403
    assert harness.call("GET", f"/approvals/{request_id}", headers=headers).status == 403
    denied = harness.call(
        "POST",
        f"/approvals/{request_id}/decision",
        headers=headers,
        json_body={"decision": "APPROVED"},
    )
    assert denied.status == 403
    assert count(harness.database, "approval_decision") == 0


def test_fco_cannot_overwrite_an_existing_target_ah_decision(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    _task_id, request_id = _pending_request(harness)
    first = harness.call(
        "POST",
        f"/approvals/{request_id}/decision",
        headers=_headers(harness, "R-TARGET-AH"),
        json_body={"decision": "DENIED"},
    )
    assert first.status == 200, first.body
    assert first.json()["changed"] is True

    late = harness.call(
        "POST",
        f"/approvals/{request_id}/decision",
        headers=_headers(harness, "R-FCO"),
        json_body={"decision": "APPROVED"},
    )
    assert late.status == 403, late.body

    stored = query(
        harness.database,
        "SELECT decided_by, decision FROM approval_decision WHERE request_id = ?",
        (request_id,),
    )
    assert len(stored) == 1
    assert (stored[0]["decided_by"], stored[0]["decision"]) == (9, "DENIED")
    assert harness.call(
        "GET", "/approvals", headers=_headers(harness, "R-FCO")
    ).json()["approvals"] == []
    read = harness.call("GET", f"/approvals/{request_id}", headers=_headers(harness, "R-FCO"))
    assert read.status == 200
    assert read.json()["approval"]["can_decide"] is False


def test_fco_pending_count_is_separate_from_head_and_ah_recipient_counts(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    _first_task, first_request = _pending_request(harness)
    second_task = make_task(
        harness.database,
        creator_id=3,
        source_vertical_id=2,
        responsible_vertical_id=1,
        approval_state="PENDING",
    )
    second_request = make_approval(
        harness.database, second_task, requested_by=3, recipients=(2,)
    )

    def listed(roll: str) -> list[int]:
        return [
            item["request_id"]
            for item in harness.call(
                "GET", "/approvals", headers=_headers(harness, roll)
            ).json()["approvals"]
        ]

    assert listed("R-FCO") == []
    _escalate(harness, first_request)
    assert listed("R-FCO") == [first_request]
    assert listed("R-TARGET-HEAD") == [first_request]
    assert listed("R-TARGET-AH") == [first_request]
    assert listed(HEAD_ROLL) == [second_request]
    assert listed(ADMIN_ROLL) == [first_request, second_request]


def test_fco_cannot_read_or_decide_same_vertical_approval_or_edit_tasks(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id, request_id = _pending_request(
        harness, source_vertical_id=1, target_vertical_id=1
    )
    headers = _headers(harness, "R-FCO")
    listed = harness.call("GET", "/approvals", headers=headers)
    assert listed.status == 200
    assert listed.json()["approvals"] == []
    assert harness.call("GET", f"/approvals/{request_id}", headers=headers).status == 403
    assert harness.call(
        "POST",
        f"/approvals/{request_id}/decision",
        headers=headers,
        json_body={"decision": "APPROVED"},
    ).status == 403
    assert harness.call(
        "PATCH",
        f"/tasks/{task_id}",
        headers=headers,
        json_body={"expected_version": 1, "description": "Changed"},
    ).status == 404
    assert count(harness.database, "approval_decision") == 0


def test_approval_payload_reports_elapsed_seconds_and_policy_stale_marker(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    harness.clock.value = "2026-11-01T09:58:00+00:00"
    _task_id, request_id = _pending_request(harness)
    headers = _headers(harness, "R-TARGET-AH")

    fresh = harness.call("GET", "/approvals", headers=headers)
    assert fresh.status == 200, fresh.body
    item = fresh.json()["approvals"][0]
    assert item["request_id"] == request_id
    assert item["elapsed_seconds"] == 0
    assert item["stale"] is False
    detail = harness.call("GET", f"/approvals/{request_id}", headers=headers)
    assert detail.status == 200, detail.body
    assert detail.json()["approval"]["elapsed_seconds"] == 0
    assert detail.json()["approval"]["stale"] is False

    # Exactly at the 12h default threshold is still pending, not stale.
    harness.clock.advance(12 * 60 * 60)
    at_threshold = harness.call("GET", "/approvals", headers=headers).json()
    assert at_threshold["approvals"][0]["elapsed_seconds"] == 12 * 60 * 60
    assert at_threshold["approvals"][0]["stale"] is False

    harness.clock.advance(1)
    over_threshold = harness.call("GET", "/approvals", headers=headers).json()
    assert over_threshold["approvals"][0]["elapsed_seconds"] == 12 * 60 * 60 + 1
    assert over_threshold["approvals"][0]["stale"] is True
    detail_stale = harness.call("GET", f"/approvals/{request_id}", headers=headers)
    assert detail_stale.json()["approval"]["stale"] is True

    # A decided request is never reported stale, however old it is.
    decided = harness.call(
        "POST",
        f"/approvals/{request_id}/decision",
        headers=headers,
        json_body={"decision": "APPROVED"},
    )
    assert decided.status == 200, decided.body
    harness.clock.advance(48 * 60 * 60)
    decided_read = harness.call(
        "GET", f"/approvals/{request_id}", headers=_headers(harness, "R-TARGET-AH")
    )
    assert decided_read.status == 200, decided_read.body
    assert decided_read.json()["approval"]["stale"] is False
    assert decided_read.json()["approval"]["elapsed_seconds"] > 12 * 60 * 60
