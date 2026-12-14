"""Forward migration 0034 adds normalized FC/FCO announcement audiences."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.migrations import MIGRATIONS_DIR, apply_migrations


def _through_33(tmp_path: Path) -> Path:
    directory = tmp_path / "migrations-through-33"
    directory.mkdir()
    for migration in MIGRATIONS_DIR.glob("*.sql"):
        if int(migration.name[:4]) <= 33:
            shutil.copy2(migration, directory / migration.name)
    return directory


def _through_34(tmp_path: Path) -> Path:
    directory = tmp_path / "migrations-through-34"
    directory.mkdir()
    for migration in MIGRATIONS_DIR.glob("*.sql"):
        if int(migration.name[:4]) <= 34:
            shutil.copy2(migration, directory / migration.name)
    return directory


def test_0034_allows_direct_announcements_and_vertical_audience_join(
    tmp_path: Path,
) -> None:
    connection = connect(tmp_path / "fcfco-announcements.db")
    try:
        apply_migrations(connection, directory=_through_33(tmp_path))
        connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Logistics')")
        connection.execute("INSERT INTO vertical (id, name) VALUES (2, 'Design')")
        connection.execute(
            "INSERT INTO person (id, name, phone, role, active, roll_number)"
            " VALUES (1, 'FC Sender', 'synthetic-phone', 'FC', 1, 'R-FC')"
        )
        assert apply_migrations(connection, directory=_through_34(tmp_path)) == [34]

        columns = {
            str(row["name"])
            for row in connection.execute("PRAGMA table_info(announcement)")
        }
        assert {"proposal_id", "accepted_by", "accepted_at", "audience_type", "content"} <= columns
        announcement_id = int(
            connection.execute(
                "INSERT INTO announcement (proposal_id, accepted_by, accepted_at,"
                " audience_type, audience_vertical_id, audience_ah_person_id, content)"
                " VALUES (NULL, 1, 'now', 'FCFCO', NULL, NULL, 'Gate opens at 9')"
            ).lastrowid
            or 0
        )
        connection.executemany(
            "INSERT INTO announcement_audience_vertical (announcement_id, vertical_id)"
            " VALUES (?, ?)",
            [(announcement_id, 1), (announcement_id, 2)],
        )
        rows = connection.execute(
            "SELECT vertical_id FROM announcement_audience_vertical"
            " WHERE announcement_id = ? ORDER BY vertical_id",
            (announcement_id,),
        ).fetchall()
        assert [row["vertical_id"] for row in rows] == [1, 2]
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO announcement_audience_vertical (announcement_id, vertical_id)"
                " VALUES (?, 1)",
                (announcement_id,),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO announcement_audience_vertical (announcement_id, vertical_id)"
                " VALUES (?, 999)",
                (announcement_id,),
            )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()
