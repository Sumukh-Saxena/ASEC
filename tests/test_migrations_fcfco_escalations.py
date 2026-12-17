"""Forward-only 0035 escalation storage and constraints."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.migrations import MIGRATIONS_DIR, apply_migrations
from tests.migration_expectations import LATEST_MIGRATION_VERSION


def _through_34(tmp_path: Path) -> Path:
    directory = tmp_path / "migrations-through-34"
    directory.mkdir()
    for migration in MIGRATIONS_DIR.glob("*.sql"):
        if int(migration.name[:4]) <= 34:
            shutil.copy2(migration, directory / migration.name)
    return directory


def test_0035_adds_task_escalation_and_append_only_actions(tmp_path: Path) -> None:
    connection = connect(tmp_path / "fcfco-escalations.db")
    try:
        apply_migrations(connection, directory=_through_34(tmp_path))
        assert apply_migrations(connection) == list(
            range(35, LATEST_MIGRATION_VERSION + 1)
        )
        tables = {
            str(row["name"])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {"task_escalation", "task_escalation_action"} <= tables
        escalation_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(task_escalation)")
        }
        assert {
            "task_id", "approval_request_id", "reason", "raised_by_person_id",
            "status", "raised_at", "updated_at", "handler_person_id",
        } <= escalation_columns
        action_columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(task_escalation_action)")
        }
        assert {
            "escalation_id", "action_type", "old_status", "new_status",
            "details", "actor_person_id", "actor_role", "acted_at",
        } <= action_columns
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        connection.execute("PRAGMA foreign_keys = OFF")
        with pytest.raises(sqlite3.IntegrityError, match="task_escalation_status_known"):
            connection.execute(
                "INSERT INTO task_escalation"
                " (task_id, title, raised_by_person_id, status, raised_at,"
                " updated_at)"
                " VALUES (1, 'Valid title', 1, 'UNKNOWN', 'now', 'now')"
            )
        connection.execute(
            "INSERT INTO task_escalation_action"
            " (id, escalation_id, action_type, new_status, actor_person_id,"
            " actor_role, acted_at)"
            " VALUES (1, 1, 'RAISED', 'ESCALATED_TO_FCO', 1, 'Head', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError, match="append_only"):
            connection.execute(
                "UPDATE task_escalation_action SET details = 'changed' WHERE id = 1"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append_only"):
            connection.execute("DELETE FROM task_escalation_action WHERE id = 1")
    finally:
        connection.close()
