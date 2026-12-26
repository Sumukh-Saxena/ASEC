"""Batch 4 backend tests: FCO cross-vertical task detail, resolve with note, role negatives."""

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
    assign,
    build_harness,
    count,
    make_approval,
    make_task,
    seed_world,
)

FC_ID = 20
FCO_ID = 21
TARGET_HEAD_ID = 8
TARGET_AH_ID = 9
FC_ROLL = "R-FC"
FCO_ROLL = "R-FCO"
TARGET_HEAD_ROLL = "R-TARGET-HEAD"
TARGET_AH_ROLL = "R-TARGET-AH"


def _harness(tmp_path: Path) -> ApiHarness:
    harness = build_harness(tmp_path)
    seed_world(harness.database)
    connection = connect(harness.database)
    try:
        for person_id, name, role, roll in (
            (FC_ID, "Festival Chief", "FC", FC_ROLL),
            (FCO_ID, "Festival Coordinator", "FCO", FCO_ROLL),
        ):
            connection.execute(
                "INSERT INTO person (id, name, discord_user_id, phone, role,"
                " active, roll_number)"
                " VALUES (?, ?, ?, ?, ?, 1, ?)",
                (
                    person_id,
                    name,
                    f"user-{person_id}",
                    f"synthetic-phone-{person_id}",
                    role,
                    roll,
                ),
            )
        connection.commit()
    finally:
        connection.close()
    add_person(
        harness.database,
        person_id=TARGET_HEAD_ID,
        name="Target Head",
        role="Head",
        roll_number=TARGET_HEAD_ROLL,
        discord_id="200000000000000008",
        vertical_id=2,
    )
    add_person(
        harness.database,
        person_id=TARGET_AH_ID,
        name="Target AH",
        role="AH",
        roll_number=TARGET_AH_ROLL,
        discord_id="200000000000000009",
        vertical_id=2,
    )
    return harness


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def test_fco_reads_cross_vertical_task_detail_without_volunteer_data(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id = make_task(
        harness.database,
        description="Coordinate stage lighting handover",
        source_vertical_id=1,
        responsible_vertical_id=2,
        approval_state="APPROVED",
        creator_id=2,
    )
    request_id = make_approval(
        harness.database,
        task_id=task_id,
        requested_by=3,
        recipients=(TARGET_HEAD_ID,),
        message="Need stage crew at 18:00",
    )
    assign(harness.database, task_id=task_id, person_id=5, agreement="ACCEPTED")
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO approval_decision"
            " (request_id, decided_by, decision, decision_message, decided_at)"
            " VALUES (?, ?, 'APPROVED', 'Approved by Target Head', '2026-11-13T09:10:00+00:00')",
            (request_id, TARGET_HEAD_ID),
        )
        connection.execute(
            "UPDATE task_assignee SET work_status = 'IN_PROGRESS'"
            " WHERE task_id = ? AND person_id = 5",
            (task_id,),
        )
        connection.commit()
    finally:
        connection.close()

    fco_headers = _headers(harness, FCO_ROLL)
    response = harness.call(
        "GET", f"/coordination/tasks/{task_id}", headers=fco_headers
    )
    assert response.status == 200
    body = response.json()["task"]
    assert body["task_id"] == task_id
    assert body["description"] == "Coordinate stage lighting handover"
    assert body["source_vertical_name"] == "Logistics"
    assert body["responsible_vertical_name"] == "Decor"
    assert body["creator"] == {"person_id": 2, "name": "Head One", "role": "Head"}
    assert body["approval_state"] == "APPROVED"
    assert body["approval_request"]["decision"] == "APPROVED"
    assert body["work_status_counts"] == {
        "accepted": 1,
        "not_started": 0,
        "in_progress": 1,
        "completed": 0,
    }
    assert isinstance(body["state_history"], list)
    assert body["escalation"] is None
    # No volunteer names or contacts leak in the FCO task detail payload.
    serialized = str(body)
    assert "Volunteer" not in serialized
    assert "synthetic-phone" not in serialized

    # visible_tasks is NOT widened for FCO.
    visible = harness.call("GET", "/tasks", headers=fco_headers)
    assert visible.status == 200
    assert visible.json()["tasks"] == []


def test_fco_task_detail_rejects_non_fco_and_vertical_tasks(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    xv_task_id = make_task(
        harness.database,
        description="Cross-vertical catering",
        source_vertical_id=1,
        responsible_vertical_id=2,
        approval_state="NOT_REQUIRED",
        creator_id=2,
    )
    local_task_id = make_task(
        harness.database,
        description="Internal ops check",
        source_vertical_id=1,
        responsible_vertical_id=1,
        approval_state="NOT_REQUIRED",
        creator_id=2,
    )

    for roll in (FC_ROLL, HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL, ADMIN_ROLL):
        before = count(harness.database, "authorization_denial")
        res = harness.call(
            "GET",
            f"/coordination/tasks/{xv_task_id}",
            headers=_headers(harness, roll),
        )
        assert res.status == 403
        assert count(harness.database, "authorization_denial") == before + 1

    fco_headers = _headers(harness, FCO_ROLL)
    assert (
        harness.call(
            "GET", f"/coordination/tasks/{local_task_id}", headers=fco_headers
        ).status
        == 409
    )
    assert (
        harness.call(
            "GET", "/coordination/tasks/999999", headers=fco_headers
        ).status
        == 404
    )


def test_resolve_escalation_with_note_is_atomic(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = make_task(
        harness.database,
        description="Cross-vertical sound setup",
        source_vertical_id=1,
        responsible_vertical_id=2,
        approval_state="NOT_REQUIRED",
        creator_id=2,
    )
    head_headers = _headers(harness, HEAD_ROLL)
    fco_headers = _headers(harness, FCO_ROLL)

    raised = harness.call(
        "POST",
        "/coordination/escalations",
        headers=head_headers,
        json_body={
            "item_type": "TASK",
            "item_id": task_id,
            "title": "Need sound check alignment",
        },
    )
    assert raised.status == 201
    esc_id = raised.json()["escalation"]["id"]

    for next_status in ("RECEIVED", "UNDER_REVIEW", "COORDINATION_IN_PROGRESS"):
        step = harness.call(
            "POST",
            f"/coordination/escalations/{esc_id}/status",
            headers=fco_headers,
            json_body={"status": next_status},
        )
        assert step.status == 200

    # Blank note is rejected before changing state.
    bad = harness.call(
        "POST",
        f"/coordination/escalations/{esc_id}/status",
        headers=fco_headers,
        json_body={"status": "RESOLVED", "note": "   "},
    )
    assert bad.status in (400, 422)

    resolved = harness.call(
        "POST",
        f"/coordination/escalations/{esc_id}/status",
        headers=fco_headers,
        json_body={"status": "RESOLVED", "note": "Both Heads aligned on 17:00 slot"},
    )
    assert resolved.status == 200
    esc = resolved.json()["escalation"]
    assert esc["status"] == "RESOLVED"
    notes = [
        item
        for item in esc["history"]
        if item["action_type"] == "COORDINATION_NOTE"
    ]
    assert len(notes) == 1
    assert notes[0]["details"] == "Both Heads aligned on 17:00 slot"


def test_fco_and_fc_negative_boundaries(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = make_task(
        harness.database,
        description="Vertical ops task",
        source_vertical_id=1,
        responsible_vertical_id=1,
        approval_state="NOT_REQUIRED",
        creator_id=2,
    )
    xv_task_id = make_task(
        harness.database,
        description="Pending XV task",
        source_vertical_id=1,
        responsible_vertical_id=2,
        approval_state="PENDING",
        creator_id=3,
    )
    req_id = make_approval(
        harness.database,
        task_id=xv_task_id,
        requested_by=3,
        recipients=(TARGET_HEAD_ID,),
    )

    fco_headers = _headers(harness, FCO_ROLL)
    fc_headers = _headers(harness, FC_ROLL)

    # FCO cannot assign festival tasks to Heads or anyone.
    assert (
        harness.call(
            "POST",
            "/festival-tasks",
            headers=fco_headers,
            json_body={"assignee_person_id": 2, "description": "Nope"},
        ).status
        == 403
    )
    assert (
        harness.call(
            "GET", "/festival-tasks/assignees", headers=fco_headers
        ).status
        == 403
    )

    # FCO cannot edit, reassign, or cancel vertical tasks.
    assert (
        harness.call(
            "PATCH",
            f"/tasks/{task_id}",
            headers=fco_headers,
            json_body={"description": "Edited", "expected_version": 1},
        ).status
        == 403
    )
    assert (
        harness.call(
            "POST",
            f"/tasks/{task_id}/reassign",
            headers=fco_headers,
            json_body={"add": [5], "remove": [], "expected_version": 1},
        ).status
        == 403
    )
    assert (
        harness.call(
            "POST",
            f"/tasks/{task_id}/cancel",
            headers=fco_headers,
            json_body={"reason": "Not needed"},
        ).status
        == 403
    )

    # Directory traversal is role-scoped and uses reporting relationships.
    team = harness.call("GET", "/team", headers=fco_headers)
    assert team.status == 200
    assert all(person["role"] == "Head" for person in team.json()["members"])
    assert (
        harness.call("GET", "/team/3/members", headers=fco_headers).status
        == 200
    )

    # FC cannot decide or override approvals.
    assert (
        harness.call(
            "POST",
            f"/approvals/{req_id}/decision",
            headers=fc_headers,
            json_body={"decision": "APPROVED"},
        ).status
        == 403
    )
    assert (
        harness.call(
            "POST",
            f"/approvals/{req_id}/override",
            headers=fc_headers,
            json_body={"decision": "APPROVED"},
        ).status
        == 403
    )
