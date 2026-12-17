"""0028 append-only consent record schema."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from backend.db.connection import connect
from backend.db.migrations import apply_migrations
from tests.migration_expectations import LATEST_MIGRATION_VERSION


@pytest.fixture()
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "consent.db")
    yield connection
    connection.close()


def _columns(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(consent_record)")
    }


def test_0028_applies_once_and_only_adds_the_approved_consent_fields(
    conn: sqlite3.Connection,
) -> None:
    assert apply_migrations(conn) == list(range(1, LATEST_MIGRATION_VERSION + 1))
    assert _columns(conn) == {
        "person_id",
        "festival_id",
        "notice_version",
        "accepted_at",
        "text_sha256",
    }
    assert apply_migrations(conn) == []
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_person_and_notice_version_are_a_unique_pair(conn: sqlite3.Connection) -> None:
    apply_migrations(conn)
    conn.execute("INSERT INTO vertical (id, name) VALUES (1, 'Logistics')")
    conn.execute(
        "INSERT INTO person"
        " (id, name, discord_user_id, phone, role, active, roll_number)"
        " VALUES (1, 'Volunteer', '100000000000000001', 'ph-1',"
        " 'Volunteer', 1, 'R-VOL')"
    )
    row = (1, "notice-v1", "2026-12-10T09:00:00+00:00", "a" * 64)
    conn.execute(
        "INSERT INTO consent_record"
        " (person_id, notice_version, accepted_at, text_sha256) VALUES (?, ?, ?, ?)",
        row,
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO consent_record"
            " (person_id, notice_version, accepted_at, text_sha256)"
            " VALUES (?, ?, ?, ?)",
            row,
        )
    conn.execute(
        "INSERT INTO consent_record"
        " (person_id, festival_id, notice_version, accepted_at, text_sha256)"
        " VALUES (?, ?, ?, ?, ?)",
        (1, "fest-2027", "notice-v1", "2026-12-10T09:00:00+00:00", "a" * 64),
    )


def test_consent_record_references_the_roster_person(conn: sqlite3.Connection) -> None:
    apply_migrations(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO consent_record"
            " (person_id, notice_version, accepted_at, text_sha256)"
            " VALUES (999, 'notice-v1', '2026-12-10T09:00:00+00:00', ?)",
            ("b" * 64,),
        )
