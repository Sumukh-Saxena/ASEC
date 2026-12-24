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


def test_duplicate_unknown_same_and_invalid_discord_ids_are_rejected(tmp_path: Path) -> None:
    db_path = _seed_db(tmp_path)
    conn = connect(db_path)
    conn.execute(
        "INSERT INTO person (id, name, discord_user_id, phone, role, active, roll_number)"
        " VALUES (2, 'Person Two', ?, '+919999000002', 'Volunteer', 1, 'R-Two')",
        (NEW_ID,),
    )
    conn.commit()
    conn.close()

    # Duplicate target Discord ID
    rc = main(
        ["roster-correct", "--db", str(db_path), "--roll-number", "R-One",
         "--discord-user-id", NEW_ID, "--reason", "dup", "--commit"],
        config=Config({}), now=lambda: NOW,
    )
    assert rc != 0
    # Unknown roll
    rc = main(
        ["roster-correct", "--db", str(db_path), "--roll-number", "NO-SUCH",
         "--discord-user-id", "900000000000000055", "--reason", "unknown", "--commit"],
        config=Config({}), now=lambda: NOW,
    )
    assert rc != 0
    # Same Discord ID
    rc = main(
        ["roster-correct", "--db", str(db_path), "--roll-number", "R-One",
         "--discord-user-id", OLD_ID, "--reason", "same", "--commit"],
        config=Config({}), now=lambda: NOW,
    )
    assert rc != 0
    # Invalid Discord ID
    rc = main(
        ["roster-correct", "--db", str(db_path), "--roll-number", "R-One",
         "--discord-user-id", "not-a-snowflake", "--reason", "bad", "--commit"],
        config=Config({}), now=lambda: NOW,
    )
    assert rc != 0

    conn = connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM person_correction").fetchone()[0] == 0
    assert conn.execute("SELECT discord_user_id FROM person WHERE id = 1").fetchone()[0] == OLD_ID
    conn.close()


def test_case_insensitive_roll_inactive_person_and_old_missing_id(tmp_path: Path) -> None:
    db_path = _seed_db(tmp_path)
    conn = connect(db_path)
    conn.execute(
        "INSERT INTO person (id, name, discord_user_id, phone, role, active, roll_number)"
        " VALUES (2, 'Inactive Person', NULL, '+919999000002', 'Volunteer', 0, 'R-Two')"
    )
    conn.commit()
    conn.close()

    rc = main(
        ["roster-correct", "--db", str(db_path), "--roll-number", "r-two",
         "--discord-user-id", NEW_ID, "--reason", "add missing", "--commit"],
        config=Config({}), now=lambda: NOW,
    )
    assert rc == 0
    conn = connect(db_path)
    assert conn.execute("SELECT discord_user_id FROM person WHERE id = 2").fetchone()[0] == NEW_ID
    audit = conn.execute(
        "SELECT old_discord_user_id_masked, new_discord_user_id_masked FROM person_correction"
    ).fetchone()
    assert audit["old_discord_user_id_masked"] == "[NO_DISCORD_ID]"
    assert audit["new_discord_user_id_masked"] == "[DISCORD_ID]"
    conn.close()


def test_database_path_inside_repository_is_refused() -> None:
    repo_db = Path(__file__).resolve().parents[1] / "should-not-exist.db"
    rc = main(
        ["roster-correct", "--db", str(repo_db), "--roll-number", "R-One",
         "--discord-user-id", NEW_ID, "--reason", "bad path"],
        config=Config({}), now=lambda: NOW,
    )
    assert rc != 0
    assert not repo_db.exists()


def test_pending_migrations_refused_and_malformed_args(tmp_path: Path) -> None:
    db_path = tmp_path / "unmigrated.db"
    conn = connect(db_path)
    conn.close()
    rc = main(
        ["roster-correct", "--db", str(db_path), "--roll-number", "R-One",
         "--discord-user-id", NEW_ID, "--reason", "pending", "--commit"],
        config=Config({}), now=lambda: NOW,
    )
    assert rc != 0
    rc_usage = main(["roster-correct"], config=Config({}), now=lambda: NOW)
    assert rc_usage == 2
