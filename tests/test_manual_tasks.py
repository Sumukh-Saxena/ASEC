"""Manual task creation (owner decision 2026-12-04).

An AH or Head may create a task directly, with the same task rows, approval
flow and notifications as accepting a proposal. These tests pin the schema
rebuild (0027), the shared materializer's parity with ``accept_proposal``, the
authorization and validation gates, and the places a task is expected to
appear. They are written before the implementation on purpose.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from backend import approvals, export, review, tasks
from backend.db.connection import connect
from backend.db.migrations import MIGRATIONS_DIR, apply_migrations
from backend.notification_events import (
    EVENT_ASSIGNEE_ACCEPTED,
    EVENT_ASSIGNEE_DENIED,
    EVENT_CROSS_VERTICAL_DECISION,
    EVENT_CROSS_VERTICAL_REQUEST,
    EVENT_HEAD_CROSS_VERTICAL_TASK,
    EVENT_OPEN_TASK_AVAILABLE,
    EVENT_TASK_ASSIGNED,
    EVENT_WORK_COMPLETED,
)
from tests.api_fixtures import (
    add_person,
    make_proposal,
    seed_database,
    seed_team,
    seed_world,
)

AH_VERT2_ID = 12

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def database(tmp_path: Path) -> Path:
    path = tmp_path / "manual.db"
    seed_database(path)
    seed_world(path)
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
    return path


@pytest.fixture()
def connection(database: Path) -> Iterator[sqlite3.Connection]:
    opened = connect(database)
    try:
        yield opened
    finally:
        opened.close()


def _manual(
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
    affected_vertical_ids: tuple[int, ...] = (),
    attributes: tuple[tuple[str, str | None], ...] = (),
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
        affected_vertical_ids=affected_vertical_ids,
        attributes=attributes,
        request_message=request_message,
    )


def _database_path(connection: sqlite3.Connection) -> Path:
    row = connection.execute("PRAGMA database_list").fetchone()
    assert row is not None
    return Path(str(row["file"]))


def _accepted(
    connection: sqlite3.Connection,
    *,
    sender_person_id: int = 3,
    assignment_mode: str = "EXPLICIT",
    task_type: str = "INTERNAL",
    responsible_vertical_id: int | None = None,
    assignees: tuple[tuple[str, str, int | None, str | None], ...] = (
        ("Volunteer One", "RESOLVED", 4, "NAME_MATCH"),
    ),
    people_needed: int | None = None,
    people_needed_unlimited: int = 0,
) -> int:
    proposal_id = make_proposal(
        _database_path(connection),
        sender_person_id=sender_person_id,
        assignment_mode=assignment_mode,
        task_type=task_type,
        responsible_vertical_id=responsible_vertical_id,
        people_needed=people_needed,
        people_needed_unlimited=people_needed_unlimited,
        assignees=()
        if assignment_mode == "OPEN"
        else assignees,
    )
    result = review.accept_proposal(
        connection,
        proposal_id,
        actor_person_id=sender_person_id,
        expected_revision_number=0,
    )
    return result.entity_id


def _notification_set(
    connection: sqlite3.Connection, task_id: int
) -> list[tuple[str, str]]:
    rows = connection.execute(
        "SELECT n.event_type, p.role FROM notification AS n"
        " JOIN person AS p ON p.id = n.recipient_person_id"
        " WHERE (n.task_id = ? OR n.approval_request_id IN"
        " (SELECT id FROM approval_request WHERE task_id = ?))"
        " ORDER BY n.event_type, p.role",
        (task_id, task_id),
    ).fetchall()
    return [(str(row["event_type"]), str(row["role"])) for row in rows]


def _creator_events(
    connection: sqlite3.Connection, task_id: int, creator_id: int
) -> list[str]:
    rows = connection.execute(
        "SELECT event_type FROM notification WHERE recipient_person_id = ?"
        " AND (task_id = ? OR approval_request_id IN"
        " (SELECT id FROM approval_request WHERE task_id = ?))"
        " ORDER BY id",
        (creator_id, task_id, task_id),
    ).fetchall()
    return [str(row["event_type"]) for row in rows]


def _task_rows(connection: sqlite3.Connection) -> int:
    return int(connection.execute("SELECT COUNT(*) AS n FROM task").fetchone()["n"])


def _denials(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute(
        "SELECT * FROM authorization_denial ORDER BY id"
    ).fetchall()


# ---------------------------------------------------------------------------
# 1. Migration 0027 rebuilds task without losing a row or a child
# ---------------------------------------------------------------------------


def _staged_directory(tmp_path: Path, limit: int) -> Path:
    directory = tmp_path / f"migrations-{limit}"
    directory.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if int(path.name[:4]) <= limit:
            (directory / path.name).write_bytes(path.read_bytes())
    return directory


def _versions(connection: sqlite3.Connection) -> list[int]:
    rows = connection.execute(
        "SELECT version FROM schema_migrations ORDER BY version"
    ).fetchall()
    return [int(row["version"]) for row in rows]


def _seed_pre_027(connection: sqlite3.Connection) -> None:
    connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Logistics')")
    connection.execute("INSERT INTO vertical (id, name) VALUES (2, 'Decor')")
    connection.execute(
        "INSERT INTO person (id, name, phone, role, active, roll_number)"
        " VALUES (1, 'Head One', 'ph-1', 'Head', 1, 'R-1')"
    )
    connection.execute(
        "INSERT INTO person (id, name, phone, role, active, roll_number)"
        " VALUES (2, 'Volunteer One', 'ph-2', 'Volunteer', 1, 'R-2')"
    )
    connection.execute(
        "INSERT INTO person_vertical (person_id, vertical_id) VALUES (1, 1)"
    )
    connection.execute(
        "INSERT INTO person_vertical (person_id, vertical_id) VALUES (2, 1)"
    )
    connection.execute(
        "INSERT INTO source_group (id, discord_channel_id, vertical_id)"
        " VALUES (1, 'chan-1', 1)"
    )
    connection.execute(
        "INSERT INTO source_message (id, source, source_message_id, group_id,"
        " sender_person_id, received_at, content)"
        " VALUES (1, 'discord', 'm-1', 1, 1, '2026-11-01T10:00:00+00:00',"
        " 'source line')"
    )
    connection.execute(
        "INSERT INTO bucket (id, group_id) VALUES (1, 1)"
    )
    connection.execute(
        "INSERT INTO bucket_message (bucket_id, message_id, group_id)"
        " VALUES (1, 1, 1)"
    )
    connection.execute(
        "INSERT INTO processing_attempt (id, stage, bucket_id, started_at,"
        " outcome) VALUES (1, 'proposal_generation', 1,"
        " '2026-11-01T10:00:00+00:00', 'SUCCEEDED')"
    )
    connection.execute(
        "INSERT INTO proposal (id, attempt_id, bucket_id, primary_message_id,"
        " ptype, description, assignment_mode, people_needed,"
        " people_needed_unlimited, task_type, source_vertical_id,"
        " structurally_valid, generated_at, model_id, model_version,"
        " prompt_version, review_state)"
        " VALUES (1, 1, 1, 1, 'TASK', 'Arrange the generator', 'EXPLICIT',"
        " NULL, 0, 'INTERNAL', 1, 1, '2026-11-01T10:00:00+00:00', 'model-p',"
        " '1.0.0', 'prompt-1', 'ACCEPTED')"
    )
    connection.execute(
        "INSERT INTO task (id, proposal_id, task_type, source_vertical_id,"
        " responsible_vertical_id, creator_id, description, assignment_mode,"
        " people_needed, people_needed_unlimited, created_at)"
        " VALUES (1, 1, 'INTERNAL', 1, 1, 1, 'Arrange the generator',"
        " 'EXPLICIT', NULL, 0, '2026-11-01T10:01:00+00:00')"
    )
    connection.execute(
        "INSERT INTO task_assignee (id, task_id, person_id, agreement, agreed_at,"
        " work_status, cancelled, added_at)"
        " VALUES (1, 1, 2, 'ACCEPTED', '2026-11-01T10:02:00+00:00',"
        " 'NOT_STARTED', 0, '2026-11-01T10:01:00+00:00')"
    )
    connection.execute(
        "INSERT INTO task_history (id, task_id, field_name, old_value,"
        " new_value, changed_at, actor_person_id, actor_role, actor_vertical_id,"
        " reason) VALUES (1, 1, 'TASK_CREATED', NULL, 'ACTIVE',"
        " '2026-11-01T10:01:00+00:00', 1, 'Head', 1, 'PROPOSAL_ACCEPTED')"
    )
    connection.execute(
        "INSERT INTO task_attribute (task_id, attr_key, attr_value)"
        " VALUES (1, 'venue', 'Hall A')"
    )
    connection.execute(
        "INSERT INTO task_affected_vertical (task_id, vertical_id)"
        " VALUES (1, 1)"
    )
    connection.execute(
        "INSERT INTO approval_request (id, task_id, requested_by,"
        " request_message, created_at)"
        " VALUES (1, 1, 1, 'Please approve', '2026-11-01T10:01:00+00:00')"
    )
    connection.execute(
        "INSERT INTO notification (id, event_type, recipient_person_id,"
        " dedupe_key, task_id, delivery_state, created_at)"
        " VALUES (1, 'TASK_ASSIGNED', 2, 'TASK_ASSIGNED:1:2', 1, 'PENDING',"
        " '2026-11-01T10:01:00+00:00')"
    )


def test_0027_preserves_every_task_and_child_and_enforces_the_new_checks(
    tmp_path: Path,
) -> None:
    staged = _staged_directory(tmp_path, 26)
    connection = connect(tmp_path / "before.db")
    try:
        assert apply_migrations(connection, staged) == list(range(1, 27))
        _seed_pre_027(connection)
        before = {
            table: [
                dict(row)
                for row in connection.execute(f"SELECT * FROM {table} ORDER BY 1")
            ]
            for table in (
                "task",
                "task_assignee",
                "task_history",
                "task_attribute",
                "task_affected_vertical",
                "approval_request",
                "notification",
            )
        }

        assert apply_migrations(connection, _staged_directory(tmp_path, 29)) == [
            27,
            28,
            29,
        ]
        assert _versions(connection) == list(range(1, 30))

        after = {
            table: [
                dict(row)
                for row in connection.execute(f"SELECT * FROM {table} ORDER BY 1")
            ]
            for table in before
        }
        assert after["task"] == [
            {**before["task"][0], "origin": "PROPOSAL"}
        ]
        for table in (
            "task_assignee",
            "task_history",
            "task_attribute",
            "task_affected_vertical",
            "approval_request",
            "notification",
        ):
            assert after[table] == before[table]

        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchall()[0][0] == "ok"

        # The original UNIQUE proposal id is still enforced.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO task (id, proposal_id, task_type, source_vertical_id,"
                " responsible_vertical_id, creator_id, description,"
                " assignment_mode, created_at)"
                " VALUES (2, 1, 'INTERNAL', 1, 1, 1, 'duplicate', 'EXPLICIT',"
                " '2026-11-01T10:01:00+00:00')"
            )

        # Two manual tasks with no proposal are allowed.
        for task_id in (3, 4):
            connection.execute(
                "INSERT INTO task (id, proposal_id, origin, task_type,"
                " source_vertical_id, responsible_vertical_id, creator_id,"
                " description, assignment_mode, created_at)"
                " VALUES (?, NULL, 'MANUAL', 'INTERNAL', 1, 1, 1, 'manual',"
                " 'EXPLICIT', '2026-11-01T10:01:00+00:00')",
                (task_id,),
            )

        # The origin/proposal tie and the vocabulary are enforced.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO task (id, proposal_id, origin, task_type,"
                " source_vertical_id, responsible_vertical_id, creator_id,"
                " description, assignment_mode, created_at)"
                " VALUES (5, 1, 'MANUAL', 'INTERNAL', 1, 1, 1, 'bad tie',"
                " 'EXPLICIT', '2026-11-01T10:01:00+00:00')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO task (id, proposal_id, origin, task_type,"
                " source_vertical_id, responsible_vertical_id, creator_id,"
                " description, assignment_mode, created_at)"
                " VALUES (6, NULL, 'PROPOSAL', 'INTERNAL', 1, 1, 1, 'bad tie',"
                " 'EXPLICIT', '2026-11-01T10:01:00+00:00')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO task (id, proposal_id, origin, task_type,"
                " source_vertical_id, responsible_vertical_id, creator_id,"
                " description, assignment_mode, created_at)"
                " VALUES (7, NULL, 'OTHER', 'INTERNAL', 1, 1, 1, 'bad origin',"
                " 'EXPLICIT', '2026-11-01T10:01:00+00:00')"
            )

        # The pre-existing CHECKs survived the rebuild.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO task (id, proposal_id, origin, task_type,"
                " source_vertical_id, responsible_vertical_id, creator_id,"
                " description, assignment_mode, created_at)"
                " VALUES (8, NULL, 'MANUAL', 'INTERNAL', 1, 2, 1, 'bad vertical',"
                " 'EXPLICIT', '2026-11-01T10:01:00+00:00')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO task (id, proposal_id, origin, task_type,"
                " source_vertical_id, responsible_vertical_id, creator_id,"
                " description, assignment_mode, created_at)"
                " VALUES (9, NULL, 'MANUAL', 'INTERNAL', 1, 1, 1, '   ',"
                " 'EXPLICIT', '2026-11-01T10:01:00+00:00')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO task (id, proposal_id, origin, task_type,"
                " source_vertical_id, responsible_vertical_id, creator_id,"
                " description, assignment_mode, people_needed,"
                " people_needed_unlimited, created_at)"
                " VALUES (10, NULL, 'MANUAL', 'INTERNAL', 1, 1, 1, 'open bad',"
                " 'OPEN', 2, 1, '2026-11-01T10:01:00+00:00')"
            )
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# 2. Notification parity with an accepted proposal
# ---------------------------------------------------------------------------


def test_internal_explicit_manual_and_accepted_notifications_are_identical(
    connection: sqlite3.Connection,
) -> None:
    accepted_task = _accepted(connection)
    manual = _manual(connection)

    assert manual.approval_state == "NOT_REQUIRED"
    assert _notification_set(connection, manual.task_id) == _notification_set(
        connection, accepted_task
    )
    assert "TASK_ASSIGNED" in {
        event for event, _role in _notification_set(connection, manual.task_id)
    }


def test_internal_open_manual_and_accepted_notifications_are_identical(
    connection: sqlite3.Connection,
) -> None:
    accepted_task = _accepted(
        connection, assignment_mode="OPEN", people_needed=2
    )
    manual = _manual(
        connection,
        assignment_mode="OPEN",
        assignee_person_ids=(),
        people_needed=2,
    )

    assert _notification_set(connection, manual.task_id) == _notification_set(
        connection, accepted_task
    )
    assert EVENT_OPEN_TASK_AVAILABLE in {
        event for event, _role in _notification_set(connection, manual.task_id)
    }


def test_ah_cross_vertical_notifications_match_before_and_after_approval(
    connection: sqlite3.Connection,
) -> None:
    accepted_task = _accepted(
        connection,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignees=(("AH Three", "RESOLVED", AH_VERT2_ID, "NAME_MATCH"),),
    )
    manual = _manual(
        connection,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignee_person_ids=(AH_VERT2_ID,),
    )

    assert manual.approval_state == "PENDING"
    assert _notification_set(connection, manual.task_id) == _notification_set(
        connection, accepted_task
    )
    assert EVENT_CROSS_VERTICAL_REQUEST in {
        event for event, _role in _notification_set(connection, manual.task_id)
    }
    assert EVENT_TASK_ASSIGNED not in {
        event for event, _role in _notification_set(connection, manual.task_id)
    }

    for task_id in (accepted_task, manual.task_id):
        request = connection.execute(
            "SELECT id FROM approval_request WHERE task_id = ?", (task_id,)
        ).fetchone()
        assert request is not None
        approvals.decide_request(
            connection,
            int(request["id"]),
            actor_person_id=8,
            decision="APPROVED",
        )

    assert _notification_set(connection, manual.task_id) == _notification_set(
        connection, accepted_task
    )
    assert EVENT_TASK_ASSIGNED in {
        event for event, _role in _notification_set(connection, manual.task_id)
    }


def test_head_cross_vertical_notifications_match_the_accepted_path(
    connection: sqlite3.Connection,
) -> None:
    accepted_task = _accepted(
        connection,
        sender_person_id=2,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignees=(("AH Three", "RESOLVED", AH_VERT2_ID, "NAME_MATCH"),),
    )
    manual = _manual(
        connection,
        actor_person_id=2,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignee_person_ids=(AH_VERT2_ID,),
    )

    assert manual.approval_state == "NOT_REQUIRED"
    assert _notification_set(connection, manual.task_id) == _notification_set(
        connection, accepted_task
    )
    assert EVENT_HEAD_CROSS_VERTICAL_TASK in {
        event for event, _role in _notification_set(connection, manual.task_id)
    }


# ---------------------------------------------------------------------------
# 3. The creator receives the same later notifications
# ---------------------------------------------------------------------------


def test_the_creator_hears_the_same_follow_ups_on_both_paths(
    connection: sqlite3.Connection,
) -> None:
    accepted_task = _accepted(connection)
    manual = _manual(connection)

    for task_id in (accepted_task, manual.task_id):
        tasks.set_agreement(connection, task_id, 4, 4, "ACCEPTED")
        tasks.update_work_status(connection, task_id, 4, "IN_PROGRESS")
        tasks.update_work_status(connection, task_id, 4, "COMPLETED")
        tasks.edit_task(
            connection,
            task_id,
            3,
            1,
            tasks.TaskEdit(description="Arrange the generator and fuel"),
        )
        # The edit bumped the version to 2.
        tasks.reassign_task(
            connection, task_id, 3, 2, add=(7,), remove=()
        )
        tasks.cancel_task(connection, task_id, 3, "No longer needed")

    assert _creator_events(connection, manual.task_id, 3) == _creator_events(
        connection, accepted_task, 3
    )
    assert EVENT_ASSIGNEE_ACCEPTED in _creator_events(
        connection, manual.task_id, 3
    )
    assert EVENT_WORK_COMPLETED in _creator_events(connection, manual.task_id, 3)

    # Denial is a separate lifecycle because an accepted row cannot be denied.
    accepted_deny = _accepted(connection)
    manual_deny = _manual(connection)
    for task_id in (accepted_deny, manual_deny.task_id):
        tasks.set_agreement(connection, task_id, 4, 4, "DENIED")
    assert _creator_events(connection, manual_deny.task_id, 3) == _creator_events(
        connection, accepted_deny, 3
    )
    assert EVENT_ASSIGNEE_DENIED in _creator_events(
        connection, manual_deny.task_id, 3
    )


def test_the_creator_hears_the_same_approval_decision(
    connection: sqlite3.Connection,
) -> None:
    accepted_task = _accepted(
        connection,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignees=(("AH Three", "RESOLVED", AH_VERT2_ID, "NAME_MATCH"),),
    )
    manual = _manual(
        connection,
        task_type="CROSS_VERTICAL",
        responsible_vertical_id=2,
        assignee_person_ids=(AH_VERT2_ID,),
    )
    for task_id in (accepted_task, manual.task_id):
        request = connection.execute(
            "SELECT id FROM approval_request WHERE task_id = ?", (task_id,)
        ).fetchone()
        assert request is not None
        approvals.decide_request(
            connection,
            int(request["id"]),
            actor_person_id=8,
            decision="APPROVED",
        )
    assert _creator_events(connection, manual.task_id, 3) == _creator_events(
        connection, accepted_task, 3
    )
    assert EVENT_CROSS_VERTICAL_DECISION in _creator_events(
        connection, manual.task_id, 3
    )


# ---------------------------------------------------------------------------
# 4. Authorization refusals are recorded and write nothing
# ---------------------------------------------------------------------------


def test_a_volunteer_is_refused_and_the_refusal_is_recorded(
    connection: sqlite3.Connection,
) -> None:
    before = _task_rows(connection)
    with pytest.raises(review.ManualTaskAuthorizationError) as caught:
        _manual(connection, actor_person_id=4)
    assert caught.value.reason == "NOT_ROLE"
    assert _task_rows(connection) == before
    denials = _denials(connection)
    assert len(denials) == 1
    assert denials[0]["reason"] == "NOT_ROLE"
    assert denials[0]["operation"] == review.OPERATION_TASK_CREATE


@pytest.mark.parametrize(
    ("actor_person_id", "source_vertical_id"),
    [(3, 2), (2, 2)],
)
def test_an_ah_or_head_cannot_create_in_a_vertical_they_do_not_belong_to(
    connection: sqlite3.Connection, actor_person_id: int, source_vertical_id: int
) -> None:
    before = _task_rows(connection)
    with pytest.raises(review.ManualTaskAuthorizationError) as caught:
        _manual(
            connection,
            actor_person_id=actor_person_id,
            source_vertical_id=source_vertical_id,
        )
    assert caught.value.reason == "NOT_VERTICAL"
    assert _task_rows(connection) == before
    denials = _denials(connection)
    assert len(denials) == 1
    assert denials[0]["reason"] == "NOT_VERTICAL"


def test_an_inactive_actor_is_refused_and_the_refusal_is_recorded(
    connection: sqlite3.Connection,
) -> None:
    before = _task_rows(connection)
    with pytest.raises(review.ManualTaskAuthorizationError) as caught:
        _manual(connection, actor_person_id=5)
    assert caught.value.reason == "INACTIVE"
    assert _task_rows(connection) == before
    denials = _denials(connection)
    assert len(denials) == 1
    assert denials[0]["reason"] == "INACTIVE"


# ---------------------------------------------------------------------------
# 5. Validation mirrors the acceptance gates
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("description", ["", "   "])
def test_a_blank_description_is_invalid(
    connection: sqlite3.Connection, description: str
) -> None:
    with pytest.raises(review.InvalidEditError):
        _manual(connection, description=description)


def test_an_explicit_task_needs_at_least_one_assignee(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _manual(connection, assignee_person_ids=())


def test_duplicate_assignees_are_rejected(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _manual(connection, assignee_person_ids=(4, 4))


def test_an_inactive_assignee_is_rejected(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _manual(connection, assignee_person_ids=(5,))


@pytest.mark.parametrize("role,person_id", [("FC", 50), ("FCO", 51)])
def test_fc_and_fco_are_not_manual_task_assignees(
    connection: sqlite3.Connection, role: str, person_id: int
) -> None:
    connection.execute(
        "INSERT INTO person (id, name, phone, role, active, roll_number)"
        " VALUES (?, ?, ?, ?, 1, ?)",
        (person_id, role, f"ph-{role}", role, f"R-{role}"),
    )

    with pytest.raises(review.InvalidEditError) as excinfo:
        _manual(connection, assignee_person_ids=(person_id,))

    assert str(excinfo.value) == "ASSIGNEE_NOT_ELIGIBLE"
    assert connection.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 0


def test_an_assignee_outside_the_pool_vertical_is_rejected(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _manual(connection, assignee_person_ids=(10,))


@pytest.mark.parametrize(
    ("people_needed", "unlimited"),
    [(None, False), (3, True), (0, False), (-1, False)],
)
def test_an_open_task_needs_exactly_one_capacity_encoding(
    connection: sqlite3.Connection,
    people_needed: int | None,
    unlimited: bool,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _manual(
            connection,
            assignment_mode="OPEN",
            assignee_person_ids=(),
            people_needed=people_needed,
            people_needed_unlimited=unlimited,
        )


def test_an_open_task_with_assignees_is_rejected(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _manual(
            connection,
            assignment_mode="OPEN",
            assignee_person_ids=(4,),
            people_needed=2,
        )


def test_a_cross_vertical_task_needs_a_different_responsible_vertical(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(review.InvalidEditError):
        _manual(
            connection,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=None,
        )
    with pytest.raises(review.InvalidEditError):
        _manual(
            connection,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=1,
        )


def test_an_ah_cross_vertical_task_without_approvers_is_blocked(
    connection: sqlite3.Connection,
) -> None:
    connection.execute("INSERT INTO vertical (id, name) VALUES (3, 'Empty')")
    connection.execute(
        "INSERT INTO person (id, name, phone, role, active, roll_number)"
        " VALUES (13, 'Solo AH', 'ph-13', 'AH', 1, 'R-SOLO')"
    )
    connection.execute(
        "INSERT INTO person_vertical (person_id, vertical_id)"
        " VALUES (13, 1), (13, 3)"
    )
    with pytest.raises(review.AcceptanceBlockedError) as caught:
        _manual(
            connection,
            actor_person_id=13,
            task_type="CROSS_VERTICAL",
            responsible_vertical_id=3,
            assignee_person_ids=(13,),
        )
    assert caught.value.code == "NO_APPROVAL_RECIPIENTS"


# ---------------------------------------------------------------------------
# 6. A manual task appears where a proposal-born task appears
# ---------------------------------------------------------------------------


def test_a_manual_task_is_visible_to_each_role_and_in_the_export(
    connection: sqlite3.Connection, tmp_path: Path, database: Path
) -> None:
    manual = _manual(
        connection,
        assignee_person_ids=(4,),
        affected_vertical_ids=(2,),
        attributes=(("venue", "Hall A"),),
    )

    for viewer in (1, 2, 3, 4):
        visible = tasks.visible_tasks(connection, viewer_person_id=viewer)
        assert manual.task_id in {task.id for task in visible}

    summary = tasks.get_task_summary(
        connection, manual.task_id, viewer_person_id=3
    )
    assert summary.description == "Arrange the generator"
    assert summary.creator_id == 3

    destination = tmp_path / "export"
    export.export_database(
        database,
        destination=destination,
        masked=True,
        exported_at="2026-12-05T00:00:00+00:00",
    )
    exported = [
        json.loads(line)
        for line in (destination / "tasks.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    row = next(item for item in exported if item["id"] == manual.task_id)
    assert row["origin"] == "MANUAL"
    assert row["proposal_id"] is None


# ---------------------------------------------------------------------------
# 7/8. Claims, agreement and status parity on an OPEN manual task
# ---------------------------------------------------------------------------


def test_claims_capacity_and_status_behave_like_an_accepted_open_task(
    connection: sqlite3.Connection,
) -> None:
    accepted_task = _accepted(
        connection, assignment_mode="OPEN", people_needed=1
    )
    manual = _manual(
        connection,
        assignment_mode="OPEN",
        assignee_person_ids=(),
        people_needed=1,
    )

    for task_id in (accepted_task, manual.task_id):
        tasks.claim_open_task(connection, task_id, 4)
        with pytest.raises(tasks.TaskCapacityError):
            tasks.claim_open_task(connection, task_id, 7)
        tasks.update_work_status(connection, task_id, 4, "IN_PROGRESS")
        tasks.update_work_status(connection, task_id, 4, "COMPLETED")

    assert _creator_events(connection, manual.task_id, 3) == _creator_events(
        connection, accepted_task, 3
    )


def test_a_manual_task_has_origin_manual_and_no_proposal(
    connection: sqlite3.Connection,
) -> None:
    manual = _manual(connection)
    row = connection.execute(
        "SELECT proposal_id, origin FROM task WHERE id = ?", (manual.task_id,)
    ).fetchone()
    assert row is not None
    assert row["proposal_id"] is None
    assert row["origin"] == "MANUAL"
    history = connection.execute(
        "SELECT reason FROM task_history WHERE task_id = ?"
        " AND field_name = 'TASK_CREATED'",
        (manual.task_id,),
    ).fetchone()
    assert history is not None
    assert history["reason"] == "MANUAL_CREATED"

# ---------------------------------------------------------------------------
# Feature 1 � "Assigned by" (owner decision 2026-12-11)
# ---------------------------------------------------------------------------


def test_the_manual_creator_is_recorded_as_the_assigner(
    connection: sqlite3.Connection,
) -> None:
    manual = _manual(connection, actor_person_id=3, assignee_person_ids=(4,))

    row = connection.execute(
        "SELECT assigned_by_person_id FROM task_assignee"
        " WHERE task_id = ? AND person_id = 4",
        (manual.task_id,),
    ).fetchone()
    assert row is not None
    assert int(row["assigned_by_person_id"]) == 3

    summary = tasks.get_task_summary(
        connection, manual.task_id, viewer_person_id=4
    )
    assert summary.my_assignment is not None
    assigned_by = summary.my_assignment.assigned_by
    assert assigned_by is not None
    assert assigned_by.person_id == 3
    assert assigned_by.name == "AH One"
    assert assigned_by.role == "AH"


def test_an_approver_is_not_recorded_as_the_assigner(
    connection: sqlite3.Connection, database: Path
) -> None:
    """The Admin accepting an AH's proposal did not pick the assignee."""
    proposal_id = make_proposal(
        database,
        sender_person_id=3,
        assignment_mode="EXPLICIT",
        assignees=(("Volunteer One", "RESOLVED", 4, "NAME_MATCH"),),
    )
    result = review.accept_proposal(
        connection,
        proposal_id,
        actor_person_id=1,
        expected_revision_number=0,
    )

    row = connection.execute(
        "SELECT assigned_by_person_id FROM task_assignee"
        " WHERE task_id = ? AND person_id = 4",
        (result.entity_id,),
    ).fetchone()
    assert row is not None
    assert int(row["assigned_by_person_id"]) == 3


def test_reassign_records_the_acting_owner_as_the_assigner(
    connection: sqlite3.Connection,
) -> None:
    manual = _manual(connection, actor_person_id=3, assignee_person_ids=(4,))

    tasks.reassign_task(
        connection, manual.task_id, 3, expected_version=1, add=(7,)
    )

    rows = {
        int(row["person_id"]): int(row["assigned_by_person_id"])
        for row in connection.execute(
            "SELECT person_id, assigned_by_person_id FROM task_assignee"
            " WHERE task_id = ? AND cancelled = 0",
            (manual.task_id,),
        )
    }
    assert rows == {4: 3, 7: 3}