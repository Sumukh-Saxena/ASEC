"""S4a escalation eligibility, FCO reads and raiser status visibility."""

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

FC_ID = 20
FCO_ID = 21
AH_ID = 3
TARGET_HEAD_ID = 8
TARGET_AH_ID = 9
OTHER_AH_ID = 10
FC_ROLL = "R-FC"
FCO_ROLL = "R-FCO"
TARGET_HEAD_ROLL = "R-TARGET-HEAD"
TARGET_AH_ROLL = "R-TARGET-AH"
OTHER_AH_ROLL = "R-OTHER-AH"
NOW = "2026-11-13T09:00:00+00:00"


def _harness(tmp_path: Path) -> ApiHarness:
    harness = build_harness(tmp_path)
    seed_world(harness.database)
    connection = connect(harness.database)
    try:
        for person_id, name, role, roll_number in (
            (FC_ID, "Festival Chief", "FC", FC_ROLL),
            (FCO_ID, "Festival Coordinator", "FCO", FCO_ROLL),
        ):
            connection.execute(
                "INSERT INTO person (id, name, discord_user_id, phone, role,"
                " reports_to, active, roll_number)"
                " VALUES (?, ?, ?, ?, ?, NULL, 1, ?)",
                (
                    person_id, name, f"user-{person_id}",
                    f"synthetic-phone-{person_id}", role, roll_number,
                ),
            )
        connection.commit()
    finally:
        connection.close()
    add_person(
        harness.database, person_id=TARGET_HEAD_ID, name="Target Head", role="Head",
        roll_number=TARGET_HEAD_ROLL, discord_id="200000000000000008", vertical_id=2,
    )
    add_person(
        harness.database, person_id=TARGET_AH_ID, name="Target AH", role="AH",
        roll_number=TARGET_AH_ROLL, discord_id="200000000000000009", vertical_id=2,
    )
    add_person(
        harness.database, person_id=OTHER_AH_ID, name="Unrelated AH", role="AH",
        roll_number=OTHER_AH_ROLL, discord_id="200000000000000010", vertical_id=1,
    )
    return harness


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _pending_request(harness: ApiHarness) -> tuple[int, int]:
    task_id = make_task(
        harness.database, creator_id=3, source_vertical_id=1,
        responsible_vertical_id=2, approval_state="PENDING",
    )
    request_id = make_approval(
        harness.database, task_id, requested_by=3,
        recipients=(TARGET_HEAD_ID, TARGET_AH_ID),
    )
    return task_id, request_id


def _live_task(harness: ApiHarness, **overrides: object) -> int:
    values: dict[str, object] = {
        "creator_id": 2,
        "source_vertical_id": 1,
        "responsible_vertical_id": 2,
    }
    values.update(overrides)
    return make_task(harness.database, **values)  # type: ignore[arg-type]


def _raise(
    harness: ApiHarness, roll: str, *, item_type: str, item_id: int,
    reason: str | None = "Need clarification on handoff",
):
    return harness.call(
        "POST", "/coordination/escalations", headers=_headers(harness, roll),
        json_body={"item_type": item_type, "item_id": item_id, "reason": reason},
    )


def test_involved_people_can_escalate_pending_request_without_mutating_it(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id, request_id = _pending_request(harness)
    response = _raise(
        harness, TARGET_AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id
    )
    assert response.status == 201, response.body
    escalation = response.json()["escalation"]
    assert escalation["task_id"] == task_id
    assert escalation["approval_request_id"] == request_id
    assert escalation["status"] == "ESCALATED_TO_FCO"
    assert escalation["reason"] == "Need clarification on handoff"
    assert count(harness.database, "task_escalation_action") == 1
    assert query(
        harness.database,
        "SELECT approval_state FROM task WHERE id = ?", (task_id,),
    )[0]["approval_state"] == "PENDING"
    assert count(harness.database, "approval_decision") == 0
    notifications = query(
        harness.database,
        "SELECT recipient_person_id, task_id FROM notification"
        " WHERE event_type = 'FCO_ESCALATION_RECEIVED'",
    )
    assert [(row["recipient_person_id"], row["task_id"]) for row in notifications] == [
        (FCO_ID, task_id)
    ]
    inbox_notifications = harness.call(
        "GET", "/notifications", headers=_headers(harness, FCO_ROLL)
    )
    assert inbox_notifications.status == 200
    assert "Need clarification on handoff" in inbox_notifications.body.decode("utf-8")


@pytest.mark.parametrize(
    ("roll", "item_type", "item_builder"),
    [
        (HEAD_ROLL, "APPROVAL_REQUEST", "source_head"),
        (TARGET_HEAD_ROLL, "APPROVAL_REQUEST", "target_head"),
        (AH_ROLL, "APPROVAL_REQUEST", "requester"),
        (TARGET_AH_ROLL, "APPROVAL_REQUEST", "target_ah"),
    ],
)
def test_requester_target_recipients_and_vertical_heads_are_involved(
    tmp_path: Path, roll: str, item_type: str, item_builder: str
) -> None:
    harness = _harness(tmp_path)
    _, request_id = _pending_request(harness)
    response = _raise(harness, roll, item_type=item_type, item_id=request_id)
    assert response.status == 201, (item_builder, response.body)


@pytest.mark.parametrize("roll", [ADMIN_ROLL, FC_ROLL, FCO_ROLL, VOLUNTEER_ROLL, OTHER_AH_ROLL])
def test_uninvolved_or_disallowed_people_cannot_raise(
    tmp_path: Path, roll: str
) -> None:
    harness = _harness(tmp_path)
    _, request_id = _pending_request(harness)
    assert _raise(
        harness, roll, item_type="APPROVAL_REQUEST", item_id=request_id
    ).status == 403
    assert count(harness.database, "task_escalation") == 0


def test_head_of_responsible_vertical_can_escalate_live_task(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = _live_task(harness)
    response = _raise(harness, TARGET_HEAD_ROLL, item_type="TASK", item_id=task_id)
    assert response.status == 201, response.body
    assert response.json()["escalation"]["approval_request_id"] is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"responsible_vertical_id": 1},
        {"cancellation": "CANCELLED"},
        {"approval_state": "PENDING"},
        {"approval_state": "DENIED"},
    ],
)
def test_non_cross_vertical_or_non_live_tasks_cannot_be_escalated(
    tmp_path: Path, overrides: dict[str, object]
) -> None:
    harness = _harness(tmp_path)
    task_id = _live_task(harness, **overrides)
    response = _raise(harness, HEAD_ROLL, item_type="TASK", item_id=task_id)
    assert response.status == 409
    assert count(harness.database, "task_escalation") == 0


def test_fco_reads_task_and_history_raiser_reads_status_only(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id, request_id = _pending_request(harness)
    raised = _raise(harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id)
    assert raised.status == 201, raised.body
    escalation_id = raised.json()["escalation"]["id"]

    inbox = harness.call(
        "GET", "/coordination/escalations", headers=_headers(harness, FCO_ROLL)
    )
    assert inbox.status == 200, inbox.body
    detail = inbox.json()["escalations"][0]
    assert detail["task"]["id"] == task_id
    assert detail["reason"] == "Need clarification on handoff"
    assert detail["history"][0]["action_type"] == "RAISED"
    assert "phone" not in inbox.body.decode("utf-8").lower()
    assert b"synthetic-phone" not in inbox.body

    status = harness.call(
        "GET", f"/coordination/escalations/{escalation_id}",
        headers=_headers(harness, AH_ROLL),
    )
    assert status.status == 200, status.body
    assert status.json()["escalation"]["status"] == "ESCALATED_TO_FCO"
    assert "task" not in status.json()["escalation"]

    denied = harness.call(
        "GET", f"/coordination/escalations/{escalation_id}",
        headers=_headers(harness, OTHER_AH_ROLL),
    )
    assert denied.status == 403


def test_completed_task_cannot_be_escalated(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = _live_task(harness)
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO task_assignee"
            " (task_id, person_id, agreement, agreed_at, work_status, cancelled, added_at)"
            " VALUES (?, ?, 'ACCEPTED', ?, 'COMPLETED', 0, ?)",
            (task_id, TARGET_AH_ID, NOW, NOW),
        )
        connection.commit()
    finally:
        connection.close()
    response = _raise(harness, TARGET_HEAD_ROLL, item_type="TASK", item_id=task_id)
    assert response.status == 409


def test_any_fco_can_advance_and_record_actions_without_handler_lockout(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    _, request_id = _pending_request(harness)
    raised = _raise(harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id)
    assert raised.status == 201, raised.body
    escalation_id = raised.json()["escalation"]["id"]
    second_fco_id = 22
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " reports_to, active, roll_number)"
            " VALUES (?, 'Second FCO', ?, ?, 'FCO', NULL, 1, ?)",
            (second_fco_id, "user-22", "synthetic-phone-22", "R-FCO-2"),
        )
        connection.commit()
    finally:
        connection.close()

    received = harness.call(
        "POST", f"/coordination/escalations/{escalation_id}/status",
        headers=_headers(harness, FCO_ROLL), json_body={"status": "RECEIVED"},
    )
    assert received.status == 200, received.body
    otp = harness.request_code("R-FCO-2")
    assert otp.status == 202, otp.body
    verified = harness.verify(harness.last_code(), "R-FCO-2")
    assert verified.status == 200, verified.body
    second_fco_headers = {"authorization": f"Bearer {verified.json()['token']}"}
    under_review = harness.call(
        "POST", f"/coordination/escalations/{escalation_id}/status",
        headers=second_fco_headers, json_body={"status": "UNDER_REVIEW"},
    )
    assert under_review.status == 200, under_review.body
    in_progress = harness.call(
        "POST", f"/coordination/escalations/{escalation_id}/status",
        headers=_headers(harness, FCO_ROLL),
        json_body={"status": "COORDINATION_IN_PROGRESS"},
    )
    assert in_progress.status == 200, in_progress.body
    resolved = harness.call(
        "POST", f"/coordination/escalations/{escalation_id}/status",
        headers=second_fco_headers, json_body={"status": "RESOLVED"},
    )
    assert resolved.status == 200, resolved.body
    noted = harness.call(
        "POST", f"/coordination/escalations/{escalation_id}/actions",
        headers=second_fco_headers,
        json_body={"details": "Coordinating target vertical coverage"},
    )
    assert noted.status == 201, noted.body
    denied_note = harness.call(
        "POST", f"/coordination/escalations/{escalation_id}/actions",
        headers=_headers(harness, FC_ROLL), json_body={"details": "Unauthorized"},
    )
    assert denied_note.status == 403

    detail = harness.call(
        "GET", f"/coordination/escalations/{escalation_id}",
        headers=second_fco_headers,
    ).json()["escalation"]
    assert detail["status"] == "RESOLVED"
    assert detail["handler_person_id"] == FCO_ID
    assert [action["actor_person_id"] for action in detail["history"]] == [
        AH_ID, FCO_ID, second_fco_id, FCO_ID, second_fco_id, second_fco_id,
    ]
    assert detail["history"][-1]["details"] == "Coordinating target vertical coverage"
    assert "synthetic-private-number" not in str(detail)

    recipients = query(
        harness.database,
        "SELECT DISTINCT recipient_person_id FROM notification"
        " WHERE event_type = 'FCO_ESCALATION_STATUS_CHANGED'",
    )
    assert {int(row["recipient_person_id"]) for row in recipients} >= {
        AH_ID, TARGET_HEAD_ID, TARGET_AH_ID,
    }
    assert len(recipients) == 4
    status_notices = query(
        harness.database,
        "SELECT dedupe_key FROM notification"
        " WHERE event_type = 'FCO_ESCALATION_STATUS_CHANGED'",
    )
    assert len(status_notices) == 16
    assert len({row["dedupe_key"] for row in status_notices}) == 16
    raiser_feed = harness.call(
        "GET", "/notifications", headers=_headers(harness, AH_ROLL)
    )
    assert raiser_feed.status == 200, raiser_feed.body
    notices = raiser_feed.json()["notifications"]
    status_notices = [
        notice for notice in notices
        if notice["event_type"] == "FCO_ESCALATION_STATUS_CHANGED"
    ]
    assert len(status_notices) == 4
    status_notice = status_notices[-1]
    assert "Second FCO" in status_notice["body"]
    assert "RESOLVED" in status_notice["body"]
    assert b"synthetic-phone" not in raiser_feed.body
    assert b"ph-3" not in raiser_feed.body


def test_escalation_lifecycle_rejects_non_fco_and_non_forward_statuses(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    _, request_id = _pending_request(harness)
    raised = _raise(harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id)
    escalation_id = raised.json()["escalation"]["id"]
    endpoint = f"/coordination/escalations/{escalation_id}/status"
    assert harness.call(
        "POST", endpoint, headers=_headers(harness, FC_ROLL),
        json_body={"status": "RECEIVED"},
    ).status == 403
    assert harness.call(
        "POST", endpoint, headers=_headers(harness, HEAD_ROLL),
        json_body={"status": "RECEIVED"},
    ).status == 403
    assert harness.call(
        "POST", endpoint, headers=_headers(harness, FCO_ROLL),
        json_body={"status": "UNDER_REVIEW"},
    ).status == 409
    assert query(
        harness.database,
        "SELECT status FROM task_escalation WHERE id = ?", (escalation_id,),
    )[0]["status"] == "ESCALATED_TO_FCO"


def test_fco_decides_escalated_request_through_existing_approval_service(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id, request_id = _pending_request(harness)
    raised = _raise(harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id)
    assert raised.status == 201
    decision = harness.call(
        "POST", f"/approvals/{request_id}/decision",
        headers=_headers(harness, FCO_ROLL),
        json_body={"decision": "APPROVED", "message": "Approved after coordination"},
    )
    assert decision.status == 200, decision.body
    decision_row = query(
        harness.database,
        "SELECT decided_by, decision FROM approval_decision WHERE request_id = ?",
        (request_id,),
    )[0]
    assert (decision_row["decided_by"], decision_row["decision"]) == (
        FCO_ID, "APPROVED",
    )
    assert query(
        harness.database, "SELECT approval_state FROM task WHERE id = ?", (task_id,),
    )[0]["approval_state"] == "APPROVED"
