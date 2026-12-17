"""Forward migration 0038: escalation title column and existing-row backfill."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.migrations import MIGRATIONS_DIR, apply_migrations
from tests.migration_expectations import LATEST_MIGRATION_VERSION


def _directory_through(tmp_path: Path, version: int) -> Path:
    directory = tmp_path / f"migrations-through-{version}"
    directory.mkdir()
    for migration in MIGRATIONS_DIR.glob("*.sql"):
        if int(migration.name[:4]) <= version:
            shutil.copy2(migration, directory / migration.name)
    return directory


def _seed_task(connection: sqlite3.Connection, task_id: int, description: str) -> None:
    connection.execute(
        "INSERT INTO task (id, proposal_id, origin, task_type,"
        " source_vertical_id, responsible_vertical_id, creator_id, description,"
        " assignment_mode, people_needed, people_needed_unlimited,"
        " approval_state, cancellation, version, created_at)"
        " VALUES (?, NULL, 'MANUAL', 'CROSS_VERTICAL', 1, 2, 1, ?,"
        " 'EXPLICIT', NULL, 0, 'NOT_REQUIRED', 'ACTIVE', 1,"
        " '2026-12-01T09:00:00+00:00')",
        (task_id, description),
    )


def _seed_escalation(
    connection: sqlite3.Connection, escalation_id: int, task_id: int,
    reason: str | None,
) -> None:
    connection.execute(
        "INSERT INTO task_escalation (id, task_id, approval_request_id, reason,"
        " raised_by_person_id, status, raised_at, updated_at, handler_person_id)"
        " VALUES (?, ?, NULL, ?, 1, 'ESCALATED_TO_FCO',"
        " '2026-12-01T10:00:00+00:00', '2026-12-01T10:00:00+00:00', NULL)",
        (escalation_id, task_id, reason),
    )


def test_0038_adds_title_and_backfills_existing_rows(tmp_path: Path) -> None:
    assert LATEST_MIGRATION_VERSION >= 38
    connection = connect(tmp_path / "escalation-title.db")
    try:
        apply_migrations(connection, directory=_directory_through(tmp_path, 37))
        connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Decor')")
        connection.execute("INSERT INTO vertical (id, name) VALUES (2, 'Logistics')")
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " active, roll_number)"
            " VALUES (1, 'Person One', '900000000000000001', 'ph-1',"
            " 'Head', 1, 'R-One')"
        )
        long_reason = "  " + ("R" * 130) + "  "
        _seed_task(connection, 1, "Task one")
        _seed_task(connection, 2, "  " + ("D" * 130) + "  ")
        _seed_escalation(connection, 1, 1, long_reason)
        _seed_escalation(connection, 2, 2, None)
        # A task row with a whitespace-only description is impossible through
        # the service; bypass its CHECK only to exercise the final fallback.
        connection.execute("PRAGMA ignore_check_constraints = ON")
        _seed_task(connection, 3, "   ")
        connection.execute("PRAGMA ignore_check_constraints = OFF")
        _seed_escalation(connection, 3, 3, None)
        connection.commit()

        assert apply_migrations(connection) == list(
            range(38, LATEST_MIGRATION_VERSION + 1)
        )
        columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(task_escalation)")
        }
        assert "title" in columns
        rows = {
            int(row["id"]): (row["title"], row["reason"])
            for row in connection.execute(
                "SELECT id, title, reason FROM task_escalation ORDER BY id"
            ).fetchall()
        }
        assert rows[1] == ("R" * 120, long_reason)
        assert rows[2] == ("D" * 120, None)
        assert rows[3] == ("Escalation", None)

        with pytest.raises(sqlite3.IntegrityError, match="title_invalid"):
            connection.execute(
                "INSERT INTO task_escalation (task_id, title, raised_by_person_id,"
                " status, raised_at, updated_at)"
                " VALUES (4, '   ', 1, 'RECEIVED', 'now', 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError, match="title_invalid"):
            connection.execute(
                "UPDATE task_escalation SET title = ? WHERE id = 1",
                ("x" * 121,),
            )
    finally:
        connection.close()
