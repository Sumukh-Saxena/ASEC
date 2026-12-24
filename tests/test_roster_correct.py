"""Audited roster-correct CLI tests including --clear (OD-F-5, FR-ROS-02)."""

from __future__ import annotations

from pathlib import Path

from backend.__main__ import main
from backend.auth import authenticate, dev_login
from backend.config import AuthSettings, Config
from backend.db.connection import connect
from backend.db.migrations import apply_migrations

NOW = "2026-12-24T10:00:00+00:00"
OLD_ID = "900000000000000001"
NEW_ID = "900000000000000099"


def _seed_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "roster-correct.db"
    conn = connect(db_path)
    try:
        apply_migrations(conn)
        conn.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role, active, roll_number)"
            " VALUES (1, 'Person One', ?, '+919999000001', 'Admin', 1, 'R-One')",
            (OLD_ID,),
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


def test_roster_correct_set_and_clear_revokes_sessions(tmp_path: Path) -> None:
    db_path = _seed_db(tmp_path)
    conn = connect(db_path)
    session = dev_login(
        conn,
        roll_number="R-One",
        secret="s",
        expected_secret="s",
        now=NOW,
        settings=AuthSettings(),
    )
    conn.close()

    # Dry run does not write
    rc = main(
        [
            "roster-correct",
            "--db",
            str(db_path),
            "--roll-number",
            "R-One",
            "--discord-user-id",
            NEW_ID,
            "--reason",
            "typo fix",
        ],
        config=Config({}),
        now=lambda: NOW,
    )
    assert rc == 0
    conn = connect(db_path)
    assert conn.execute("SELECT discord_user_id FROM person WHERE id = 1").fetchone()[0] == OLD_ID
    conn.close()

    # Commit set
    rc = main(
        [
            "roster-correct",
            "--db",
            str(db_path),
            "--roll-number",
            "R-One",
            "--discord-user-id",
            NEW_ID,
            "--reason",
            "typo fix",
            "--commit",
        ],
        config=Config({}),
        now=lambda: NOW,
    )
    assert rc == 0
    conn = connect(db_path)
    assert conn.execute("SELECT discord_user_id FROM person WHERE id = 1").fetchone()[0] == NEW_ID
    assert authenticate_fails(conn, session.token)
    conn.close()

    # Commit --clear
    rc = main(
        [
            "roster-correct",
            "--db",
            str(db_path),
            "--roll-number",
            "R-One",
            "--clear",
            "--reason",
            "unlinking lost account",
            "--commit",
        ],
        config=Config({}),
        now=lambda: NOW,
    )
    assert rc == 0
    conn = connect(db_path)
    assert conn.execute("SELECT discord_user_id FROM person WHERE id = 1").fetchone()[0] is None
    assert conn.execute("SELECT COUNT(*) FROM person_correction").fetchone()[0] == 2
    conn.close()


def test_roster_correct_rejects_clear_with_discord_id(tmp_path: Path) -> None:
    db_path = _seed_db(tmp_path)
    rc = main(
        [
            "roster-correct",
            "--db",
            str(db_path),
            "--roll-number",
            "R-One",
            "--discord-user-id",
            NEW_ID,
            "--clear",
            "--reason",
            "invalid combo",
        ],
        config=Config({}),
        now=lambda: NOW,
    )
    assert rc == 2


def authenticate_fails(conn, token: str) -> bool:
    try:
        authenticate(conn, token, now=NOW)
        return False
    except Exception:
        return True
