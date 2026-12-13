"""Forward-only 0035 escalation storage and constraints."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.migrations import MIGRATIONS_DIR, apply_migrations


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
        assert apply_migrations(connection) == [35]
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
        with pytest.raises(sqlite3.IntegrityError, match="task_escalation_status_known"):
            connection.execute(
                "INSERT INTO task_escalation"
                " (task_id, raised_by_person_id, status, raised_at, updated_at)"
                " VALUES (1, 1, 'UNKNOWN', 'now', 'now')"
            )
    finally:
        connection.close()
