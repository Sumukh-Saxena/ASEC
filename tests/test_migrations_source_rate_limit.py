"""0029 transient HMAC source-address attempt ledger schema."""

import sqlite3
from pathlib import Path

from backend.db.connection import connect
from backend.db.migrations import apply_migrations
from tests.migration_expectations import LATEST_MIGRATION_VERSION


def test_0029_adds_only_a_hashed_source_attempt_ledger(tmp_path: Path) -> None:
    database = tmp_path / "source-rate.db"
    connection = connect(database)
    try:
        applied = apply_migrations(connection)
        assert applied[-1] == LATEST_MIGRATION_VERSION
        assert apply_migrations(connection) == []
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(auth_source_attempt)")
        }
        assert columns == {"id", "address_hash", "kind", "attempted_at"}
        indexes = {
            str(row[1])
            for row in connection.execute("PRAGMA index_list(auth_source_attempt)")
        }
        assert "ix_auth_source_attempt_window" in indexes
        assert "ix_auth_source_attempt_address" in indexes
        connection.execute(
            "INSERT INTO auth_source_attempt (address_hash, kind, attempted_at)"
            " VALUES (?, ?, ?)",
            ("a" * 64, "OTP_REQUEST", "2026-12-10T00:00:00+00:00"),
        )
        try:
            connection.execute(
                "INSERT INTO auth_source_attempt (address_hash, kind, attempted_at)"
                " VALUES (?, ?, ?)",
                ("not-an-address-hash", "OTP_REQUEST", "2026-12-10T00:00:00+00:00"),
            )
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("migration accepted a non-SHA256 address key")
    finally:
        connection.close()
