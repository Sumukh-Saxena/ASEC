"""Forward migration 0036: case-insensitive roll uniqueness and override audit."""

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


def test_0036_adds_nocase_unique_roll_index_and_override_audit(
    tmp_path: Path,
) -> None:
    assert LATEST_MIGRATION_VERSION >= 36
    connection = connect(tmp_path / "roster-case.db")
    try:
        apply_migrations(connection, directory=_directory_through(tmp_path, 35))
        connection.execute(
            "INSERT INTO person"
            " (id, name, discord_user_id, phone, role, active, roll_number)"
            " VALUES (1, 'Person One', '900000000000000001', 'ph-1',"
            " 'Admin', 1, 'R-One')"
        )

        assert apply_migrations(connection) == list(
            range(36, LATEST_MIGRATION_VERSION + 1)
        )
        assert connection.execute(
            "SELECT roll_number FROM person WHERE id = 1"
        ).fetchone()["roll_number"] == "R-One"

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO person"
                " (id, name, discord_user_id, phone, role, active, roll_number)"
                " VALUES (2, 'Person Two', '900000000000000002', 'ph-2',"
                " 'Admin', 1, 'r-one')"
            )

        columns = {
            str(row["name"])
            for row in connection.execute(
                "PRAGMA table_info(roster_override_audit)"
            ).fetchall()
        }
        assert columns == {
            "id",
            "row_number",
            "issue_code",
            "override_flag",
            "applied_at",
        }
        connection.execute(
            "INSERT INTO roster_override_audit"
            " (row_number, issue_code, override_flag, applied_at)"
            " VALUES (2, 'DISCORD_ID_ROUNDED', '--allow-rounded-discord-id',"
            " '2026-12-16T00:00:00+00:00')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO roster_override_audit"
                " (row_number, issue_code, override_flag, applied_at)"
                " VALUES (2, 'SOMETHING_ELSE', '--allow-rounded-discord-id',"
                " '2026-12-16T00:00:00+00:00')"
            )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()
