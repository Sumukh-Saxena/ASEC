"""Migration 0041 tests: person_vertical.reports_to, created_at, and triggers."""

from __future__ import annotations

import sqlite3

import pytest

from backend.db.connection import connect
from backend.db.migrations import MIGRATIONS_DIR, _load_migrations, apply_migrations


def _apply_through(conn: sqlite3.Connection, target_version: int) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, name TEXT NOT NULL,"
        " checksum TEXT NOT NULL, applied_at TEXT NOT NULL"
        " DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')))"
    )
    migrations = [m for m in _load_migrations(MIGRATIONS_DIR) if m.version <= target_version]
    for migration in migrations:
        conn.executescript(migration.sql)
        conn.execute(
            "INSERT INTO schema_migrations (version, name, checksum)"
            " VALUES (?, ?, ?)",
            (migration.version, migration.name, migration.checksum),
        )
    conn.commit()


def test_seeded_migration_preserves_valid_edges_and_passes_fk_check() -> None:
    conn = connect(":memory:")
    try:
        _apply_through(conn, 40)

        conn.execute("INSERT INTO vertical (id, name) VALUES (1, 'PR'), (2, 'Ops')")
        conn.execute(
            "INSERT INTO person (id, name, phone, role, reports_to, active, roll_number)"
            " VALUES"
            " (1, 'Head PR', '9000000001', 'Head', NULL, 1, 'R1'),"
            " (2, 'AH PR',   '9000000002', 'AH',   1,    1, 'R2'),"
            " (3, 'Vol PR',  '9000000003', 'Volunteer', 2, 1, 'R3'),"
            " (4, 'AH Ops',  '9000000004', 'AH',   1,    1, 'R4')"
        )
        conn.execute(
            "INSERT INTO person_vertical (person_id, vertical_id)"
            " VALUES (1, 1), (2, 1), (3, 1), (4, 2)"
        )
        conn.commit()

        # Migrate forward through 0041.
        apply_migrations(conn)

        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        person_cols = {
            str(r["name"]) for r in conn.execute("PRAGMA table_info(person)").fetchall()
        }
        assert "reports_to" not in person_cols

        pv_cols = {
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(person_vertical)").fetchall()
        }
        assert {"person_id", "vertical_id", "reports_to", "created_at"} <= pv_cols

        edges = {
            (int(r["person_id"]), int(r["vertical_id"])): (
                None if r["reports_to"] is None else int(r["reports_to"])
            )
            for r in conn.execute(
                "SELECT person_id, vertical_id, reports_to, created_at"
                " FROM person_vertical"
            ).fetchall()
        }
        assert edges[(1, 1)] is None
        assert edges[(2, 1)] == 1  # valid Head in same vertical preserved
        assert edges[(3, 1)] == 2  # valid AH in same vertical preserved
        assert edges[(4, 2)] is None  # cross-vertical manager dropped to NULL

        # Every created_at is populated.
        blank_ts = conn.execute(
            "SELECT COUNT(*) FROM person_vertical WHERE length(trim(created_at)) = 0"
        ).fetchone()[0]
        assert int(blank_ts) == 0
    finally:
        conn.close()


def test_triggers_recreated_and_enforce_invariants() -> None:
    conn = connect(":memory:")
    try:
        apply_migrations(conn)
        conn.execute("INSERT INTO vertical (id, name) VALUES (1, 'PR'), (2, 'Ops')")
        conn.execute(
            "INSERT INTO person (id, name, phone, role, active, roll_number)"
            " VALUES"
            " (1, 'Head PR', '9000000001', 'Head', 1, 'R1'),"
            " (2, 'AH PR',   '9000000002', 'AH',   1, 'R2'),"
            " (3, 'Vol',     '9000000003', 'Volunteer', 1, 'R3'),"
            " (4, 'AH Ops',  '9000000004', 'AH',   1, 'R4'),"
            " (5, 'FC',      '9000000005', 'FC',   1, 'R5')"
        )
        conn.commit()

        # Unknown role rejected by recreated person_role_insert_guard.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO person (id, name, phone, role, active, roll_number)"
                " VALUES (99, 'Bad', '9000000099', 'Unknown', 1, 'R99')"
            )

        conn.execute(
            "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
            " VALUES (1, 1, NULL), (2, 1, 1), (3, 1, 2), (4, 2, NULL)"
        )
        conn.commit()

        # FC cannot hold a vertical.
        with pytest.raises(sqlite3.IntegrityError, match="person_vertical_role_forbidden"):
            conn.execute(
                "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
                " VALUES (5, 1, NULL)"
            )

        # Head cannot hold multiple verticals.
        with pytest.raises(
            sqlite3.IntegrityError, match="person_vertical_multi_vertical_forbidden"
        ):
            conn.execute(
                "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
                " VALUES (1, 2, NULL)"
            )

        # Volunteer can hold multiple verticals, but manager must be in that vertical.
        with pytest.raises(
            sqlite3.IntegrityError, match="person_vertical_manager_not_in_vertical"
        ):
            conn.execute(
                "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
                " VALUES (3, 2, 2)"
            )

        # Valid second vertical for volunteer with vertical 2's AH.
        conn.execute(
            "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
            " VALUES (3, 2, 4)"
        )
        conn.commit()

        # Wrong manager role rejected (Volunteer reporting to Head).
        with pytest.raises(
            sqlite3.IntegrityError, match="person_vertical_volunteer_manager_must_be_ah"
        ):
            conn.execute(
                "UPDATE person_vertical SET reports_to = 1"
                " WHERE person_id = 3 AND vertical_id = 1"
            )

        # Deleting a manager with subordinates in that vertical rejected.
        with pytest.raises(
            sqlite3.IntegrityError, match="person_vertical_has_subordinates"
        ):
            conn.execute(
                "DELETE FROM person_vertical WHERE person_id = 2 AND vertical_id = 1"
            )
    finally:
        conn.close()
