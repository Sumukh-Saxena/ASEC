"""Forward migration 0037: append-only Discord-id correction audit."""

from __future__ import annotations

import hashlib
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


def test_0037_adds_append_only_person_correction_table(tmp_path: Path) -> None:
    assert LATEST_MIGRATION_VERSION >= 37
    connection = connect(tmp_path / "person-correction.db")
    try:
        apply_migrations(connection, directory=_directory_through(tmp_path, 36))
        assert apply_migrations(connection) == list(
            range(37, LATEST_MIGRATION_VERSION + 1)
        )
        connection.execute(
            "INSERT INTO person"
            " (id, name, discord_user_id, phone, role, active, roll_number)"
            " VALUES (1, 'Person One', '900000000000000001', 'ph-1',"
            " 'Admin', 1, 'R-One')"
        )
        columns = {
            str(row["name"])
            for row in connection.execute(
                "PRAGMA table_info(person_correction)"
            ).fetchall()
        }
        assert columns == {
            "id",
            "person_id",
            "old_discord_user_id_masked",
            "old_discord_user_id_hash",
            "new_discord_user_id_masked",
            "new_discord_user_id_hash",
            "reason",
            "corrected_at",
            "actor",
            "override_flag",
        }

        old_hash = hashlib.sha256(
            b"900000000000000001"
        ).hexdigest()
        new_hash = hashlib.sha256(
            b"900000000000000002"
        ).hexdigest()
        connection.execute(
            "INSERT INTO person_correction"
            " (person_id, old_discord_user_id_masked,"
            " old_discord_user_id_hash, new_discord_user_id_masked,"
            " new_discord_user_id_hash, reason, corrected_at, actor,"
            " override_flag)"
            " VALUES (1, '[DISCORD_ID]', ?, '[DISCORD_ID]', ?,"
            " 'roster typo', '2026-12-16T09:00:00+00:00', 'cli', NULL)",
            (old_hash, new_hash),
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO person_correction"
                " (person_id, old_discord_user_id_masked,"
                " old_discord_user_id_hash, new_discord_user_id_masked,"
                " new_discord_user_id_hash, reason, corrected_at, actor)"
                " VALUES (1, '900000000000000001', ?, '[DISCORD_ID]', ?,"
                " 'raw masked value', '2026-12-16T09:00:00+00:00', 'cli')",
                (old_hash, new_hash),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO person_correction"
                " (person_id, old_discord_user_id_masked,"
                " old_discord_user_id_hash, new_discord_user_id_masked,"
                " new_discord_user_id_hash, reason, corrected_at, actor,"
                " override_flag)"
                " VALUES (1, '[DISCORD_ID]', ?, '[DISCORD_ID]', ?, 'x',"
                " '2026-12-16T09:00:00+00:00', 'cli', 'bad-flag')",
                (old_hash, new_hash),
            )

        with pytest.raises(sqlite3.IntegrityError, match="append_only"):
            connection.execute(
                "UPDATE person_correction SET reason = 'changed' WHERE id = 1"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append_only"):
            connection.execute("DELETE FROM person_correction WHERE id = 1")
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()
