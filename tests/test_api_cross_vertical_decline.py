"""Head decline of a Head-created cross-vertical task (hybrid model).

Covers ``POST /tasks/{task_id}/decline``: receiving-Head-only authority,
required reason, cancellation/hiding semantics, creator notification, and
explicit escalation to FCO and preservation of an existing escalation's context.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.api.matrix import OPERATIONS, ROUTE_OPERATIONS  # noqa: E402
from backend.db.connection import connect  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    AH_ROLL,
    HEAD2_ROLL,
    HEAD_ROLL,
    NOW,
    VOLUNTEER_ROLL,
    ApiHarness,
    add_person,
    build_harness,
    count,
    query,
    seed_team,
    seed_world,
)

FC_ID = 20
FCO_ID = 21
FC_ROLL = "R-FC"
FCO_ROLL = "R-FCO"
AH_VERT2_ID = 12
AH_VERT2_ROLL = "R-AH3"
DESCRIPTION = "Carry the spare generator"


@pytest.fixture()
def harness(tmp_path: Path) -> ApiHarness:
    built = build_harness(tmp_path)
    seed_world(built.database)
    seed_team(built.database)
    add_person(
        built.database,
        person_id=AH_VERT2_ID,
        name="AH Three",
        role="AH",
        roll_number=AH_VERT2_ROLL,
        discord_id="200000000000000012",
        vertical_id=2,
        reports_to=8,
    )
    connection = connect(built.database)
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
                    person_id,
                    name,
                    f"user-{person_id}",
                    f"synthetic-phone-{person_id}",
                    role,
                    roll_number,
                ),
            )
        connection.commit()
    finally:
        connection.close()
    return built


_TOKENS: dict[tuple[str, str], str] = {}


def _headers(
    harness: ApiHarness, roll: str, *, key: str | None = None
) -> dict[str, str]:
    cache_key = (str(harness.database), roll)
    token = _TOKENS.get(cache_key)
    if token is None:
        token = harness.sign_in(roll)
        _TOKENS[cache_key] = token
    headers = {"authorization": f"Bearer {token}"}
    if key is not None:
        headers["idempotency-key"] = key
    return headers


def _create_head_cross_task(harness: ApiHarness) -> int:
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, HEAD_ROLL),
        json_body={
            "source_vertical_id": 1,
            "task_type": "CROSS_VERTICAL",
            "responsible_vertical_id": 2,
            "assignment_mode": "EXPLICIT",
            "description": DESCRIPTION,
            "assignee_person_ids": [AH_VERT2_ID],
        },
    )
    assert response.status == 201, response.body
    assert response.json()["approval_state"] == "NOT_REQUIRED"
    return int(response.json()["task"]["id"])


def _decline(
    harness: ApiHarness,
    task_id: int,
    *,
    roll: str = HEAD2_ROLL,
    body: object | None = None,
    key: str | None = None,
):
    return harness.call(
        "POST",
        f"/tasks/{task_id}/decline",
        headers=_headers(harness, roll, key=key),
        json_body={"reason": "  Not ours this week  "} if body is None else body,
    )


def test_decline_route_is_matrix_classified_head_only() -> None:
    assert ROUTE_OPERATIONS[("POST", "/tasks/{task_id}/decline")] == "TASK_DECLINE"
    operation = OPERATIONS["TASK_DECLINE"]
    assert operation.allowed_roles == frozenset({"Head"})
    assert "MANAGE_TASK" in operation.matrix_operations


def test_decline_cancels_and_notifies_before_any_explicit_escalation(
    harness: ApiHarness,
) -> None:
    task_id = _create_head_cross_task(harness)
    assert count(harness.database, "approval_request") == 0

    response = _decline(harness, task_id)

    assert response.status == 200, response.body
    payload = response.json()
    assert payload["task_id"] == task_id
    assert payload["declined"] is True
    assert payload["escalation_id"] is None
    assert count(harness.database, "task_escalation") == 0
    assert count(harness.database, "notification", "event_type = 'FCO_ESCALATION_RECEIVED'") == 0
    raised = harness.call(
        "POST", "/coordination/escalations", headers=_headers(harness, HEAD2_ROLL),
        json_body={"item_type": "TASK", "item_id": task_id,
                   "title": "Declined request", "description": "Not ours this week"},
    )
    assert raised.status == 201, raised.body
    escalation_id = raised.json()["escalation"]["id"]

    task = query(
        harness.database,
        "SELECT cancellation, version, approval_state FROM task WHERE id = ?",
        (task_id,),
    )[0]
    assert (task["cancellation"], task["version"], task["approval_state"]) == (
        "CANCELLED",
        2,
        "NOT_REQUIRED",
    )
    assignees = query(
        harness.database,
        "SELECT person_id, cancelled FROM task_assignee WHERE task_id = ?",
        (task_id,),
    )
    assert [(row["person_id"], row["cancelled"]) for row in assignees] == [
        (AH_VERT2_ID, 1)
    ]
    history = query(
        harness.database,
        "SELECT field_name, old_value, new_value, actor_person_id, actor_role,"
        " actor_vertical_id, reason FROM task_history WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    assert [row["field_name"] for row in history] == ["TASK_CREATED", "cancellation"]
    assert tuple(history[-1]) == (
        "cancellation",
        "ACTIVE",
        "CANCELLED",
        8,
        "Head",
        2,
        "Not ours this week",
    )

    escalation = query(
        harness.database,
        "SELECT task_id, approval_request_id, reason, raised_by_person_id, status"
        " FROM task_escalation WHERE id = ?",
        (escalation_id,),
    )[0]
    assert tuple(escalation) == (
        task_id,
        None,
        "Not ours this week",
        8,
        "ESCALATED_TO_FCO",
    )
    actions = query(
        harness.database,
        "SELECT action_type, old_status, new_status, details, actor_person_id,"
        " actor_role, actor_vertical_id FROM task_escalation_action"
        " WHERE escalation_id = ? ORDER BY id",
        (escalation_id,),
    )
    assert len(actions) == 1
    assert tuple(actions[0]) == (
        "RAISED",
        None,
        "ESCALATED_TO_FCO",
        "Not ours this week",
        8,
        "Head",
        2,
    )

    notifications = query(
        harness.database,
        "SELECT event_type, recipient_person_id, dedupe_key FROM notification"
        " WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    assert {
        (row["event_type"], row["recipient_person_id"], row["dedupe_key"])
        for row in notifications
    } == {
        ("TASK_ASSIGNED", AH_VERT2_ID, f"TASK_ASSIGNED:{task_id}:{AH_VERT2_ID}"),
        (
            "HEAD_CROSS_VERTICAL_TASK",
            8,
            f"HEAD_CROSS_VERTICAL_TASK:{task_id}:8",
        ),
        ("TASK_CANCELLED", AH_VERT2_ID, f"TASK_CANCELLED:{task_id}:{AH_VERT2_ID}"),
        ("TASK_DECLINED", 2, f"TASK_DECLINED:{task_id}:2"),
        (
            "FCO_ESCALATION_RECEIVED",
            FCO_ID,
            f"FCO_ESCALATION_RECEIVED:{escalation_id}:{FCO_ID}",
        ),
    }

    creator_feed = harness.call(
        "GET", "/notifications", headers=_headers(harness, HEAD_ROLL)
    )
    assert creator_feed.status == 200, creator_feed.body
    declined = [
        item
        for item in creator_feed.json()["notifications"]
        if item["event_type"] == "TASK_DECLINED"
    ]
    assert len(declined) == 1
    assert declined[0]["title"] == "Task declined"
    assert "declined" in declined[0]["body"].lower()
    assert DESCRIPTION in declined[0]["body"]
    assert declined[0]["deep_link"] is None

    fco_feed = harness.call(
        "GET", "/notifications", headers=_headers(harness, FCO_ROLL)
    )
    assert fco_feed.status == 200, fco_feed.body
    receipts = [
        item
        for item in fco_feed.json()["notifications"]
        if item["event_type"] == "FCO_ESCALATION_RECEIVED"
    ]
    assert len(receipts) == 1
    assert DESCRIPTION in receipts[0]["body"]
    assert receipts[0]["deep_link"] == f"/coordination/escalations/{escalation_id}"

    detail = harness.call(
        "GET",
        f"/coordination/escalations/{escalation_id}",
        headers=_headers(harness, FCO_ROLL),
    )
    assert detail.status == 200, detail.body
    view = detail.json()["escalation"]
    assert view["status"] == "ESCALATED_TO_FCO"
    assert view["task"]["cancellation"] == "CANCELLED"
    assert view["task"]["description"] == DESCRIPTION
    assert [item["action_type"] for item in view["history"]] == ["RAISED"]
    assert any(
        item["field_name"] == "cancellation"
        and item["old_value"] == "ACTIVE"
        and item["new_value"] == "CANCELLED"
        and item["actor_role"] == "Head"
        for item in view["task_history"]
    )
    inbox = harness.call(
        "GET", "/coordination/escalations", headers=_headers(harness, FCO_ROLL)
    )
    assert inbox.status == 200, inbox.body
    assert any(
        item["id"] == escalation_id and item["task"]["cancellation"] == "CANCELLED"
        for item in inbox.json()["escalations"]
    )

    for roll in (HEAD_ROLL, HEAD2_ROLL, ADMIN_ROLL):
        hidden = harness.call(
            "GET", f"/tasks/{task_id}", headers=_headers(harness, roll)
        )
        assert hidden.status == 404, (roll, hidden.body)
        assert hidden.json()["error"]["code"] == "NOT_FOUND"
    listed = harness.call("GET", "/tasks", headers=_headers(harness, ADMIN_ROLL))
    assert listed.status == 200
    assert task_id not in {item["id"] for item in listed.json()["tasks"]}
    for roll in (HEAD_ROLL, HEAD2_ROLL):
        dashboard = harness.call(
            "GET", "/dashboard/head", headers=_headers(harness, roll)
        )
        assert dashboard.status == 200, dashboard.body
        body = dashboard.json()
        assert task_id not in {item["id"] for item in body["cross_vertical_tasks"]}
        assert task_id not in {item["task"]["id"] for item in body["tasks"]}


def test_decline_refuses_after_an_assignee_accepts_work(
    harness: ApiHarness,
) -> None:
    task_id = _create_head_cross_task(harness)
    accepted = harness.call(
        "POST",
        f"/tasks/{task_id}/agreement",
        headers=_headers(harness, AH_VERT2_ROLL),
        json_body={"agreement": "ACCEPTED"},
    )
    assert accepted.status == 200, accepted.body

    response = _decline(harness, task_id)

    assert response.status == 409, response.body
    assert response.json()["error"]["code"] == "CONFLICT"
    task = query(
        harness.database,
        "SELECT cancellation, version FROM task WHERE id = ?",
        (task_id,),
    )[0]
    assert (task["cancellation"], task["version"]) == ("ACTIVE", 1)
    assert count(harness.database, "task_escalation") == 0
    assert count(
        harness.database,
        "task_history",
        "task_id = ? AND field_name = 'cancellation'",
        (task_id,),
    ) == 0
    assert count(
        harness.database, "notification", "event_type = 'TASK_DECLINED'"
    ) == 0


def test_source_head_cannot_decline_the_responsible_verticals_task(
    harness: ApiHarness,
) -> None:
    task_id = _create_head_cross_task(harness)

    response = _decline(harness, task_id, roll=HEAD_ROLL)

    assert response.status == 403, response.body
    assert response.json()["error"]["code"] == "FORBIDDEN"
    denial = query(
        harness.database,
        "SELECT operation, subject_type, subject_id, reason"
        " FROM authorization_denial ORDER BY id DESC LIMIT 1",
    )[0]
    assert tuple(denial) == ("TASK_DECLINE", "TASK", task_id, "NOT_RESPONSIBLE_HEAD")
    task = query(
        harness.database,
        "SELECT cancellation, version FROM task WHERE id = ?",
        (task_id,),
    )[0]
    assert (task["cancellation"], task["version"]) == ("ACTIVE", 1)
    assert count(harness.database, "task_escalation") == 0


@pytest.mark.parametrize(
    "roll",
    [AH_ROLL, AH_VERT2_ROLL, ADMIN_ROLL, VOLUNTEER_ROLL, FC_ROLL, FCO_ROLL],
)
def test_non_head_roles_cannot_decline_and_are_recorded_as_not_role(
    harness: ApiHarness, roll: str
) -> None:
    task_id = _create_head_cross_task(harness)

    response = _decline(harness, task_id, roll=roll)

    assert response.status == 403, (roll, response.body)
    assert response.json()["error"]["code"] == "FORBIDDEN"
    denial = query(
        harness.database,
        "SELECT operation, subject_type, subject_id, reason"
        " FROM authorization_denial ORDER BY id DESC LIMIT 1",
    )[0]
    assert tuple(denial) == ("TASK_DECLINE", "TASK", task_id, "NOT_ROLE")
    task = query(
        harness.database,
        "SELECT cancellation, version FROM task WHERE id = ?",
        (task_id,),
    )[0]
    assert (task["cancellation"], task["version"]) == ("ACTIVE", 1)
    assert count(harness.database, "task_escalation") == 0


def test_decline_refuses_internal_task_and_hidden_pending_task(
    harness: ApiHarness,
) -> None:
    internal = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, HEAD_ROLL),
        json_body={
            "source_vertical_id": 1,
            "task_type": "INTERNAL",
            "assignment_mode": "EXPLICIT",
            "description": "Internal task",
            "assignee_person_ids": [4],
        },
    )
    assert internal.status == 201, internal.body
    internal_id = internal.json()["task"]["id"]
    refused = _decline(harness, internal_id, roll=HEAD_ROLL)
    assert refused.status == 409, refused.body
    assert refused.json()["error"]["code"] == "CONFLICT"
    assert count(harness.database, "task_escalation") == 0

    pending = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, AH_ROLL),
        json_body={
            "source_vertical_id": 1,
            "task_type": "CROSS_VERTICAL",
            "responsible_vertical_id": 2,
            "assignment_mode": "EXPLICIT",
            "description": "Awaiting approval",
            "assignee_person_ids": [AH_VERT2_ID],
        },
    )
    assert pending.status == 201, pending.body
    assert pending.json()["approval_state"] == "PENDING"
    pending_id = pending.json()["task"]["id"]
    hidden = _decline(harness, pending_id)
    assert hidden.status == 404, hidden.body
    assert hidden.json()["error"]["code"] == "NOT_FOUND"
    assert query(
        harness.database,
        "SELECT approval_state, cancellation FROM task WHERE id = ?",
        (pending_id,),
    )[0]["approval_state"] == "PENDING"
    assert count(harness.database, "task_escalation") == 0


def test_decline_validates_the_reason_body_and_boundary(
    harness: ApiHarness,
) -> None:
    task_id = _create_head_cross_task(harness)

    for body in (
        {},
        {"reason": ""},
        {"reason": "x" * 1001},
        {"reason": "valid", "role": "Head"},
    ):
        response = _decline(harness, task_id, body=body)
        assert response.status == 422, (body, response.body)
        assert response.json()["error"]["code"] == "INVALID_REQUEST"
    blank = _decline(harness, task_id, body={"reason": "   "})
    assert blank.status == 409, blank.body
    assert blank.json()["error"]["code"] == "CONFLICT"
    assert query(
        harness.database,
        "SELECT cancellation, version FROM task WHERE id = ?",
        (task_id,),
    )[0]["cancellation"] == "ACTIVE"
    assert count(harness.database, "task_escalation") == 0

    boundary = _decline(harness, task_id, body={"reason": "z" * 1000})
    assert boundary.status == 200, boundary.body
    assert boundary.json()["escalation_id"] is None
    stored = query(
        harness.database,
        "SELECT reason FROM task_history WHERE task_id = ? AND field_name = 'cancellation'",
        (task_id,),
    )[0]
    assert stored["reason"] == "z" * 1000


def test_decline_is_idempotent_for_a_replayed_key(harness: ApiHarness) -> None:
    task_id = _create_head_cross_task(harness)
    key = "decline-key-0123456789abcdef"

    first = _decline(harness, task_id, key=key)
    second = _decline(harness, task_id, key=key)
    assert first.status == 200, first.body
    assert second.status == 200, second.body
    assert second.body == first.body
    assert count(harness.database, "task_escalation") == 0
    assert count(harness.database, "task_escalation_action") == 0
    assert count(
        harness.database,
        "task_history",
        "task_id = ? AND field_name = 'cancellation'",
        (task_id,),
    ) == 1
    assert count(
        harness.database, "notification", "event_type = 'TASK_DECLINED'"
    ) == 1
    assert count(harness.database, "idempotency_key") == 1

    reused = _decline(
        harness,
        task_id,
        key=key,
        body={"reason": "A different reason"},
    )
    assert reused.status == 422, reused.body
    assert reused.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert count(harness.database, "task_escalation") == 0
    assert count(
        harness.database, "notification", "event_type = 'TASK_DECLINED'"
    ) == 1


def test_decline_appends_to_an_existing_escalation_without_duplicate_receipt(
    harness: ApiHarness,
) -> None:
    task_id = _create_head_cross_task(harness)
    raised = harness.call(
        "POST",
        "/coordination/escalations",
        headers=_headers(harness, HEAD_ROLL),
        json_body={
            "item_type": "TASK",
            "item_id": task_id,
            "title": "Need coordination",
            "description": "Need coordination",
        },
    )
    assert raised.status == 201, raised.body
    escalation_id = raised.json()["escalation"]["id"]
    advanced = harness.call(
        "POST",
        f"/coordination/escalations/{escalation_id}/status",
        headers=_headers(harness, FCO_ROLL),
        json_body={"status": "RECEIVED"},
    )
    assert advanced.status == 200, advanced.body
    before = query(
        harness.database,
        "SELECT reason, status, updated_at FROM task_escalation WHERE id = ?",
        (escalation_id,),
    )[0]

    response = _decline(
        harness, task_id, body={"reason": "Declining after review"}
    )

    assert response.status == 200, response.body
    assert response.json()["escalation_id"] == escalation_id
    stored = query(
        harness.database,
        "SELECT reason, status, updated_at FROM task_escalation WHERE id = ?",
        (escalation_id,),
    )[0]
    assert (stored["reason"], stored["status"]) == ("Need coordination", "RECEIVED")
    assert stored["updated_at"] != before["updated_at"]
    assert count(harness.database, "task_escalation") == 1
    assert count(
        harness.database,
        "notification",
        "event_type = 'FCO_ESCALATION_RECEIVED' AND task_id = ?",
        (task_id,),
    ) == 1
    detail = harness.call(
        "GET",
        f"/coordination/escalations/{escalation_id}",
        headers=_headers(harness, FCO_ROLL),
    )
    assert detail.status == 200, detail.body
    view = detail.json()["escalation"]
    assert view["status"] == "RECEIVED"
    assert view["title"] == "Need coordination"
    assert view["description"] == "Need coordination"
    assert view["task"]["cancellation"] == "CANCELLED"
    assert [item["action_type"] for item in view["history"]] == [
        "RAISED",
        "STATUS_CHANGED",
        "COORDINATION_NOTE",
    ]
    note = view["history"][-1]
    assert note["details"] == "Declining after review"
    assert note["old_status"] == note["new_status"] == "RECEIVED"
    assert (note["actor_person_id"], note["actor_role"], note["actor_name"]) == (
        8,
        "Head",
        "Head Two",
    )
    assert any(
        item["field_name"] == "cancellation"
        and item["new_value"] == "CANCELLED"
        for item in view["task_history"]
    )
    assert before["updated_at"] == NOW
