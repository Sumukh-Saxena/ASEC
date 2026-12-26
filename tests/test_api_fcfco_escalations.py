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
                " active, roll_number)"
                " VALUES (?, ?, ?, ?, ?, 1, ?)",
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
    title: str = "Need clarification on handoff",
    description: str | None = "Need clarification on handoff",
    headers: dict[str, str] | None = None,
):
    body: dict[str, object] = {
        "item_type": item_type,
        "item_id": item_id,
        "title": title,
    }
    if description is not None:
        body["description"] = description
    return harness.call(
        "POST", "/coordination/escalations",
        headers=headers or _headers(harness, roll),
        json_body=body,
    )


def _denied_request(
    harness: ApiHarness, *, headers: dict[str, str] | None = None
) -> tuple[int, int]:
    task_id, request_id = _pending_request(harness)
    response = harness.call(
        "POST",
        f"/approvals/{request_id}/decision",
        headers=headers or _headers(harness, TARGET_AH_ROLL),
        json_body={"decision": "DENIED", "message": "Not this week"},
    )
    assert response.status == 200, response.body
    return task_id, request_id


def test_task_and_approval_reads_expose_escalation_summary(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    target_head_headers = _headers(harness, TARGET_HEAD_ROLL)
    _, request_id = _pending_request(harness)
    before_request = harness.call(
        "GET", f"/approvals/{request_id}", headers=target_head_headers
    )
    assert before_request.status == 200, before_request.body
    assert before_request.json()["approval"]["escalation"] is None

    task_id = _live_task(harness)
    before_task = harness.call(
        "GET", f"/tasks/{task_id}", headers=target_head_headers
    )
    assert before_task.status == 200, before_task.body
    assert before_task.json()["task"]["escalation"] is None
    raised_task = _raise(
        harness, TARGET_HEAD_ROLL, item_type="TASK", item_id=task_id
    )
    assert raised_task.status == 201, raised_task.body
    task_summary = raised_task.json()["escalation"]
    after_task = harness.call(
        "GET", f"/tasks/{task_id}", headers=target_head_headers
    )
    assert after_task.status == 200, after_task.body
    task_escalation = after_task.json()["task"]["escalation"]
    assert task_escalation["id"] == task_summary["id"]
    assert task_escalation["status"] == "ESCALATED_TO_FCO"
    assert set(task_escalation) == {
        "id", "title", "description", "status", "raised_at", "updated_at",
    }

    raised = _raise(
        harness, TARGET_AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id
    )
    assert raised.status == 201, raised.body
    escalation_id = raised.json()["escalation"]["id"]

    after_request = harness.call(
        "GET", f"/approvals/{request_id}", headers=target_head_headers
    )
    assert after_request.status == 200, after_request.body
    summary = after_request.json()["approval"]["escalation"]
    assert summary["id"] == escalation_id
    assert summary["status"] == "ESCALATED_TO_FCO"
    assert set(summary) == {
        "id", "title", "description", "status", "raised_at", "updated_at",
    }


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
    assert escalation["title"] == "Need clarification on handoff"
    assert escalation["description"] == "Need clarification on handoff"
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


def test_an_uninvolved_raise_is_recorded(tmp_path: Path) -> None:
    """FR-AUT-06: the per-object involvement refusal is audited."""
    harness = _harness(tmp_path)
    _, request_id = _pending_request(harness)

    assert _raise(
        harness, OTHER_AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id
    ).status == 403

    rows = query(
        harness.database,
        "SELECT operation, subject_type, subject_id, reason"
        " FROM authorization_denial ORDER BY id",
    )
    assert [
        (row["operation"], row["subject_type"], row["subject_id"], row["reason"])
        for row in rows
    ] == [
        ("COORDINATION_ESCALATION_RAISE", "TASK_ESCALATION", request_id, "NOT_INVOLVED")
    ]


def test_a_direct_non_head_or_ah_raise_is_recorded(tmp_path: Path) -> None:
    """FR-AUT-06: a direct service call by an active FC is still audited."""
    from backend import festival_escalations

    harness = _harness(tmp_path)
    _, request_id = _pending_request(harness)
    connection = connect(harness.database)
    try:
        with pytest.raises(
            festival_escalations.FestivalEscalationAuthorizationError
        ) as excinfo:
            festival_escalations.raise_escalation(
                connection,
                actor_person_id=FC_ID,
                item_type="APPROVAL_REQUEST",
                item_id=request_id,
                title="FC cannot raise",
                description=None,
                now=NOW,
            )
    finally:
        connection.close()
    assert str(excinfo.value) == "NOT_HEAD_OR_AH"
    rows = query(
        harness.database,
        "SELECT operation, subject_type, subject_id, reason"
        " FROM authorization_denial ORDER BY id",
    )
    assert [
        (row["operation"], row["subject_type"], row["subject_id"], row["reason"])
        for row in rows
    ] == [
        (
            "COORDINATION_ESCALATION_RAISE",
            "TASK_ESCALATION",
            request_id,
            "NOT_HEAD_OR_AH",
        )
    ]


def test_direct_escalation_refusals_are_recorded_and_terminal_state_is_final(
    tmp_path: Path,
) -> None:
    """FR-AUT-06 and S3: service-boundary refusals are audited; terminal stays final."""
    from backend import festival_escalations

    harness = _harness(tmp_path)
    _, request_id = _pending_request(harness)
    raised = _raise(
        harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id
    )
    escalation_id = int(raised.json()["escalation"]["id"])
    connection = connect(harness.database)
    try:
        with pytest.raises(
            festival_escalations.FestivalEscalationAuthorizationError
        ):
            festival_escalations.advance_escalation(
                connection,
                escalation_id,
                actor_person_id=FC_ID,
                new_status="RECEIVED",
                now=NOW,
            )
        with pytest.raises(
            festival_escalations.FestivalEscalationAuthorizationError
        ):
            festival_escalations.advance_escalation(
                connection,
                escalation_id,
                actor_person_id=9999,
                new_status="RECEIVED",
                now=NOW,
            )
        for status in ("RECEIVED", "UNDER_REVIEW", "COORDINATION_IN_PROGRESS", "RESOLVED"):
            festival_escalations.advance_escalation(
                connection,
                escalation_id,
                actor_person_id=FCO_ID,
                new_status=status,
                now=NOW,
            )
        with pytest.raises(festival_escalations.FestivalEscalationIneligibleError):
            festival_escalations.advance_escalation(
                connection,
                escalation_id,
                actor_person_id=FCO_ID,
                new_status=None,  # type: ignore[arg-type]
                now=NOW,
            )
    finally:
        connection.close()
    rows = query(
        harness.database,
        "SELECT operation, subject_id, reason FROM authorization_denial"
        " WHERE subject_type = 'TASK_ESCALATION' ORDER BY id",
    )
    assert [
        (row["operation"], row["subject_id"], row["reason"]) for row in rows
    ] == [
        ("COORDINATION_ESCALATION_STATUS", escalation_id, "NOT_FCO"),
        ("COORDINATION_ESCALATION_STATUS", escalation_id, "INACTIVE"),
    ]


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
    assert detail["title"] == "Need clarification on handoff"
    assert detail["description"] == "Need clarification on handoff"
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
            " active, roll_number)"
            " VALUES (?, 'Second FCO', ?, ?, 'FCO', 1, ?)",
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
    second_fco_headers = _headers(harness, "R-FCO-2")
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


def test_denied_request_can_be_escalated_but_approved_cannot(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    target_ah_headers = _headers(harness, TARGET_AH_ROLL)
    task_id, request_id = _denied_request(harness, headers=target_ah_headers)
    raised = _raise(
        harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id
    )
    assert raised.status == 201, raised.body
    escalation = raised.json()["escalation"]
    assert escalation["task_id"] == task_id
    assert escalation["approval_request_id"] == request_id
    assert query(
        harness.database, "SELECT approval_state FROM task WHERE id = ?", (task_id,),
    )[0]["approval_state"] == "DENIED"

    _approved_task_id, approved_request_id = _pending_request(harness)
    approved = harness.call(
        "POST",
        f"/approvals/{approved_request_id}/decision",
        headers=target_ah_headers,
        json_body={"decision": "APPROVED"},
    )
    assert approved.status == 200, approved.body
    rejected = _raise(
        harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=approved_request_id
    )
    assert rejected.status == 409
    assert count(harness.database, "task_escalation") == 1


def test_denied_state_without_decision_cannot_be_escalated(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = make_task(
        harness.database, creator_id=3, source_vertical_id=1,
        responsible_vertical_id=2, approval_state="DENIED",
    )
    request_id = make_approval(
        harness.database, task_id, requested_by=3,
        recipients=(TARGET_HEAD_ID, TARGET_AH_ID),
    )
    response = _raise(
        harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id
    )
    assert response.status == 409
    assert count(harness.database, "task_escalation") == 0


def test_fco_override_reopens_denied_request_and_records_escalation_action(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    target_ah_headers = _headers(harness, TARGET_AH_ROLL)
    ah_headers = _headers(harness, AH_ROLL)
    fco_headers = _headers(harness, FCO_ROLL)
    task_id, request_id = _denied_request(harness, headers=target_ah_headers)
    raised = _raise(
        harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id,
        headers=ah_headers,
    )
    assert raised.status == 201, raised.body
    escalation_id = raised.json()["escalation"]["id"]
    version_before = query(
        harness.database, "SELECT version FROM task WHERE id = ?", (task_id,),
    )[0]["version"]

    override = harness.call(
        "POST", f"/approvals/{request_id}/override", headers=fco_headers,
        json_body={"message": "Approved after review"},
    )
    assert override.status == 200, override.body
    payload = override.json()
    assert payload["request_id"] == request_id
    assert payload["task_id"] == task_id
    assert payload["decision"] == "APPROVED"
    assert payload["message"] == "Approved after review"
    assert payload["decided_by"] == FCO_ID
    assert payload["changed"] is True
    assert payload["notified"] == 3

    stored = query(
        harness.database,
        "SELECT decided_by, decision, decision_message FROM approval_decision"
        " WHERE request_id = ?",
        (request_id,),
    )
    assert len(stored) == 1
    assert (
        stored[0]["decided_by"],
        stored[0]["decision"],
        stored[0]["decision_message"],
    ) == (FCO_ID, "APPROVED", "Approved after review")
    task = query(
        harness.database,
        "SELECT approval_state, version FROM task WHERE id = ?",
        (task_id,),
    )[0]
    assert task["approval_state"] == "APPROVED"
    assert task["version"] == version_before

    history = query(
        harness.database,
        "SELECT field_name, old_value, new_value, actor_person_id, actor_role,"
        " actor_vertical_id, reason FROM task_history WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    assert len(history) == 2
    assert (
        history[1]["field_name"],
        history[1]["old_value"],
        history[1]["new_value"],
        history[1]["actor_person_id"],
        history[1]["actor_role"],
        history[1]["actor_vertical_id"],
        history[1]["reason"],
    ) == (
        "approval_state", "DENIED", "APPROVED", FCO_ID, "FCO", None,
        "Approved after review",
    )

    decision_notices = query(
        harness.database,
        "SELECT recipient_person_id, dedupe_key FROM notification"
        " WHERE event_type = 'CROSS_VERTICAL_DECISION'"
        " AND approval_request_id = ? ORDER BY id",
        (request_id,),
    )
    assert len(decision_notices) == 4
    assert decision_notices[0]["dedupe_key"] == (
        f"CROSS_VERTICAL_DECISION:{request_id}:3"
    )
    override_notices = decision_notices[1:]
    assert {row["recipient_person_id"] for row in override_notices} == {3, 8, 9}
    assert {row["dedupe_key"] for row in override_notices} == {
        f"CROSS_VERTICAL_DECISION:override:{request_id}:3",
        f"CROSS_VERTICAL_DECISION:override:{request_id}:8",
        f"CROSS_VERTICAL_DECISION:override:{request_id}:9",
    }
    feed = harness.call("GET", "/notifications", headers=ah_headers)
    assert feed.status == 200, feed.body
    notices = [
        item for item in feed.json()["notifications"]
        if item["event_type"] == "CROSS_VERTICAL_DECISION"
    ]
    assert len(notices) == 2
    assert "approved by FCO Festival Coordinator" in notices[-1]["body"]
    assert "Approved after review" in notices[-1]["body"]
    assert notices[-1]["deep_link"] == f"/tasks/{task_id}"

    detail = harness.call(
        "GET", f"/coordination/escalations/{escalation_id}", headers=fco_headers
    )
    assert detail.status == 200, detail.body
    escalation = detail.json()["escalation"]
    assert escalation["status"] == "ESCALATED_TO_FCO"
    assert [item["action_type"] for item in escalation["history"]] == [
        "RAISED", "APPROVAL_DECISION",
    ]
    action = escalation["history"][1]
    assert action["details"] == "Approved after review"
    assert action["old_status"] == action["new_status"] == "ESCALATED_TO_FCO"
    assert (
        action["actor_person_id"], action["actor_role"], action["actor_name"],
    ) == (FCO_ID, "FCO", "Festival Coordinator")
    assert any(
        item["field_name"] == "approval_state"
        and item["old_value"] == "DENIED"
        and item["new_value"] == "APPROVED"
        and item["actor_role"] == "FCO"
        for item in escalation["task_history"]
    )

    second = harness.call(
        "POST", f"/approvals/{request_id}/override", headers=fco_headers,
        json_body={"message": "Again"},
    )
    assert second.status == 409
    assert second.json()["error"]["code"] == "CONFLICT"


@pytest.mark.parametrize(
    "roll",
    [
        ADMIN_ROLL, HEAD_ROLL, AH_ROLL, TARGET_HEAD_ROLL, TARGET_AH_ROLL,
        VOLUNTEER_ROLL, OTHER_AH_ROLL, FC_ROLL,
    ],
)
def test_non_fco_cannot_override_denied_request(tmp_path: Path, roll: str) -> None:
    harness = _harness(tmp_path)
    if roll == TARGET_AH_ROLL:
        headers = _headers(harness, roll)
        task_id, request_id = _denied_request(harness, headers=headers)
    else:
        task_id, request_id = _denied_request(harness)
        headers = _headers(harness, roll)

    response = harness.call(
        "POST", f"/approvals/{request_id}/override", headers=headers,
        json_body={"message": "Let me in"},
    )
    assert response.status == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    denials = query(
        harness.database,
        "SELECT operation, subject_type, subject_id, reason FROM"
        " authorization_denial WHERE operation = 'APPROVAL_OVERRIDE'",
    )
    assert len(denials) == 1
    assert (
        denials[0]["subject_type"],
        denials[0]["subject_id"],
        denials[0]["reason"],
    ) == ("APPROVAL_REQUEST", request_id, "NOT_ROLE")
    stored = query(
        harness.database,
        "SELECT decided_by, decision FROM approval_decision WHERE request_id = ?",
        (request_id,),
    )
    assert len(stored) == 1
    assert (stored[0]["decided_by"], stored[0]["decision"]) == (
        TARGET_AH_ID, "DENIED",
    )
    assert query(
        harness.database, "SELECT approval_state FROM task WHERE id = ?", (task_id,),
    )[0]["approval_state"] == "DENIED"
    assert query(
        harness.database,
        "SELECT COUNT(*) AS n FROM task_history WHERE task_id = ?"
        " AND old_value = 'DENIED'",
        (task_id,),
    )[0]["n"] == 0


def test_override_rejects_non_denied_states_invalid_input_and_missing_request(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    fco_headers = _headers(harness, FCO_ROLL)
    target_ah_headers = _headers(harness, TARGET_AH_ROLL)

    _pending_task_id, pending_request_id = _pending_request(harness)
    pending = harness.call(
        "POST", f"/approvals/{pending_request_id}/override",
        headers=fco_headers, json_body={},
    )
    assert pending.status == 409
    assert pending.json()["error"]["code"] == "CONFLICT"
    missing = harness.call(
        "POST", "/approvals/9999/override", headers=fco_headers, json_body={},
    )
    assert missing.status == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"

    approved = harness.call(
        "POST", f"/approvals/{pending_request_id}/decision",
        headers=target_ah_headers, json_body={"decision": "APPROVED"},
    )
    assert approved.status == 200, approved.body
    after_approval = harness.call(
        "POST", f"/approvals/{pending_request_id}/override",
        headers=fco_headers, json_body={},
    )
    assert after_approval.status == 409

    task_id, request_id = _pending_request(harness)
    denied = harness.call(
        "POST", f"/approvals/{request_id}/decision",
        headers=target_ah_headers,
        json_body={"decision": "DENIED", "message": "No"},
    )
    assert denied.status == 200, denied.body
    for body in (
        {"decision": "DENIED"},
        {"message": "   "},
        {"role": "Admin"},
    ):
        response = harness.call(
            "POST", f"/approvals/{request_id}/override",
            headers=fco_headers, json_body=body,
        )
        assert response.status == 422, body
        assert response.json()["error"]["code"] == "INVALID_REQUEST"
    stored = query(
        harness.database,
        "SELECT decided_by, decision FROM approval_decision WHERE request_id = ?",
        (request_id,),
    )
    assert (stored[0]["decided_by"], stored[0]["decision"]) == (
        TARGET_AH_ID, "DENIED",
    )

    refused = harness.call(
        "POST", f"/approvals/{request_id}/override", headers=fco_headers,
        json_body={"message": "Reviewed"},
    )
    assert refused.status == 409
    raised = harness.call(
        "POST", "/coordination/escalations", headers=target_ah_headers,
        json_body={"item_type": "APPROVAL_REQUEST", "item_id": request_id,
                   "title": "Request for exceptional review"},
    )
    assert raised.status == 201, raised.body
    missing_reason = harness.call(
        "POST", f"/approvals/{request_id}/override", headers=fco_headers, json_body={},
    )
    assert missing_reason.status == 422
    accepted = harness.call(
        "POST", f"/approvals/{request_id}/override", headers=fco_headers,
        json_body={"message": "Reviewed"},
    )
    assert accepted.status == 200, accepted.body
    payload = accepted.json()
    assert payload["decision"] == "APPROVED"
    assert payload["message"] == "Reviewed"
    assert payload["changed"] is True
    assert payload["decided_by"] == FCO_ID
    assert payload["notified"] == 3
    history = query(
        harness.database,
        "SELECT old_value, new_value, actor_role, reason FROM task_history"
        " WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    assert len(history) == 2
    assert (
        history[1]["old_value"],
        history[1]["new_value"],
        history[1]["actor_role"],
        history[1]["reason"],
    ) == ("DENIED", "APPROVED", "FCO", "Reviewed")
    assert count(harness.database, "task_escalation_action") == 2

    again = harness.call(
        "POST", f"/approvals/{request_id}/override", headers=fco_headers,
        json_body={},
    )
    assert again.status == 409


def test_fco_override_is_idempotent_for_a_replayed_key(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    fco_headers = _headers(harness, FCO_ROLL)
    ah_headers = _headers(harness, AH_ROLL)
    target_ah_headers = _headers(harness, TARGET_AH_ROLL)
    task_id, request_id = _denied_request(harness, headers=target_ah_headers)
    raised = _raise(
        harness, AH_ROLL, item_type="APPROVAL_REQUEST", item_id=request_id,
        headers=ah_headers,
    )
    assert raised.status == 201, raised.body
    key_headers = {**fco_headers, "idempotency-key": "override-key-0123456789"}

    first = harness.call(
        "POST", f"/approvals/{request_id}/override", headers=key_headers,
        json_body={"message": "Reopened"},
    )
    second = harness.call(
        "POST", f"/approvals/{request_id}/override", headers=key_headers,
        json_body={"message": "Reopened"},
    )
    assert first.status == 200, first.body
    assert second.status == 200, second.body
    assert second.body == first.body
    assert count(harness.database, "approval_decision") == 1
    assert count(harness.database, "task_history") == 2
    assert query(
        harness.database,
        "SELECT COUNT(*) AS n FROM task_escalation_action"
        " WHERE action_type = 'APPROVAL_DECISION' AND escalation_id = ?",
        (raised.json()["escalation"]["id"],),
    )[0]["n"] == 1
    assert count(harness.database, "idempotency_key") == 1
    notices = query(
        harness.database,
        "SELECT dedupe_key FROM notification"
        " WHERE event_type = 'CROSS_VERTICAL_DECISION'"
        " AND approval_request_id = ?",
        (request_id,),
    )
    assert len(notices) == 4
    assert query(
        harness.database, "SELECT approval_state FROM task WHERE id = ?", (task_id,),
    )[0]["approval_state"] == "APPROVED"
