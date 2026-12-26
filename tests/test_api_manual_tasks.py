"""``POST /tasks``: an AH or Head creates a task without a proposal.

The route is the API surface of owner decision 2026-12-04. These tests pin the
contract (body, 201 shape, idempotency), the route-level and service-level
authorization, the validation errors, and the places the created task appears.
The service/materializer parity cases live in ``tests/test_manual_tasks.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.api.matrix import OPERATIONS, ROUTE_OPERATIONS  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    AH_ROLL,
    HEAD_ROLL,
    VOLUNTEER2_ROLL,
    VOLUNTEER_ROLL,
    ApiHarness,
    add_person,
    build_harness,
    count,
    query,
    seed_team,
    seed_world,
)

KEY = "manual-task-key-0123456789"
AH_VERT2_ID = 12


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
        roll_number="R-AH3",
        discord_id="100000000000000012",
        vertical_id=2,
    )
    return built


def _headers(
    harness: ApiHarness, roll: str, *, key: str | None = None
) -> dict[str, str]:
    headers = {"authorization": f"Bearer {harness.sign_in(roll)}"}
    if key is not None:
        headers["idempotency-key"] = key
    return headers


def _body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "source_vertical_id": 1,
        "task_type": "INTERNAL",
        "assignment_mode": "EXPLICIT",
        "description": "Arrange the generator",
        "assignee_person_ids": [4],
    }
    body.update(overrides)
    return body


def _last_denial(harness: ApiHarness) -> object:
    rows = query(
        harness.database,
        "SELECT * FROM authorization_denial ORDER BY id DESC LIMIT 1",
    )
    assert rows
    return rows[0]


def _notifications(harness: ApiHarness, task_id: int) -> list[tuple[str, int]]:
    rows = query(
        harness.database,
        "SELECT event_type, recipient_person_id FROM notification"
        " WHERE (task_id = ? OR approval_request_id IN"
        " (SELECT id FROM approval_request WHERE task_id = ?))"
        " ORDER BY event_type, recipient_person_id",
        (task_id, task_id),
    )
    return [
        (str(row["event_type"]), int(row["recipient_person_id"])) for row in rows
    ]


# ---------------------------------------------------------------------------
# The happy paths
# ---------------------------------------------------------------------------


def test_an_ah_creates_an_internal_explicit_task(harness: ApiHarness) -> None:
    response = harness.call(
        "POST", "/tasks", headers=_headers(harness, AH_ROLL), json_body=_body()
    )

    assert response.status == 201, response.body
    payload = response.json()
    assert payload["approval_state"] == "NOT_REQUIRED"
    task = payload["task"]
    assert task["origin"] == "MANUAL"
    assert task["proposal_id"] is None
    assert task["creator_id"] == 3
    assert task["creator_role"] == "AH"
    assert task["description"] == "Arrange the generator"
    assert task["source_vertical_id"] == 1
    assert task["responsible_vertical_id"] == 1
    assert _notifications(harness, task["id"]) == [("TASK_ASSIGNED", 4)]


def test_an_ah_creates_an_open_task_with_the_capacity_encoding(
    harness: ApiHarness,
) -> None:
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, AH_ROLL),
        json_body=_body(
            assignment_mode="OPEN",
            assignee_person_ids=[],
            people_needed=2,
        ),
    )

    assert response.status == 201, response.body
    task = response.json()["task"]
    assert task["assignment_mode"] == "OPEN"
    assert task["people_needed"] == 2
    assert task["people_needed_unlimited"] is False
    events = _notifications(harness, task["id"])
    assert ("OPEN_TASK_AVAILABLE", 4) in events
    assert ("OPEN_TASK_AVAILABLE", 7) in events


def test_a_head_creates_a_cross_vertical_task_directly(harness: ApiHarness) -> None:
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, HEAD_ROLL),
        json_body=_body(
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignee_person_ids=[AH_VERT2_ID],
        ),
    )

    assert response.status == 201, response.body
    payload = response.json()
    assert payload["approval_state"] == "NOT_REQUIRED"
    assert payload["task"]["task_type"] == "CROSS_VERTICAL"
    assert payload["task"]["responsible_vertical_id"] == 2
    assert count(harness.database, "approval_request") == 0
    assert ("HEAD_CROSS_VERTICAL_TASK", 8) in _notifications(
        harness, payload["task"]["id"]
    )
    assert ("TASK_ASSIGNED", AH_VERT2_ID) in _notifications(
        harness, payload["task"]["id"]
    )


def test_an_ah_cross_vertical_task_opens_an_approval(harness: ApiHarness) -> None:
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, AH_ROLL),
        json_body=_body(
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignee_person_ids=[AH_VERT2_ID],
            request_message="Please approve",
        ),
    )

    assert response.status == 201, response.body
    payload = response.json()
    assert payload["approval_state"] == "PENDING"
    task_id = payload["task"]["id"]
    request = query(
        harness.database,
        "SELECT requested_by, request_message FROM approval_request"
        " WHERE task_id = ?",
        (task_id,),
    )
    assert len(request) == 1
    assert request[0]["requested_by"] == 3
    assert request[0]["request_message"] == "Please approve"
    assert _notifications(harness, task_id) == [
        ("CROSS_VERTICAL_REQUEST", 8),
        ("CROSS_VERTICAL_REQUEST", AH_VERT2_ID),
    ]


def test_the_created_task_is_listed_and_on_the_ah_dashboard(
    harness: ApiHarness,
) -> None:
    created = harness.call(
        "POST", "/tasks", headers=_headers(harness, AH_ROLL), json_body=_body()
    ).json()["task"]

    listed = harness.call(
        "GET", "/tasks", headers=_headers(harness, AH_ROLL)
    ).json()
    assert created["id"] in {task["id"] for task in listed["tasks"]}

    dashboard = harness.call(
        "GET", "/dashboard/ah", headers=_headers(harness, AH_ROLL)
    ).json()
    created_ids = {item["task"]["id"] for item in dashboard["created_tasks"]}
    assert created["id"] in created_ids


def test_the_new_route_is_one_matrix_operation(harness: ApiHarness) -> None:
    assert ROUTE_OPERATIONS[("POST", "/tasks")] == "TASK_CREATE"
    operation = OPERATIONS["TASK_CREATE"]
    assert operation.allowed_roles == frozenset({"AH", "Head", "FC", "FCO"})
    assert "CREATE_TASK_OWN_VERTICAL" in operation.matrix_operations
    assert "RAISE_CROSS_VERTICAL" in operation.matrix_operations


# ---------------------------------------------------------------------------
# Authorization
# ---------------------------------------------------------------------------


def test_a_volunteer_is_refused_and_the_denial_is_recorded(
    harness: ApiHarness,
) -> None:
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, VOLUNTEER_ROLL),
        json_body=_body(),
    )

    assert response.status == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    denial = _last_denial(harness)
    assert denial["operation"] == "TASK_CREATE"
    assert denial["reason"] == "NOT_ROLE"
    assert count(harness.database, "task") == 0


def test_a_head_cannot_create_in_a_vertical_they_do_not_belong_to(
    harness: ApiHarness,
) -> None:
    # Head One belongs to vertical 1; vertical 2 is another Head's vertical.
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, HEAD_ROLL),
        json_body=_body(source_vertical_id=2),
    )

    assert response.status == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    denial = _last_denial(harness)
    assert denial["operation"] == "TASK_CREATE"
    assert denial["reason"] == "NOT_VERTICAL"
    assert count(harness.database, "task") == 0


# ---------------------------------------------------------------------------
# Validation and refusal
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        _body(description="   "),
        _body(assignee_person_ids=[]),
        _body(assignee_person_ids=[4, 4]),
        _body(assignee_person_ids=[5]),
        _body(assignee_person_ids=[10]),
        _body(
            assignment_mode="OPEN",
            assignee_person_ids=[],
            people_needed=None,
        ),
        _body(
            assignment_mode="OPEN",
            assignee_person_ids=[],
            people_needed=2,
            people_needed_unlimited=True,
        ),
        _body(
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=None,
        ),
        _body(
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=1,
        ),
    ],
    ids=[
        "blank-description",
        "explicit-without-assignees",
        "duplicate-assignees",
        "inactive-assignee",
        "assignee-outside-vertical",
        "open-without-capacity",
        "open-with-two-capacity-encodings",
        "cross-vertical-without-responsible",
        "cross-vertical-into-own-vertical",
    ],
)
def test_invalid_manual_tasks_are_422_and_write_nothing(
    harness: ApiHarness, body: dict[str, object]
) -> None:
    before = count(harness.database, "task")
    response = harness.call(
        "POST", "/tasks", headers=_headers(harness, AH_ROLL), json_body=body
    )

    assert response.status == 422, response.body
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert count(harness.database, "task") == before


def test_a_cross_vertical_task_without_approvers_is_a_409(
    harness: ApiHarness,
) -> None:
    connection = None
    from backend.db.connection import connect

    add_person(
        harness.database,
        person_id=13,
        name="Solo AH",
        role="AH",
        roll_number="R-SOLO",
        discord_id="100000000000000013",
        vertical_id=1,
    )
    connection = connect(harness.database)
    try:
        with connection:
            connection.execute("INSERT INTO vertical (id, name) VALUES (3, 'Empty')")
            connection.execute(
                "INSERT INTO person_vertical (person_id, vertical_id) VALUES (13, 3)"
            )
    finally:
        connection.close()

    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, "R-SOLO"),
        json_body=_body(
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=3,
            assignee_person_ids=[13],
        ),
    )

    assert response.status == 409, response.body
    assert response.json()["error"]["code"] == "CONFLICT"
    assert count(harness.database, "task") == 0


def test_unknown_body_fields_are_rejected(harness: ApiHarness) -> None:
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, AH_ROLL),
        json_body=_body(ptype="TASK"),
    )

    assert response.status == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


def test_the_key_replays_the_exact_response_and_creates_one_task(
    harness: ApiHarness,
) -> None:
    headers = _headers(harness, AH_ROLL, key=KEY)
    first = harness.call("POST", "/tasks", headers=headers, json_body=_body())
    second = harness.call("POST", "/tasks", headers=headers, json_body=_body())

    assert first.status == 201
    assert second.status == 201
    assert first.body == second.body
    assert count(harness.database, "task") == 1
    assert count(harness.database, "idempotency_key") == 1


def test_the_same_key_with_a_different_body_is_a_422_reuse(
    harness: ApiHarness,
) -> None:
    headers = _headers(harness, AH_ROLL, key=KEY)
    first = harness.call("POST", "/tasks", headers=headers, json_body=_body())
    reused = harness.call(
        "POST",
        "/tasks",
        headers=headers,
        json_body=_body(description="A different task"),
    )

    assert first.status == 201
    assert reused.status == 422
    assert reused.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert count(harness.database, "task") == 1


def test_the_key_is_optional(harness: ApiHarness) -> None:
    first = harness.call(
        "POST", "/tasks", headers=_headers(harness, AH_ROLL), json_body=_body()
    )
    second = harness.call(
        "POST", "/tasks", headers=_headers(harness, AH_ROLL), json_body=_body()
    )

    assert first.status == 201
    assert second.status == 201
    assert first.json()["task"]["id"] != second.json()["task"]["id"]
    assert count(harness.database, "task") == 2
    assert count(harness.database, "idempotency_key") == 0

# ---------------------------------------------------------------------------
# Feature 1 � "Assigned by" (owner decision 2026-12-11)
# ---------------------------------------------------------------------------


def _create_explicit_task(harness: ApiHarness) -> int:
    response = harness.call(
        "POST", "/tasks", headers=_headers(harness, AH_ROLL), json_body=_body()
    )
    assert response.status == 201, response.body
    return int(response.json()["task"]["id"])


def test_an_assignee_sees_who_assigned_an_explicit_task(
    harness: ApiHarness,
) -> None:
    task_id = _create_explicit_task(harness)

    view = harness.call(
        "GET", f"/tasks/{task_id}", headers=_headers(harness, VOLUNTEER_ROLL)
    )

    assert view.status == 200, view.body
    assignment = view.json()["task"]["my_assignment"]
    assert assignment["agreement"] == "AWAITING"
    assert assignment["assigned_by"] == {
        "person_id": 3,
        "name": "AH One",
        "role": "AH",
    }


def test_the_assigner_field_is_absent_for_non_assignees_and_claims(
    harness: ApiHarness,
) -> None:
    explicit_task = _create_explicit_task(harness)

    creator_view = harness.call(
        "GET", f"/tasks/{explicit_task}", headers=_headers(harness, AH_ROLL)
    )
    assert creator_view.status == 200, creator_view.body
    assert creator_view.json()["task"]["my_assignment"] is None

    open_task = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, AH_ROLL),
        json_body=_body(
            assignment_mode="OPEN",
            assignee_person_ids=[],
            people_needed=1,
            description="Set up the chairs",
        ),
    ).json()["task"]["id"]
    claimed = harness.call(
        "POST",
        f"/tasks/{open_task}/claims",
        headers=_headers(harness, VOLUNTEER_ROLL),
    )
    assert claimed.status == 201, claimed.body

    claim_view = harness.call(
        "GET", f"/tasks/{open_task}", headers=_headers(harness, VOLUNTEER_ROLL)
    )
    assert claim_view.status == 200, claim_view.body
    assignment = claim_view.json()["task"]["my_assignment"]
    assert assignment["agreement"] == "ACCEPTED"
    assert "assigned_by" not in assignment


def test_assigned_by_follows_a_reassignment(harness: ApiHarness) -> None:
    task_id = _create_explicit_task(harness)

    reassign = harness.call(
        "POST",
        f"/tasks/{task_id}/reassign",
        headers=_headers(harness, AH_ROLL),
        json_body={"expected_version": 1, "add": [7], "remove": [4]},
    )
    assert reassign.status == 200, reassign.body

    view = harness.call(
        "GET", f"/tasks/{task_id}", headers=_headers(harness, VOLUNTEER2_ROLL)
    )
    assert view.status == 200, view.body
    assert view.json()["task"]["my_assignment"]["assigned_by"] == {
        "person_id": 3,
        "name": "AH One",
        "role": "AH",
    }


def test_head_lists_active_heads_of_destination_vertical(
    harness: ApiHarness,
) -> None:
    add_person(
        harness.database,
        person_id=20,
        name="Inactive Head",
        role="Head",
        roll_number="R-HEADINACT",
        discord_id="100000000000000020",
        vertical_id=2,
        active=0,
    )
    response = harness.call(
        "GET", "/verticals/2/heads", headers=_headers(harness, HEAD_ROLL)
    )
    assert response.status == 200, response.body
    assert response.json()["heads"] == [{"person_id": 8, "name": "Head Two"}]

    missing = harness.call(
        "GET", "/verticals/99/heads", headers=_headers(harness, HEAD_ROLL)
    )
    assert missing.status == 404

    for roll in (AH_ROLL, VOLUNTEER_ROLL):
        denied = harness.call(
            "GET", "/verticals/2/heads", headers=_headers(harness, roll)
        )
        assert denied.status == 403


def test_head_creates_cross_vertical_task_assigned_directly_to_relevant_head(
    harness: ApiHarness,
) -> None:
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, HEAD_ROLL),
        json_body=_body(
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignee_person_ids=[8],
        ),
    )

    assert response.status == 201, response.body
    payload = response.json()
    assert payload["approval_state"] == "NOT_REQUIRED"
    assert payload["task"]["task_type"] == "CROSS_VERTICAL"
    assert payload["task"]["responsible_vertical_id"] == 2
    assert count(harness.database, "approval_request") == 0
    notifications = _notifications(harness, payload["task"]["id"])
    assert ("TASK_ASSIGNED", 8) in notifications
    assert ("HEAD_CROSS_VERTICAL_TASK", 8) in notifications


def test_ah_cannot_assign_cross_vertical_task_to_head(
    harness: ApiHarness,
) -> None:
    response = harness.call(
        "POST",
        "/tasks",
        headers=_headers(harness, AH_ROLL),
        json_body=_body(
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignee_person_ids=[8],
        ),
    )
    assert response.status == 422, response.body
    assert response.json()["error"]["code"] == "INVALID_REQUEST"