"""Forward migration 0031 adds FC/FCO without weakening roster integrity."""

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


def test_0031_rebuilds_roles_and_keeps_insert_guard(
    tmp_path: Path,
) -> None:
    connection = connect(tmp_path / "roles.db")
    try:
        apply_migrations(connection, directory=_directory_through(tmp_path, 30))
        connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Logistics')")
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role, reports_to,"
            " active, roll_number) VALUES (1, 'Admin', 'u-admin', 'ph-admin',"
            " 'Admin', NULL, 1, 'R-ADMIN')"
        )
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role, reports_to,"
            " active, roll_number) VALUES (2, 'Head', 'u-head', 'ph-head',"
            " 'Head', 1, 1, 'R-HEAD')"
        )
        connection.execute(
            "INSERT INTO person_vertical (person_id, vertical_id) VALUES (2, 1)"
        )

        assert apply_migrations(connection) == list(range(31, LATEST_MIGRATION_VERSION + 1))

        preserved = connection.execute(
            "SELECT id, role FROM person ORDER BY id"
        ).fetchall()
        assert [(row["id"], row["role"]) for row in preserved] == [
            (1, "Admin"),
            (2, "Head"),
        ]
        assert "reports_to" not in {
            row["name"] for row in connection.execute("PRAGMA table_info(person)")
        }
        assert connection.execute(
            "SELECT vertical_id FROM person_vertical WHERE person_id = 2"
        ).fetchone()["vertical_id"] == 1

        trigger = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger'"
            " AND name = 'person_role_insert_guard'"
        ).fetchone()
        assert trigger is not None
        assert "'FC'" in str(trigger["sql"])
        assert "'FCO'" in str(trigger["sql"])

        for person_id, role, phone, roll in (
            (3, "FC", "ph-fc", "R-FC"),
            (4, "FCO", "ph-fco", "R-FCO"),
        ):
            connection.execute(
                "INSERT INTO person (id, name, discord_user_id, phone, role,"
                " active, roll_number) VALUES (?, ?, ?, ?, ?, 1, ?)",
                (person_id, role, f"u-{role.lower()}", phone, role, roll),
            )
            assert connection.execute(
                "SELECT role FROM person WHERE id = ?", (person_id,)
            ).fetchone()["role"] == role

        with pytest.raises(sqlite3.IntegrityError, match="person_role_known"):
            connection.execute(
                "INSERT INTO person (name, discord_user_id, phone, role, active,"
                " roll_number) VALUES ('Invalid', 'u-invalid', 'ph-invalid',"
                " 'Coordinator', 1, 'R-INVALID')"
            )
        with pytest.raises(sqlite3.IntegrityError, match="person_role_known"):
            connection.execute("UPDATE person SET role = 'Coordinator' WHERE id = 2")
        with pytest.raises(sqlite3.IntegrityError, match="person_role_cannot_hold_vertical"):
            connection.execute("UPDATE person SET role = 'FCO' WHERE id = 2")

        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()
