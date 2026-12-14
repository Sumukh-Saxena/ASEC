"""Owner-approved CR1/CR2/CR4 task-creation rules (2026-12-13).

CR1 makes every cross-vertical task target active AHs of the responsible
vertical in EXPLICIT mode. CR2 keeps a Head's cross-vertical task live on
creation. CR4 lets a Head assign an internal task directly to an own-vertical
AH. These tests are written before the service change and pin both the allowed
paths and the server-side refusals.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from backend import approvals, review
from backend.db.connection import connect
from backend.notification_events import (
    EVENT_CROSS_VERTICAL_REQUEST,
    EVENT_HEAD_CROSS_VERTICAL_TASK,
    EVENT_TASK_ASSIGNED,
)
from tests.api_fixtures import add_person, seed_database, seed_team

AH_VERT2_ID = 12
INACTIVE_AH_VERT1_ID = 13
INACTIVE_AH_VERT2_ID = 14
FC_ID = 50
FCO_ID = 51


def _seed(path: Path) -> None:
    seed_database(path)
    seed_team(path)
    add_person(
        path,
        person_id=AH_VERT2_ID,
        name="AH Three",
        role="AH",
        roll_number="R-AH3",
        discord_id="100000000000000012",
        vertical_id=2,
    )
    add_person(
        path,
        person_id=INACTIVE_AH_VERT1_ID,
        name="Inactive AH",
        role="AH",
        roll_number="R-AHINACT",
        discord_id="100000000000000013",
        vertical_id=1,
        active=0,
    )
    add_person(
        path,
        person_id=INACTIVE_AH_VERT2_ID,
        name="Inactive AH Two",
        role="AH",
        roll_number="R-AHINACT2",
        discord_id="100000000000000014",
        vertical_id=2,
        active=0,
    )
    connection = connect(path)
    try:
        with connection:
            for person_id, role in ((FC_ID, "FC"), (FCO_ID, "FCO")):
                connection.execute(
                    "INSERT INTO person"
                    " (id, name, phone, role, active, roll_number)"
                    " VALUES (?, ?, ?, ?, 1, ?)",
                    (person_id, role, f"ph-{person_id}", role, f"R-{role}"),
                )
    finally:
        connection.close()


@pytest.fixture()
def database(tmp_path: Path) -> Path:
    path = tmp_path / "cr-tasks.db"
    _seed(path)
    return path


@pytest.fixture()
def connection(database: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(database)
    try:
        yield opened
    finally:
        opened.close()


def _create(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int = 3,
    source_vertical_id: int = 1,
    task_type: str = "INTERNAL",
    assignment_mode: str = "EXPLICIT",
    description: str = "Arrange the generator",
    assignee_person_ids: tuple[int, ...] = (4,),
    people_needed: int | None = None,
    people_needed_unlimited: bool = False,
    responsible_vertical_id: int | None = None,
    request_message: str | None = None,
) -> review.CreateTaskResult:
    return review.create_task(
        connection,
        actor_person_id=actor_person_id,
        source_vertical_id=source_vertical_id,
        task_type=task_type,
        assignment_mode=assignment_mode,
        description=description,
        assignee_person_ids=assignee_person_ids,
        people_needed=people_needed,
        people_needed_unlimited=people_needed_unlimited,
        responsible_vertical_id=responsible_vertical_id,
        request_message=request_message,
    )


def _task(connection: sqlite3.Connection, task_id: int) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM task WHERE id = ?", (task_id,)).fetchone()
    assert row is not None
    return row


def _assignment(
    connection: sqlite3.Connection, task_id: int, person_id: int
) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM task_assignee WHERE task_id = ? AND person_id = ?",
        (task_id, person_id),
    ).fetchone()
    assert row is not None
    return row


def _notifications(connection: sqlite3.Connection, task_id: int) -> list[tuple[str, int]]:
    rows = connection.execute(
        "SELECT event_type, recipient_person_id FROM notification"
        " WHERE (task_id = ? OR approval_request_id IN"
        " (SELECT id FROM approval_request WHERE task_id = ?))"
        " ORDER BY event_type, recipient_person_id",
        (task_id, task_id),
    ).fetchall()
    return [
        (str(row["event_type"]), int(row["recipient_person_id"])) for row in rows
    ]


# ---------------------------------------------------------------------------
# CR1 - cross-vertical creation targets active AHs and keeps the approval flow
# ---------------------------------------------------------------------------


def test_ah_cross_vertical_targets_active_ahs_and_opens_approval(
    connection: sqlite3.Connection,
) -> None:
    result = _create(
        connection,
        actor_person_id=3,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignee_person_ids=(AH_VERT2_ID,),
        request_message="Please approve",
    )

    assert result.approval_state == "PENDING"
    task = _task(connection, result.task_id)
    assert task["assignment_mode"] == "EXPLICIT"
    assert task["responsible_vertical_id"] == 2
    assignment = _assignment(connection, result.task_id, AH_VERT2_ID)
    assert assignment["agreement"] == "AWAITING"
    assert assignment["assigned_by_person_id"] == 3

    recipients = [
        int(row["person_id"])
        for row in connection.execute(
            "SELECT ar.person_id FROM approval_recipient AS ar"
            " JOIN approval_request AS r ON r.id = ar.request_id"
            " WHERE r.task_id = ? ORDER BY ar.person_id",
            (result.task_id,),
        )
    ]
    assert recipients == [8, AH_VERT2_ID]
    assert _notifications(connection, result.task_id) == [
        (EVENT_CROSS_VERTICAL_REQUEST, 8),
        (EVENT_CROSS_VERTICAL_REQUEST, AH_VERT2_ID),
    ]


def test_approving_a_cross_vertical_task_notifies_the_assigned_ahs(
    connection: sqlite3.Connection,
) -> None:
    result = _create(
        connection,
        actor_person_id=3,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignee_person_ids=(AH_VERT2_ID,),
    )
    request_id = int(
        connection.execute(
            "SELECT id FROM approval_request WHERE task_id = ?", (result.task_id,)
        ).fetchone()["id"]
    )

    decision = approvals.decide_request(
        connection,
        request_id,
        actor_person_id=8,
        decision="APPROVED",
    )

    assert decision.changed is True
    assert _task(connection, result.task_id)["approval_state"] == "APPROVED"
    assert (
        _assignment(connection, result.task_id, AH_VERT2_ID)["agreement"]
        == "AWAITING"
    )
    assert (EVENT_TASK_ASSIGNED, AH_VERT2_ID) in _notifications(
        connection, result.task_id
    )


def test_denying_a_cross_vertical_task_never_notifies_the_assigned_ahs(
    connection: sqlite3.Connection,
) -> None:
    result = _create(
        connection,
        actor_person_id=3,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignee_person_ids=(AH_VERT2_ID,),
    )
    request_id = int(
        connection.execute(
            "SELECT id FROM approval_request WHERE task_id = ?", (result.task_id,)
        ).fetchone()["id"]
    )

    approvals.decide_request(
        connection, request_id, actor_person_id=8, decision="DENIED"
    )

    assert _task(connection, result.task_id)["approval_state"] == "DENIED"
    assert EVENT_TASK_ASSIGNED not in {
        event for event, _recipient in _notifications(connection, result.task_id)
    }


@pytest.mark.parametrize(
    "assignee_person_id",
    [10, 4],  # Volunteer Three (responsible vertical) and Volunteer One (source)
)
def test_cross_vertical_rejects_volunteer_assignees(
    connection: sqlite3.Connection, assignee_person_id: int
) -> None:
    with pytest.raises(review.InvalidEditError) as caught:
        _create(
            connection,
            actor_person_id=3,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignee_person_ids=(assignee_person_id,),
        )
    assert str(caught.value) == "ASSIGNEE_NOT_ELIGIBLE"
    assert connection.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 0


def test_cross_vertical_rejects_open_mode(connection: sqlite3.Connection) -> None:
    with pytest.raises(review.InvalidEditError):
        _create(
            connection,
            actor_person_id=3,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignment_mode="OPEN",
            assignee_person_ids=(),
            people_needed=2,
        )


def test_cross_vertical_rejects_none_mode(connection: sqlite3.Connection) -> None:
    with pytest.raises(review.InvalidEditError):
        _create(
            connection,
            actor_person_id=3,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignment_mode="NONE",
            assignee_person_ids=(),
        )


def test_cross_vertical_rejects_an_ah_outside_the_responsible_vertical(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError) as caught:
        _create(
            connection,
            actor_person_id=3,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignee_person_ids=(9,),  # AH Two is in vertical 1.
        )
    assert str(caught.value) == "ASSIGNEE_NOT_ELIGIBLE"


def test_cross_vertical_rejects_an_inactive_ah(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError) as caught:
        _create(
            connection,
            actor_person_id=3,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignee_person_ids=(INACTIVE_AH_VERT2_ID,),
        )
    assert str(caught.value) == "ASSIGNEE_NOT_ELIGIBLE"


def test_cross_vertical_requires_at_least_one_assignee(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _create(
            connection,
            actor_person_id=3,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignee_person_ids=(),
        )


# ---------------------------------------------------------------------------
# CR2 - Head cross-vertical tasks stay live and notify the responsible Head
# ---------------------------------------------------------------------------


def test_head_cross_vertical_goes_live_and_notifies_head_and_assignees(
    connection: sqlite3.Connection,
) -> None:
    result = _create(
        connection,
        actor_person_id=2,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignee_person_ids=(AH_VERT2_ID,),
    )

    assert result.approval_state == "NOT_REQUIRED"
    task = _task(connection, result.task_id)
    assert task["approval_state"] == "NOT_REQUIRED"
    assert (
        connection.execute("SELECT COUNT(*) FROM approval_request").fetchone()[0] == 0
    )
    assignment = _assignment(connection, result.task_id, AH_VERT2_ID)
    assert assignment["agreement"] == "AWAITING"
    assert assignment["assigned_by_person_id"] == 2
    assert _notifications(connection, result.task_id) == [
        (EVENT_HEAD_CROSS_VERTICAL_TASK, 8),
        (EVENT_TASK_ASSIGNED, AH_VERT2_ID),
    ]


def test_head_cross_vertical_rejects_volunteer_assignees(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _create(
            connection,
            actor_person_id=2,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignee_person_ids=(10,),
        )


def test_head_cross_vertical_rejects_open_mode(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _create(
            connection,
            actor_person_id=2,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=2,
            assignment_mode="OPEN",
            assignee_person_ids=(),
            people_needed=1,
        )


def test_volunteer_still_cannot_create_any_task(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.ManualTaskAuthorizationError):
        _create(connection, actor_person_id=4, assignee_person_ids=(4,))


# ---------------------------------------------------------------------------
# CR4 - a Head assigns an internal task to own-vertical AHs
# ---------------------------------------------------------------------------


def test_head_internal_assigns_ah_awaiting_with_notification(
    connection: sqlite3.Connection,
) -> None:
    result = _create(
        connection,
        actor_person_id=2,
        source_vertical_id=1,
        assignee_person_ids=(9,),
    )

    assert result.approval_state == "NOT_REQUIRED"
    assignment = _assignment(connection, result.task_id, 9)
    assert assignment["agreement"] == "AWAITING"
    assert assignment["assigned_by_person_id"] == 2
    assert _notifications(connection, result.task_id) == [(EVENT_TASK_ASSIGNED, 9)]
    history = connection.execute(
        "SELECT reason FROM task_history WHERE task_id = ? ORDER BY id",
        (result.task_id,),
    ).fetchall()
    assert [str(row["reason"]) for row in history] == ["MANUAL_CREATED"]


def test_head_internal_rejects_an_ah_from_another_vertical(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError) as caught:
        _create(
            connection,
            actor_person_id=2,
            source_vertical_id=1,
            assignee_person_ids=(AH_VERT2_ID,),
        )
    assert str(caught.value) == "ASSIGNEE_NOT_ELIGIBLE"


def test_head_internal_rejects_an_inactive_ah(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _create(
            connection,
            actor_person_id=2,
            source_vertical_id=1,
            assignee_person_ids=(INACTIVE_AH_VERT1_ID,),
        )


@pytest.mark.parametrize("person_id", [FC_ID, FCO_ID])
def test_head_cannot_assign_fc_or_fco(
    connection: sqlite3.Connection, person_id: int
) -> None:
    with pytest.raises(review.InvalidEditError):
        _create(
            connection,
            actor_person_id=2,
            source_vertical_id=1,
            assignee_person_ids=(person_id,),
        )


def test_head_internal_volunteer_assignment_is_unchanged(
    connection: sqlite3.Connection,
) -> None:
    result = _create(
        connection,
        actor_person_id=2,
        source_vertical_id=1,
        assignee_person_ids=(4,),
    )

    assert result.approval_state == "NOT_REQUIRED"
    assert _assignment(connection, result.task_id, 4)["agreement"] == "AWAITING"


def test_ah_internal_ah_assignment_is_still_refused(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _create(
            connection,
            actor_person_id=3,
            source_vertical_id=1,
            assignee_person_ids=(9,),
        )


def test_ah_internal_volunteer_assignment_is_unchanged(
    connection: sqlite3.Connection,
) -> None:
    result = _create(
        connection,
        actor_person_id=3,
        source_vertical_id=1,
        assignee_person_ids=(4,),
    )

    assert result.approval_state == "NOT_REQUIRED"
    assert _assignment(connection, result.task_id, 4)["agreement"] == "AWAITING"
