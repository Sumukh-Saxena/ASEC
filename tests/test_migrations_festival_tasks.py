"""Forward migration 0033 adds festival tasks and a festival-task notification subject.

S2c; SPEC §§4.6, 5.8; SRS FR-TSK-11, FR-NOT-01/04/05.
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.migrations import MIGRATIONS_DIR, apply_migrations

CREATED_AT = "2026-11-13T09:00:00+00:00"


def _directory_through(tmp_path: Path, version: int) -> Path:
    directory = tmp_path / f"migrations-through-{version}"
    directory.mkdir()
    for migration in MIGRATIONS_DIR.glob("*.sql"):
        if int(migration.name[:4]) <= version:
            shutil.copy2(migration, directory / migration.name)
    return directory


def _seed_people(connection: sqlite3.Connection) -> None:
    connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Logistics')")
    for person_id, role in ((1, "Admin"), (2, "Head"), (3, "FCO"), (4, "FC")):
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " active, roll_number)"
            " VALUES (?, ?, ?, ?, ?, 1, ?)",
            (person_id, role, f"u-{person_id}", f"ph-{person_id}", role, f"R-{role}"),
        )
        if role == "Head":
            connection.execute(
                "INSERT INTO person_vertical (person_id, vertical_id) VALUES (?, 1)",
                (person_id,),
            )


def _seed_notification_chain(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO source_group (id, discord_channel_id, vertical_id)"
        " VALUES (1, 'chan-1', 1)"
    )
    connection.execute(
        "INSERT INTO source_message (id, source, source_message_id, group_id,"
        " received_at) VALUES (1, 'discord', 'msg-1', 1, ?)",
        (CREATED_AT,),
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
        " outcome) VALUES (1, 'proposal_generation', 1, ?, 'SUCCEEDED')",
        (CREATED_AT,),
    )
    connection.execute(
        "INSERT INTO proposal (id, attempt_id, bucket_id, primary_message_id,"
        " source_vertical_id, ptype, assignment_mode, task_type,"
        " structurally_valid, generated_at, model_id, model_version,"
        " prompt_version) VALUES (1, 1, 1, 1, 1, 'TASK', 'EXPLICIT',"
        " 'INTERNAL', 1, ?, 'model-p', '1.0.0', 'prompt-1')",
        (CREATED_AT,),
    )


def test_0033_preserves_existing_notifications_and_adds_festival_subject(
    tmp_path: Path,
) -> None:
    connection = connect(tmp_path / "festival-migration.db")
    try:
        apply_migrations(connection, directory=_directory_through(tmp_path, 32))
        _seed_people(connection)
        _seed_notification_chain(connection)
        connection.execute(
            "INSERT INTO notification (id, event_type, recipient_person_id,"
            " dedupe_key, proposal_id, delivery_state, created_at)"
            " VALUES (1, 'PROPOSAL_READY', 2, 'PROPOSAL_READY:1', 1, 'PENDING', ?)",
            (CREATED_AT,),
        )
        connection.execute(
            "INSERT INTO notification_attempt (notification_id, attempt_number,"
            " outcome, recorded_at) VALUES (1, 1, 'FAILED', ?)",
            (CREATED_AT,),
        )
        connection.execute(
            "INSERT INTO notification_read (notification_id, read_at)"
            " VALUES (1, ?)",
            (CREATED_AT,),
        )

        assert apply_migrations(
            connection, directory=_directory_through(tmp_path, 33)
        ) == [33]

        preserved = connection.execute(
            "SELECT id, event_type, proposal_id, festival_task_id"
            " FROM notification WHERE id = 1"
        ).fetchone()
        assert (
            preserved["id"],
            preserved["event_type"],
            preserved["proposal_id"],
            preserved["festival_task_id"],
        ) == (1, "PROPOSAL_READY", 1, None)
        assert connection.execute(
            "SELECT attempt_number FROM notification_attempt"
            " WHERE notification_id = 1"
        ).fetchone()["attempt_number"] == 1
        assert connection.execute(
            "SELECT read_at FROM notification_read WHERE notification_id = 1"
        ).fetchone()["read_at"] == CREATED_AT
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"festival_task", "festival_task_history"} <= tables

        connection.execute(
            "INSERT INTO festival_task (id, assigner_person_id,"
            " assignee_person_id, description, status, created_at, updated_at)"
            " VALUES (1, 4, 2, 'Set up the stage', 'NOT_STARTED', ?, ?)",
            (CREATED_AT, CREATED_AT),
        )
        connection.execute(
            "INSERT INTO notification (id, event_type, recipient_person_id,"
            " dedupe_key, festival_task_id, delivery_state, created_at)"
            " VALUES (2, 'FESTIVAL_TASK_ASSIGNED', 2, 'FTA:1', 1, 'PENDING', ?)",
            (CREATED_AT,),
        )
        assert connection.execute(
            "SELECT festival_task_id FROM notification WHERE id = 2"
        ).fetchone()["festival_task_id"] == 1
    finally:
        connection.close()


def test_0033_notification_still_requires_exactly_one_subject(
    tmp_path: Path,
) -> None:
    connection = connect(tmp_path / "festival-subject.db")
    try:
        apply_migrations(connection)
        _seed_people(connection)
        _seed_notification_chain(connection)
        connection.execute(
            "INSERT INTO festival_task (id, assigner_person_id,"
            " assignee_person_id, description, status, created_at, updated_at)"
            " VALUES (1, 4, 2, 'Set up the stage', 'NOT_STARTED', ?, ?)",
            (CREATED_AT, CREATED_AT),
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO notification (event_type, recipient_person_id,"
                " dedupe_key, festival_task_id, proposal_id, delivery_state,"
                " created_at) VALUES ('X', 2, 'two-subjects', 1, 1, 'PENDING', ?)",
                (CREATED_AT,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO notification (event_type, recipient_person_id,"
                " dedupe_key, delivery_state, created_at)"
                " VALUES ('X', 2, 'no-subject', 'PENDING', ?)",
                (CREATED_AT,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO notification (event_type, recipient_person_id,"
                " dedupe_key, festival_task_id, delivery_state, created_at)"
                " VALUES ('X', 2, 'unknown-subject', 999, 'PENDING', ?)",
                (CREATED_AT,),
            )
    finally:
        connection.close()


def test_0033_notification_can_point_to_the_event_history_snapshot(
    tmp_path: Path,
) -> None:
    connection = connect(tmp_path / "festival-event-history.db")
    try:
        apply_migrations(connection)
        _seed_people(connection)
        connection.execute(
            "INSERT INTO festival_task (id, assigner_person_id,"
            " assignee_person_id, description, status, created_at, updated_at)"
            " VALUES (1, 4, 2, 'Set up the stage', 'IN_PROGRESS', ?, ?)",
            (CREATED_AT, CREATED_AT),
        )
        history_id = int(
            connection.execute(
                "INSERT INTO festival_task_history (festival_task_id, field_name,"
                " old_value, new_value, changed_at, actor_person_id, actor_role)"
                " VALUES (1, 'status', 'NOT_STARTED', 'IN_PROGRESS', ?, 2, 'Head')",
                (CREATED_AT,),
            ).lastrowid
            or 0
        )
        connection.execute(
            "INSERT INTO notification (event_type, recipient_person_id, dedupe_key,"
            " festival_task_id, festival_task_history_id, delivery_state, created_at)"
            " VALUES ('FESTIVAL_TASK_STATUS_CHANGED', 4, 'FTSC:1', 1, ?, 'PENDING', ?)",
            (history_id, CREATED_AT),
        )
        row = connection.execute(
            "SELECT festival_task_id, festival_task_history_id FROM notification"
        ).fetchone()
        assert tuple(row) == (1, history_id)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_0033_festival_task_and_history_constraints(tmp_path: Path) -> None:
    connection = connect(tmp_path / "festival-constraints.db")
    try:
        apply_migrations(connection)
        _seed_people(connection)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO festival_task (assigner_person_id,"
                " assignee_person_id, description, status, created_at, updated_at)"
                " VALUES (4, 2, 'bad status', 'DONE', ?, ?)",
                (CREATED_AT, CREATED_AT),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO festival_task (assigner_person_id,"
                " assignee_person_id, description, status, created_at, updated_at)"
                " VALUES (4, 2, '   ', 'NOT_STARTED', ?, ?)",
                (CREATED_AT, CREATED_AT),
            )
        connection.execute(
            "INSERT INTO festival_task (id, assigner_person_id,"
            " assignee_person_id, description, status, created_at, updated_at)"
            " VALUES (1, 4, 2, 'Set up the stage', 'NOT_STARTED', ?, ?)",
            (CREATED_AT, CREATED_AT),
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO festival_task_history (festival_task_id,"
                " field_name, new_value, changed_at, actor_person_id, actor_role)"
                " VALUES (999, 'status', 'IN_PROGRESS', ?, 2, 'Head')",
                (CREATED_AT,),
            )
        connection.execute(
            "INSERT INTO festival_task_history (festival_task_id, field_name,"
            " new_value, changed_at, actor_person_id, actor_role)"
            " VALUES (1, 'status', 'NOT_STARTED', ?, 4, 'FC')",
            (CREATED_AT,),
        )
        assert connection.execute(
            "SELECT COUNT(*) AS n FROM festival_task_history"
        ).fetchone()["n"] == 1
    finally:
        connection.close()
