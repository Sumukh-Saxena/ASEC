"""0030 adds ``task_assignee.assigned_by_person_id`` and backfills it.

Feature 1 (FR-TSK-01/03/16): the assignee must be able to see who put them on
an explicit task. The column is nullable on purpose: an OPEN claim has no
assigner. The backfill reads only real ``assignee`` history; when no history
names an actor the row stays NULL, because the task creator is not necessarily
the person who picked the assignee (owner decision 2026-12-11).

Synthetic rows only; every name, phone and roll value is obviously fake.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.migrations import MIGRATIONS_DIR, apply_migrations
from tests.api_fixtures import WORLD_AT, assign, make_task

_PRE_ASSIGNER = 29


def _staged_directory(tmp_path: Path, limit: int) -> Path:
    directory = tmp_path / f"migrations-{limit}"
    directory.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if int(path.name[:4]) <= limit:
            (directory / path.name).write_bytes(path.read_bytes())
    return directory


def _seed_roster(connection: sqlite3.Connection) -> None:
    connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Logistics')")
    connection.execute(
        "INSERT INTO source_group (id, discord_channel_id, vertical_id)"
        " VALUES (1, 'chan-1', 1)"
    )
    connection.execute(
        "INSERT INTO bucket (id, group_id, start_event_timestamp,"
        " end_event_timestamp) VALUES (1, 1, ?, ?)",
        (WORLD_AT, WORLD_AT),
    )
    for person_id, name, role in (
        (3, "AH One", "AH"),
        (4, "Volunteer One", "Volunteer"),
        (7, "Volunteer Two", "Volunteer"),
    ):
        connection.execute(
            "INSERT INTO person (id, name, phone, role, active, roll_number)"
            " VALUES (?, ?, ?, ?, 1, ?)",
            (person_id, name, f"ph-{person_id}", role, f"roll-{person_id}"),
        )
        connection.execute(
            "INSERT INTO person_vertical (person_id, vertical_id) VALUES (?, 1)",
            (person_id,),
        )


def _assigned_by(connection: sqlite3.Connection, task_id: int) -> dict[int, int | None]:
    rows = connection.execute(
        "SELECT person_id, assigned_by_person_id FROM task_assignee"
        " WHERE task_id = ? ORDER BY person_id",
        (task_id,),
    ).fetchall()
    return {
        int(row["person_id"]): (
            None
            if row["assigned_by_person_id"] is None
            else int(row["assigned_by_person_id"])
        )
        for row in rows
    }


def test_assigned_by_is_nullable_and_backfilled_from_assignee_history(
    tmp_path: Path,
) -> None:
    database = tmp_path / "assigned.db"
    connection = connect(database)
    apply_migrations(connection, _staged_directory(tmp_path, _PRE_ASSIGNER))
    _seed_roster(connection)
    connection.close()

    explicit_task = make_task(database, creator_id=3, description="Move the chairs")
    assign(database, explicit_task, 4)
    assign(database, explicit_task, 7)

    connection = connect(database)
    with connection:
        # Only Volunteer One's row has an actor behind it. Volunteer Two's row
        # has no such history, so nothing may fall back to the creator (3).
        connection.execute(
            "INSERT INTO task_history (task_id, field_name, old_value, new_value,"
            " changed_at, actor_person_id, actor_role, actor_vertical_id, reason)"
            " VALUES (?, 'assignee', NULL, '4', ?, 3, 'AH', 1, 'REASSIGN')",
            (explicit_task, WORLD_AT),
        )
    connection.close()

    connection = connect(database)
    applied = apply_migrations(connection)
    assert _PRE_ASSIGNER + 1 in applied
    assert _assigned_by(connection, explicit_task) == {4: 3, 7: None}

    info = {
        str(row["name"]): row
        for row in connection.execute("PRAGMA table_info(task_assignee)")
    }
    assert "assigned_by_person_id" in info
    assert int(info["assigned_by_person_id"]["notnull"]) == 0
    connection.close()


def test_open_assignments_are_never_backfilled(tmp_path: Path) -> None:
    """An OPEN place has no assigner even when history names an actor."""
    database = tmp_path / "open.db"
    connection = connect(database)
    apply_migrations(connection, _staged_directory(tmp_path, _PRE_ASSIGNER))
    _seed_roster(connection)
    connection.close()

    open_task = make_task(
        database,
        creator_id=3,
        assignment_mode="OPEN",
        people_needed=1,
        description="Carry the table",
    )
    assign(database, open_task, 4)

    connection = connect(database)
    with connection:
        connection.execute(
            "INSERT INTO task_history (task_id, field_name, old_value, new_value,"
            " changed_at, actor_person_id, actor_role, actor_vertical_id, reason)"
            " VALUES (?, 'assignee', NULL, '4', ?, 4, 'Volunteer', 1, 'CLAIM')",
            (open_task, WORLD_AT),
        )
    connection.close()

    connection = connect(database)
    apply_migrations(connection)
    assert _assigned_by(connection, open_task) == {4: None}
    connection.close()


def test_the_column_is_optional_after_migration(tmp_path: Path) -> None:
    """A later insert without the column keeps working (claims pass NULL)."""
    database = tmp_path / "later.db"
    connection = connect(database)
    apply_migrations(connection, _staged_directory(tmp_path, _PRE_ASSIGNER))
    _seed_roster(connection)
    connection.close()

    task_id = make_task(database, creator_id=3, description="Stack the boxes")
    assign(database, task_id, 7)

    connection = connect(database)
    apply_migrations(connection)
    row = connection.execute(
        "SELECT assigned_by_person_id FROM task_assignee"
        " WHERE task_id = ? AND person_id = 7",
        (task_id,),
    ).fetchone()
    assert row is not None
    assert row["assigned_by_person_id"] is None
    connection.close()


def test_migrations_are_idempotent_after_0030(tmp_path: Path) -> None:
    """Applying twice is a no-op; the runner skips the recorded version."""
    database = tmp_path / "twice.db"
    connection = connect(database)
    apply_migrations(connection)
    assert apply_migrations(connection) == []
    column_row = connection.execute(
        "SELECT COUNT(*) AS n FROM pragma_table_info('task_assignee')"
        " WHERE name = 'assigned_by_person_id'"
    ).fetchone()
    assert int(column_row["n"]) == 1
    connection.close()
