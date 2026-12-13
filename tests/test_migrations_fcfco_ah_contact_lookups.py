"""Forward migration for auditable FCO AH-contact reads."""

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


def test_0032_creates_phone_free_ah_lookup_access_log(tmp_path: Path) -> None:
    connection = connect(tmp_path / "ah-lookups.db")
    try:
        apply_migrations(connection, directory=_directory_through(tmp_path, 31))
        connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Logistics')")
        connection.execute(
            "INSERT INTO person (id, name, phone, role, active, roll_number)"
            " VALUES (1, 'Coordinator', 'synthetic-phone', 'FCO', 1, 'R-FCO')"
        )

        assert apply_migrations(connection) == list(range(32, LATEST_MIGRATION_VERSION + 1))
        columns = {
            str(row["name"])
            for row in connection.execute(
                "PRAGMA table_info(fco_ah_contact_lookup)"
            ).fetchall()
        }
        assert columns == {"id", "actor_person_id", "vertical_id", "looked_up_at"}

        connection.execute(
            "INSERT INTO fco_ah_contact_lookup"
            " (actor_person_id, vertical_id, looked_up_at) VALUES (1, 1, 'now')"
        )
        row = connection.execute(
            "SELECT actor_person_id, vertical_id, looked_up_at"
            " FROM fco_ah_contact_lookup"
        ).fetchone()
        assert tuple(row) == (1, 1, "now")
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO fco_ah_contact_lookup"
                " (actor_person_id, vertical_id, looked_up_at)"
                " VALUES (999, 1, 'now')"
            )
    finally:
        connection.close()
