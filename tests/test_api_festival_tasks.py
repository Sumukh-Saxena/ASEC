"""FC festival-task assignment and Head/FCO status APIs (S2c).

Feature scope: SPEC §§4.1 item 6, 4.5, 4.6, 5.8, 8, 10-11; SRS
FR-AUT-01/02/04/06, FR-TSK-11, FR-NOT-01/04/05/07.

The compatibility API shares canonical task and assignment records.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

pytest.importorskip("fastapi")

from backend.db.connection import connect  # noqa: E402
from backend.tasks import (  # noqa: E402
    DelegationStateError,
    delegate_task,
    reassign_delegation,
    set_delegation_agreement,
    update_work_status,
)
from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    AH_ROLL,
    HEAD_ROLL,
    VOLUNTEER_ROLL,
    ApiHarness,
    add_person,
    api_config,
    assign,
    build_harness,
    count,
    make_task,
    query,
    seed_world,
)

FC_ID = 20
FC2_ID = 21
FCO_ID = 22
FCO2_ID = 23
HEAD2_ID = 8
INACTIVE_HEAD_ID = 24

FC_ROLL = "R-FC"
FC2_ROLL = "R-FC2"
FCO_ROLL = "R-FCO"
FCO2_ROLL = "R-FCO2"
HEAD2_ROLL = "R-HEAD2"
INACTIVE_HEAD_ROLL = "R-INACTIVE-HEAD"


def test_canonical_delegation_retains_each_upstream_assignment(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    fc = _headers(harness, FC_ROLL)
    fco = _headers(harness, FCO_ROLL)
    head = _headers(harness, HEAD_ROLL)
    ah = _headers(harness, AH_ROLL)
    volunteer = _headers(harness, VOLUNTEER_ROLL)

    def post(path: str, headers: dict[str, str], expected: int = 200, **body: object):
        response = harness.call("POST", path, headers=headers, json_body=body)
        assert response.status == expected, response.body
        return response.json()

    task_id = post(
        "/tasks", fc, 201, task_type="FESTIVAL", assignment_mode="EXPLICIT",
        description="Prepare festival signage", assignee_person_ids=[FCO_ID],
    )["task"]["id"]
    task_path = f"/tasks/{task_id}"
    post(f"{task_path}/agreement", fco, agreement="ACCEPTED")
    delegate = f"{task_path}/delegations"
    candidates = harness.call("GET", f"{delegate}/candidates", headers=fco)
    assert candidates.status == 200, candidates.body
    assert 2 in {item["person_id"] for item in candidates.json()["candidates"]}
    assert INACTIVE_HEAD_ID not in {
        item["person_id"] for item in candidates.json()["candidates"]
    }
    head_id = post(delegate, fco, 201, recipient_person_ids=[2])["delegations"][0]["id"]
    post(f"/delegations/{head_id}/agreement", head, agreement="ACCEPTED")
    ah_id = post(
        delegate, head, 201, recipient_person_ids=[3], source_delegation_id=head_id,
    )["delegations"][0]["id"]
    post(f"/delegations/{ah_id}/agreement", ah, agreement="ACCEPTED")
    body = {"recipient_person_ids": [4], "source_delegation_id": ah_id}
    retry_headers = {**ah, "Idempotency-Key": "delegate-volunteer-once"}
    assigned = post(delegate, retry_headers, 201, **body)
    assert post(delegate, retry_headers, 201, **body) == assigned
    post(delegate, ah, 409, **body)
    final = assigned["delegations"][0]
    assert final["task_id"] == task_id
    assert final["original_creator_id"] == FC_ID
    assert final["original_assignee_id"] == FCO_ID
    assert final["parent_delegation_id"] == ah_id
    volunteer_path = f"/delegations/{final['id']}"
    post(f"{volunteer_path}/agreement", volunteer, agreement="ACCEPTED")
    post(f"{volunteer_path}/status", volunteer, status="IN_PROGRESS")
    post(f"{task_path}/status", fco, status="IN_PROGRESS")
    post(f"{task_path}/status", fco, 409, status="COMPLETED")
    post(f"{volunteer_path}/status", volunteer, status="COMPLETED")
    for delegation_id, headers in ((ah_id, ah), (head_id, head)):
        post(f"/delegations/{delegation_id}/status", headers, status="IN_PROGRESS")
        post(f"/delegations/{delegation_id}/status", headers, status="COMPLETED")
    post(f"{task_path}/status", fco, status="COMPLETED")
    rows = query(harness.database, "SELECT id FROM task WHERE id = ?", (task_id,))
    assert len(rows) == 1
    receipts = query(
        harness.database,
        "SELECT recipient_person_id FROM notification WHERE task_id = ?"
        " AND event_type = 'DELEGATION_COMPLETED'",
        (task_id,),
    )
    assert {row["recipient_person_id"] for row in receipts} >= {FC_ID, FCO_ID, 2, 3}


def test_concurrent_delegations_to_the_same_person_commit_once(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = make_task(harness.database, creator_id=2)
    assign(harness.database, task_id, 2, agreement="ACCEPTED")
    barrier = Barrier(2)

    def attempt() -> str:
        connection = connect(harness.database)
        try:
            barrier.wait(timeout=10)
            try:
                delegate_task(connection, task_id, 2, [3])
            except DelegationStateError as error:
                return error.code
            return "COMMITTED"
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        attempts = [executor.submit(attempt) for _ in range(2)]
        assert sorted(future.result(timeout=20) for future in attempts) == [
            "COMMITTED", "DUPLICATE_DELEGATION",
        ]
    assert count(harness.database, "task_delegation", "task_id = ?", (task_id,)) == 1
    assert count(harness.database, "notification", "event_type = 'TASK_DELEGATED'") == 1
    connection = connect(harness.database)
    try:
        row = connection.execute("SELECT id FROM task_delegation WHERE task_id = ?", (task_id,))
        delegation_id = int(row.fetchone()["id"])
        set_delegation_agreement(connection, delegation_id, 3, "DENIED")
        update_work_status(connection, task_id, 2, "IN_PROGRESS")
        update_work_status(connection, task_id, 2, "COMPLETED")
        with pytest.raises(DelegationStateError, match="SOURCE_COMPLETED"):
            reassign_delegation(connection, delegation_id, 2, 4)
    finally:
        connection.close()


def _global_person(
    harness: ApiHarness, person_id: int, role: str, roll: str, name: str
) -> None:
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " active, roll_number) VALUES (?, ?, ?, ?, ?, 1, ?)",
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


def _harness(tmp_path: Path) -> ApiHarness:
    harness = build_harness(
        tmp_path,
        config=api_config({"AUTH_OTP_REQUEST_LIMIT": "100"}),
        database_name=f"festival-{tmp_path.name}.db",
    )
    seed_world(harness.database)
    _global_person(harness, FC_ID, "FC", FC_ROLL, "Festival Chief")
    _global_person(harness, FC2_ID, "FC", FC2_ROLL, "Second Chief")
    _global_person(harness, FCO_ID, "FCO", FCO_ROLL, "Festival Coordinator")
    _global_person(harness, FCO2_ID, "FCO", FCO2_ROLL, "Second Coordinator")
    add_person(
        harness.database,
        person_id=HEAD2_ID,
        name="Head Two",
        role="Head",
        roll_number=HEAD2_ROLL,
        discord_id="100000000000000008",
        vertical_id=2,
    )
    add_person(
        harness.database,
        person_id=INACTIVE_HEAD_ID,
        name="Inactive Head",
        role="Head",
        roll_number=INACTIVE_HEAD_ROLL,
        discord_id="100000000000000024",
        vertical_id=1,
        active=0,
    )
    return harness


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _create(
    harness: ApiHarness,
    roll: str,
    assignee_person_id: int,
    *,
    description: str = "Set up the main stage",
    key: str | None = None,
):
    headers = _headers(harness, roll)
    if key is not None:
        headers["Idempotency-Key"] = key
    return harness.call(
        "POST",
        "/festival-tasks",
        headers=headers,
        json_body={
            "assignee_person_id": assignee_person_id,
            "description": description,
        },
    )


def _status(
    harness: ApiHarness,
    roll: str,
    task_id: int,
    status: str,
    *,
    key: str | None = None,
):
    headers = _headers(harness, roll)
    if key is not None:
        headers["Idempotency-Key"] = key
    return harness.call(
        "POST",
        f"/festival-tasks/{task_id}/status",
        headers=headers,
        json_body={"status": status},
    )


def _cancel(
    harness: ApiHarness,
    roll: str,
    task_id: int,
    *,
    reason: str | None = None,
    key: str | None = None,
):
    headers = _headers(harness, roll)
    if key is not None:
        headers["Idempotency-Key"] = key
    body: dict[str, object] = {}
    if reason is not None:
        body["reason"] = reason
    return harness.call(
        "POST",
        f"/festival-tasks/{task_id}/cancel",
        headers=headers,
        json_body=body,
    )


def _assignees(harness: ApiHarness, roll: str):
    return harness.call(
        "GET", "/festival-tasks/assignees", headers=_headers(harness, roll)
    )


def _festival_task_row(harness: ApiHarness, task_id: int) -> dict[str, object]:
    rows = query(
        harness.database,
        "SELECT t.id, t.creator_id AS assigner_person_id, a.person_id AS assignee_person_id,"
        " t.description, CASE WHEN t.cancellation = 'CANCELLED' THEN t.cancellation"
        " ELSE a.work_status END AS status,"
        " (SELECT reason FROM task_history WHERE task_id = t.id"
        "  AND field_name = 'cancellation' ORDER BY id DESC LIMIT 1) AS cancellation_reason"
        " FROM task t JOIN task_assignee a ON a.task_id = t.id WHERE t.id = ?",
        (task_id,),
    )
    assert len(rows) == 1
    return dict(rows[0])


def test_fc_assignee_directory_contains_only_active_heads_and_fcos(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    response = _assignees(harness, FC_ROLL)
    assert response.status == 200, response.body
    assignees = response.json()["assignees"]
    assert {
        (entry["person_id"], entry["name"], entry["role"])
        for entry in assignees
    } == {
        (2, "Head One", "Head"),
        (HEAD2_ID, "Head Two", "Head"),
        (FCO_ID, "Festival Coordinator", "FCO"),
        (FCO2_ID, "Second Coordinator", "FCO"),
    }
    assert all(set(entry) == {"person_id", "name", "role"} for entry in assignees)
    assert all("phone" not in entry for entry in assignees)


@pytest.mark.parametrize(
    "roll", [ADMIN_ROLL, HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL, FCO_ROLL]
)
def test_only_fc_can_read_festival_task_assignee_directory(
    tmp_path: Path, roll: str
) -> None:
    assert _assignees(_harness(tmp_path), roll).status == 403


def test_fc_assigns_to_head_and_fco_with_audit_and_notification(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    baseline_tasks = count(harness.database, "task")

    head_task = _create(harness, FC_ROLL, HEAD2_ID)
    assert head_task.status == 201, head_task.body
    head_payload = head_task.json()["festival_task"]
    assert head_payload["assigner"]["person_id"] == FC_ID
    assert head_payload["assigner"]["role"] == "FC"
    assert head_payload["assignee"]["person_id"] == HEAD2_ID
    assert head_payload["assignee"]["role"] == "Head"
    assert head_payload["description"] == "Set up the main stage"
    assert head_payload["status"] == "NOT_STARTED"
    assert head_payload["cancellation_reason"] is None

    fco_task = _create(harness, FC_ROLL, FCO_ID, description="Coordinate the gate")
    assert fco_task.status == 201, fco_task.body
    assert fco_task.json()["festival_task"]["assignee"]["role"] == "FCO"

    rows = query(
        harness.database,
        "SELECT t.id, t.creator_id AS assigner_person_id, a.person_id AS assignee_person_id,"
        " t.description, a.work_status AS status FROM task t"
        " JOIN task_assignee a ON a.task_id = t.id WHERE t.task_type = 'FESTIVAL' ORDER BY t.id",
    )
    assert [dict(row) for row in rows] == [
        {
            "id": head_payload["id"],
            "assigner_person_id": FC_ID,
            "assignee_person_id": HEAD2_ID,
            "description": "Set up the main stage",
            "status": "NOT_STARTED",
        },
        {
            "id": fco_task.json()["festival_task"]["id"],
            "assigner_person_id": FC_ID,
            "assignee_person_id": FCO_ID,
            "description": "Coordinate the gate",
            "status": "NOT_STARTED",
        },
    ]

    history = query(
        harness.database,
        "SELECT task_id, field_name, old_value, new_value,"
        " actor_person_id, actor_role, actor_vertical_id"
        " FROM task_history ORDER BY id",
    )
    assert len(history) == 2
    for row in history:
        assert row["field_name"] == "TASK_CREATED"
        assert row["old_value"] is None
        assert row["new_value"] == "ACTIVE"
        assert (row["actor_person_id"], row["actor_role"]) == (FC_ID, "FC")
        assert row["actor_vertical_id"] is None

    notifications = query(
        harness.database,
        "SELECT event_type, recipient_person_id, task_id, task_history_id,"
        " delivery_state FROM notification ORDER BY recipient_person_id",
    )
    assert [
        (row["event_type"], row["recipient_person_id"], row["task_id"],
         row["delivery_state"])
        for row in notifications
    ] == [
        ("FESTIVAL_TASK_ASSIGNED", HEAD2_ID, head_payload["id"], "PENDING"),
        (
            "FESTIVAL_TASK_ASSIGNED",
            FCO_ID,
            fco_task.json()["festival_task"]["id"],
            "PENDING",
        ),
    ]
    assert count(harness.database, "task") == baseline_tasks + 2
    assert count(harness.database, "task_assignee") == 2


@pytest.mark.parametrize(
    "target",
    [3, 4, 1, FC_ID, FC2_ID, INACTIVE_HEAD_ID, 9999],
    ids=["ah", "volunteer", "admin", "self", "other-fc", "inactive", "unknown"],
)
def test_fc_cannot_assign_to_anyone_but_active_head_or_fco(
    tmp_path: Path, target: int
) -> None:
    harness = _harness(tmp_path)
    response = _create(harness, FC_ROLL, target)
    assert response.status == 422, response.body
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert count(harness.database, "task", "task_type = 'FESTIVAL'") == 0
    assert count(harness.database, "notification") == 0


@pytest.mark.parametrize(
    "roll", [HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL, ADMIN_ROLL, FCO_ROLL]
)
def test_only_fc_can_create_or_cancel(tmp_path: Path, roll: str) -> None:
    harness = _harness(tmp_path)
    created = _create(harness, FC_ROLL, HEAD2_ID)
    task_id = created.json()["festival_task"]["id"]

    assert _create(harness, roll, HEAD2_ID).status == 403
    assert _cancel(harness, roll, task_id).status == 403
    assert count(harness.database, "task", "task_type = 'FESTIVAL'") == 1


def test_assigned_by_me_returns_only_that_fc_tasks(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    first = _create(harness, FC_ROLL, HEAD2_ID).json()["festival_task"]["id"]
    second = _create(harness, FC_ROLL, FCO_ID).json()["festival_task"]["id"]
    other = _create(harness, FC2_ROLL, HEAD2_ID).json()["festival_task"]["id"]

    mine = harness.call(
        "GET", "/festival-tasks/assigned-by-me", headers=_headers(harness, FC_ROLL)
    )
    assert mine.status == 200, mine.body
    assert [item["id"] for item in mine.json()["festival_tasks"]] == [
        first,
        second,
    ]
    others = harness.call(
        "GET", "/festival-tasks/assigned-by-me", headers=_headers(harness, FC2_ROLL)
    )
    assert [item["id"] for item in others.json()["festival_tasks"]] == [other]

    for roll in (HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL, ADMIN_ROLL, FCO_ROLL):
        assert (
            harness.call(
                "GET",
                "/festival-tasks/assigned-by-me",
                headers=_headers(harness, roll),
            ).status
            == 403
        )


def test_assigned_to_me_is_assignee_scoped_and_keeps_cancelled(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    head_task = _create(harness, FC_ROLL, HEAD2_ID).json()["festival_task"]["id"]
    fco_task = _create(harness, FC_ROLL, FCO_ID).json()["festival_task"]["id"]
    assert _cancel(harness, FC_ROLL, head_task, reason="No longer needed").status == 200

    head_list = harness.call(
        "GET",
        "/festival-tasks/assigned-to-me",
        headers=_headers(harness, HEAD2_ROLL),
    )
    assert head_list.status == 200, head_list.body
    assert [
        (item["id"], item["status"]) for item in head_list.json()["festival_tasks"]
    ] == [(head_task, "CANCELLED")]

    fco_list = harness.call(
        "GET", "/festival-tasks/assigned-to-me", headers=_headers(harness, FCO_ROLL)
    )
    assert [item["id"] for item in fco_list.json()["festival_tasks"]] == [fco_task]

    # Another Head/FCO and every other role sees nothing or is refused.
    other_head = harness.call(
        "GET", "/festival-tasks/assigned-to-me", headers=_headers(harness, HEAD_ROLL)
    )
    assert other_head.json()["festival_tasks"] == []
    other_fco = harness.call(
        "GET", "/festival-tasks/assigned-to-me", headers=_headers(harness, FCO2_ROLL)
    )
    assert other_fco.json()["festival_tasks"] == []
    for roll in (FC_ROLL, AH_ROLL, VOLUNTEER_ROLL, ADMIN_ROLL):
        assert (
            harness.call(
                "GET",
                "/festival-tasks/assigned-to-me",
                headers=_headers(harness, roll),
            ).status
            == 403
        )


def test_assignee_advances_own_status_and_notifies_assigning_fc(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id = _create(harness, FC_ROLL, HEAD2_ID).json()["festival_task"]["id"]

    started = _status(harness, HEAD2_ROLL, task_id, "IN_PROGRESS")
    assert started.status == 200, started.body
    assert started.json()["festival_task"]["status"] == "IN_PROGRESS"
    completed = _status(harness, HEAD2_ROLL, task_id, "COMPLETED")
    assert completed.status == 200, completed.body
    assert completed.json()["festival_task"]["status"] == "COMPLETED"

    history = query(
        harness.database,
        "SELECT field_name, old_value, new_value, actor_person_id, actor_role"
        " FROM task_history WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    assert [
        (row["old_value"], row["new_value"], row["actor_person_id"],
         row["actor_role"])
        for row in history
    ] == [
        (None, "ACTIVE", FC_ID, "FC"),
        ("AWAITING", "ACCEPTED", HEAD2_ID, "Head"),
        ("NOT_STARTED", "IN_PROGRESS", HEAD2_ID, "Head"),
        ("IN_PROGRESS", "COMPLETED", HEAD2_ID, "Head"),
    ]

    notifications = query(
        harness.database,
        "SELECT event_type, recipient_person_id, task_id,"
        " task_history_id"
        " FROM notification WHERE recipient_person_id = ?"
        " AND event_type = 'FESTIVAL_TASK_STATUS_CHANGED' ORDER BY id",
        (FC_ID,),
    )
    assert len(notifications) == 2
    assert all(row["event_type"] == "FESTIVAL_TASK_STATUS_CHANGED" for row in notifications)
    assert all(row["task_id"] == task_id for row in notifications)
    assert [row["task_history_id"] for row in notifications] == [
        row["id"] for row in query(
            harness.database,
            "SELECT id FROM task_history WHERE task_id = ?"
            " AND new_value IN ('IN_PROGRESS', 'COMPLETED') ORDER BY id",
            (task_id,),
        )
    ]
    visible = harness.call(
        "GET", "/notifications", headers=_headers(harness, FC_ROLL)
    ).json()["notifications"]
    status_bodies = [
        item["body"] for item in visible
        if item["event_type"] == "FESTIVAL_TASK_STATUS_CHANGED"
    ]
    assert any("IN_PROGRESS" in body for body in status_bodies)
    assert any("COMPLETED" in body for body in status_bodies)


def test_fco_assignee_can_advance_own_status(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = _create(harness, FC_ROLL, FCO_ID).json()["festival_task"]["id"]
    response = _status(harness, FCO_ROLL, task_id, "IN_PROGRESS")
    assert response.status == 200, response.body


def test_status_is_assignee_only_and_transitions_are_validated(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id = _create(harness, FC_ROLL, HEAD2_ID).json()["festival_task"]["id"]

    assert _status(harness, HEAD_ROLL, task_id, "IN_PROGRESS").status == 403
    assert _status(harness, FCO_ROLL, task_id, "IN_PROGRESS").status == 403
    assert _status(harness, FC_ROLL, task_id, "IN_PROGRESS").status == 403
    assert _status(harness, HEAD2_ROLL, task_id, "COMPLETED").status == 409
    assert _status(harness, HEAD2_ROLL, task_id, "NOT_STARTED").status == 409
    assert _status(harness, HEAD2_ROLL, task_id, "CANCELLED").status == 409

    assert _status(harness, HEAD2_ROLL, task_id, "IN_PROGRESS").status == 200
    assert _status(harness, HEAD2_ROLL, task_id, "IN_PROGRESS").status == 409
    assert _status(harness, HEAD2_ROLL, task_id, "NOT_STARTED").status == 409


def test_festival_task_ownership_refusals_are_recorded(tmp_path: Path) -> None:
    """FR-AUT-06: service-level ownership refusals leave an audit row."""
    harness = _harness(tmp_path)
    task_id = _create(harness, FC_ROLL, HEAD2_ID).json()["festival_task"]["id"]

    assert _status(harness, HEAD_ROLL, task_id, "IN_PROGRESS").status == 403
    assert _cancel(harness, FC2_ROLL, task_id).status == 403

    rows = query(
        harness.database,
        "SELECT operation, subject_type, subject_id, reason"
        " FROM authorization_denial ORDER BY id",
    )
    assert [
        (row["operation"], row["subject_type"], row["subject_id"], row["reason"])
        for row in rows
    ] == [
        ("FESTIVAL_TASK_STATUS", "FESTIVAL_TASK", task_id, "NOT_ASSIGNEE"),
        ("FESTIVAL_TASK_CANCEL", "FESTIVAL_TASK", task_id, "NOT_ASSIGNER"),
    ]


def test_fc_cancels_unfinished_own_task_and_notifies_assignee(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id = _create(harness, FC_ROLL, HEAD2_ID).json()["festival_task"]["id"]

    cancelled = _cancel(
        harness, FC_ROLL, task_id, reason="Venue changed"
    )
    assert cancelled.status == 200, cancelled.body
    payload = cancelled.json()["festival_task"]
    assert payload["status"] == "CANCELLED"
    assert payload["cancellation_reason"] == "Venue changed"
    assert payload["cancelled_by_person_id"] == FC_ID
    assert payload["cancelled_at"] is not None

    row = _festival_task_row(harness, task_id)
    assert (row["status"], row["cancellation_reason"]) == (
        "CANCELLED",
        "Venue changed",
    )
    history = query(
        harness.database,
        "SELECT old_value, new_value, actor_person_id, reason"
        " FROM task_history WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    assert (history[-1]["old_value"], history[-1]["new_value"]) == (
        "ACTIVE",
        "CANCELLED",
    )
    assert (history[-1]["actor_person_id"], history[-1]["reason"]) == (
        FC_ID,
        "Venue changed",
    )
    notifications = query(
        harness.database,
        "SELECT event_type, recipient_person_id FROM notification"
        " WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    assert [
        (row["event_type"], row["recipient_person_id"]) for row in notifications
    ] == [
        ("FESTIVAL_TASK_ASSIGNED", HEAD2_ID),
        ("FESTIVAL_TASK_STATUS_CHANGED", HEAD2_ID),
    ]

    # The cancelled task remains visible but can no longer be updated.
    assert _status(harness, HEAD2_ROLL, task_id, "IN_PROGRESS").status == 409
    assert (
        harness.call(
            "GET",
            "/festival-tasks/assigned-to-me",
            headers=_headers(harness, HEAD2_ROLL),
        ).json()["festival_tasks"][0]["status"]
        == "CANCELLED"
    )
    # Cancellation is terminal even for the assigning FC.
    assert _cancel(harness, FC_ROLL, task_id).status == 409
    # Another FC cannot cancel it.
    assert _cancel(harness, FC2_ROLL, task_id).status == 403


def test_fc_cannot_cancel_completed_or_another_fc_task(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    task_id = _create(harness, FC_ROLL, HEAD2_ID).json()["festival_task"]["id"]
    assert _status(harness, HEAD2_ROLL, task_id, "IN_PROGRESS").status == 200
    assert _status(harness, HEAD2_ROLL, task_id, "COMPLETED").status == 200
    assert _cancel(harness, FC_ROLL, task_id).status == 409

    other_fc_task = _create(harness, FC2_ROLL, FCO_ID).json()["festival_task"]["id"]
    assert _cancel(harness, FC_ROLL, other_fc_task).status == 403
    assert _festival_task_row(harness, other_fc_task)["status"] == "NOT_STARTED"


def test_idempotent_retries_do_not_duplicate_rows_or_notifications(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    key = "festival-create-key-0001"
    first = _create(harness, FC_ROLL, HEAD2_ID, key=key)
    assert first.status == 201, first.body
    second = _create(harness, FC_ROLL, HEAD2_ID, key=key)
    assert second.status == first.status
    assert second.body == first.body
    assert count(harness.database, "task", "task_type = 'FESTIVAL'") == 1
    assert count(harness.database, "task_history") == 1
    assert count(harness.database, "notification") == 1

    task_id = first.json()["festival_task"]["id"]
    cancel_key = "festival-cancel-key-0001"
    assert _cancel(harness, FC_ROLL, task_id, key=cancel_key).status == 200
    assert _cancel(harness, FC_ROLL, task_id, key=cancel_key).status == 200
    assert count(harness.database, "task_history") == 2
    assert count(harness.database, "notification") == 2


def test_unknown_festival_task_is_not_found_and_status_refused(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    assert _status(harness, HEAD2_ROLL, 9999, "IN_PROGRESS").status == 404
    assert _cancel(harness, FC_ROLL, 9999).status == 404


def test_festival_task_routes_do_not_grant_vertical_task_access(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    vertical_task = make_task(harness.database, creator_id=3)
    assign(harness.database, vertical_task, 4, agreement="AWAITING")

    # The canonical task route still scopes unrelated vertical tasks.
    for roll in (FC_ROLL, FCO_ROLL):
        assert (
            harness.call(
                "GET", f"/tasks/{vertical_task}", headers=_headers(harness, roll)
            ).status
            == 404
        )
        assert (
            harness.call(
                "POST",
                f"/tasks/{vertical_task}/claims",
                headers=_headers(harness, roll),
            ).status
            == 403
        )
