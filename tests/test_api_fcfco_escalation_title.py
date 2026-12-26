"""Batch 2: escalation title (required) and optional description."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.db.connection import connect  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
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
FC_ROLL = "R-FC"
FCO_ROLL = "R-FCO"
TARGET_HEAD_ROLL = "R-TARGET-HEAD"
TARGET_AH_ROLL = "R-TARGET-AH"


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


def test_raise_rejects_blank_and_too_long_title_and_bad_description(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    headers = _headers(harness, TARGET_AH_ROLL)
    _, request_id = _pending_request(harness)

    for body in (
        {"item_type": "APPROVAL_REQUEST", "item_id": request_id},
        {"item_type": "APPROVAL_REQUEST", "item_id": request_id, "title": ""},
        {
            "item_type": "APPROVAL_REQUEST", "item_id": request_id,
            "title": "   ",
        },
        {
            "item_type": "APPROVAL_REQUEST", "item_id": request_id,
            "title": "x" * 121,
        },
        {
            "item_type": "APPROVAL_REQUEST", "item_id": request_id,
            "title": "Valid title", "description": "y" * 1001,
        },
        {
            "item_type": "APPROVAL_REQUEST", "item_id": request_id,
            "title": "Valid title", "description": "   ",
        },
        {
            "item_type": "APPROVAL_REQUEST", "item_id": request_id,
            "title": "Valid title", "reason": "old field",
        },
    ):
        response = harness.call(
            "POST", "/coordination/escalations", headers=headers, json_body=body
        )
        assert response.status == 422, (body, response.body)
        assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert count(harness.database, "task_escalation") == 0


def test_title_and_description_round_trip_through_read_models_and_notifications(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    target_head_headers = _headers(harness, TARGET_HEAD_ROLL)
    fco_headers = _headers(harness, FCO_ROLL)
    task_id, request_id = _pending_request(harness)
    raised = harness.call(
        "POST",
        "/coordination/escalations",
        headers=target_head_headers,
        json_body={
            "item_type": "APPROVAL_REQUEST",
            "item_id": request_id,
            "title": "  Stage access blocked  ",
            "description": "  Decor cannot reach the hall  ",
        },
    )
    assert raised.status == 201, raised.body
    escalation = raised.json()["escalation"]
    assert escalation["title"] == "Stage access blocked"
    assert escalation["description"] == "Decor cannot reach the hall"
    assert "reason" not in escalation
    escalation_id = escalation["id"]

    approval_read = harness.call(
        "GET", f"/approvals/{request_id}", headers=target_head_headers
    )
    assert approval_read.status == 200, approval_read.body
    approval_escalation = approval_read.json()["approval"]["escalation"]
    assert approval_escalation["title"] == "Stage access blocked"
    assert approval_escalation["description"] == "Decor cannot reach the hall"

    live_task_id = make_task(
        harness.database, creator_id=2, source_vertical_id=1,
        responsible_vertical_id=2,
    )
    raised_task = harness.call(
        "POST",
        "/coordination/escalations",
        headers=target_head_headers,
        json_body={
            "item_type": "TASK",
            "item_id": live_task_id,
            "title": "Generator handoff",
        },
    )
    assert raised_task.status == 201, raised_task.body
    task_read = harness.call(
        "GET", f"/tasks/{live_task_id}", headers=target_head_headers
    )
    assert task_read.status == 200, task_read.body
    task_escalation = task_read.json()["task"]["escalation"]
    assert task_escalation["title"] == "Generator handoff"
    assert task_escalation["description"] is None

    inbox = harness.call(
        "GET", "/coordination/escalations", headers=fco_headers
    )
    assert inbox.status == 200, inbox.body
    detail = inbox.json()["escalations"][0]
    assert detail["title"] == "Stage access blocked"
    assert detail["description"] == "Decor cannot reach the hall"
    assert detail["history"][0]["details"] == "Decor cannot reach the hall"

    detail_response = harness.call(
        "GET", f"/coordination/escalations/{escalation_id}", headers=fco_headers
    )
    assert detail_response.status == 200, detail_response.body
    assert detail_response.json()["escalation"]["title"] == "Stage access blocked"
    assert (
        detail_response.json()["escalation"]["description"]
        == "Decor cannot reach the hall"
    )

    raiser_status = harness.call(
        "GET", f"/coordination/escalations/{escalation_id}",
        headers=target_head_headers,
    )
    assert raiser_status.status == 200, raiser_status.body
    assert raiser_status.json()["escalation"]["title"] == "Stage access blocked"
    assert (
        raiser_status.json()["escalation"]["description"]
        == "Decor cannot reach the hall"
    )

    notices = harness.call("GET", "/notifications", headers=fco_headers)
    assert notices.status == 200, notices.body
    received = [
        item for item in notices.json()["notifications"]
        if item["event_type"] == "FCO_ESCALATION_RECEIVED"
        and "Stage access blocked" in item["title"]
    ]
    assert len(received) == 1
    assert "Stage access blocked" in received[0]["title"]
    assert "Decor cannot reach the hall" in received[0]["body"]

    advanced = harness.call(
        "POST",
        f"/coordination/escalations/{escalation_id}/status",
        headers=fco_headers,
        json_body={"status": "RECEIVED"},
    )
    assert advanced.status == 200, advanced.body
    assert advanced.json()["escalation"]["status"] == "RECEIVED"
    assert advanced.json()["escalation"]["title"] == "Stage access blocked"

    raiser_notices = harness.call(
        "GET", "/notifications", headers=target_head_headers
    )
    assert raiser_notices.status == 200, raiser_notices.body
    status_notices = [
        item for item in raiser_notices.json()["notifications"]
        if item["event_type"] == "FCO_ESCALATION_STATUS_CHANGED"
    ]
    assert status_notices
    assert "Stage access blocked" in status_notices[-1]["body"]


def test_title_only_escalation_has_null_description(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = make_task(
        harness.database, creator_id=2, source_vertical_id=1,
        responsible_vertical_id=2,
    )
    response = harness.call(
        "POST",
        "/coordination/escalations",
        headers=_headers(harness, TARGET_HEAD_ROLL),
        json_body={"item_type": "TASK", "item_id": task_id, "title": "Need handoff"},
    )
    assert response.status == 201, response.body
    escalation = response.json()["escalation"]
    assert escalation["title"] == "Need handoff"
    assert escalation["description"] is None
    assert query(
        harness.database,
        "SELECT title, reason FROM task_escalation WHERE id = ?",
        (escalation["id"],),
    )[0]["title"] == "Need handoff"


@pytest.mark.parametrize(
    "roll",
    [FC_ROLL, FCO_ROLL, "R-Vol-1"],
)
def test_title_does_not_change_raise_authorization_or_denial_recording(
    tmp_path: Path, roll: str
) -> None:
    harness = _harness(tmp_path)
    if roll == "R-Vol-1":
        roll = str(query(harness.database, "SELECT roll_number FROM person"
                         " WHERE role = 'Volunteer' ORDER BY id LIMIT 1")[0]["roll_number"])
    _, request_id = _pending_request(harness)
    response = harness.call(
        "POST",
        "/coordination/escalations",
        headers=_headers(harness, roll),
        json_body={
            "item_type": "APPROVAL_REQUEST",
            "item_id": request_id,
            "title": "Not allowed",
        },
    )
    assert response.status == 403, response.body
    assert response.json()["error"]["code"] == "FORBIDDEN"
    assert count(
        harness.database,
        "authorization_denial",
        "operation = 'COORDINATION_ESCALATION_RAISE'",
    ) == 1
    assert count(harness.database, "task_escalation") == 0


def test_decline_then_explicit_escalation_persists_its_own_title(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = make_task(
        harness.database, creator_id=2, source_vertical_id=1,
        responsible_vertical_id=2, approval_state="NOT_REQUIRED",
    )
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO task_history (task_id, field_name, old_value,"
            " new_value, changed_at, actor_person_id, actor_role,"
            " actor_vertical_id, reason)"
            " VALUES (?, 'TASK_CREATED', NULL, 'ACTIVE', ?, 2, 'Head', 1,"
            " 'MANUAL_CREATED')",
            (task_id, "2026-11-13T08:00:00+00:00"),
        )
        connection.commit()
    finally:
        connection.close()
    long_reason = "  " + ("r" * 130) + "  "
    response = harness.call(
        "POST",
        f"/tasks/{task_id}/decline",
        headers=_headers(harness, TARGET_HEAD_ROLL),
        json_body={"reason": long_reason},
    )
    assert response.status == 200, response.body
    assert response.json()["escalation_id"] is None
    raised = harness.call(
        "POST", "/coordination/escalations", headers=_headers(harness, TARGET_HEAD_ROLL),
        json_body={"item_type": "TASK", "item_id": task_id,
                   "title": "Please review the decline", "description": long_reason},
    )
    assert raised.status == 201, raised.body
    escalation_id = raised.json()["escalation"]["id"]
    stored = query(
        harness.database,
        "SELECT title, reason FROM task_escalation WHERE id = ?",
        (escalation_id,),
    )[0]
    assert stored["title"] == "Please review the decline"
    assert stored["reason"] == "r" * 130
