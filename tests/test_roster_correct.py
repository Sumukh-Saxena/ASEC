"""Batch 8d: audited roster Discord-id correction and credential revocation.

FR-ROS-02/03, FR-AUT-05/07, NFR-SEC-03/04/06. The correction CLI is dry-run by
default, changes only ``person.discord_user_id`` on commit, records masked and
hashed old/new ids in an append-only audit row, and revokes the person's active
sessions and pending OTP challenges.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from backend.__main__ import main
from backend.auth import AuthError, authenticate, request_otp, verify_otp
from backend.config import AuthSettings, Config
from backend.db.connection import connect
from backend.db.migrations import MIGRATIONS_DIR, apply_migrations
from backend.notification_delivery import RecordingOtpSender

NOW = "2026-12-16T09:00:00+00:00"
OLD = "900000000000000001"
NEW = "900000000000000099"
OTHER = "900000000000000002"
ROUNDED = "900000000000000000"
ROLL = "R-One"
TARGET = 1


def _settings() -> AuthSettings:
    return AuthSettings(
        otp_ttl_seconds=300,
        otp_max_attempts=5,
        session_lifetime_seconds=7 * 24 * 60 * 60,
        otp_request_limit=3,
        verify_failure_limit=10,
        rate_window_seconds=900,
    )


def _database(
    tmp_path: Path,
    *,
    old_id: str | None = OLD,
    roll: str = ROLL,
    active: int = 1,
    through_version: int | None = None,
) -> Path:
    path = tmp_path / "roster-correct.db"
    connection = connect(path)
    try:
        if through_version is None:
            apply_migrations(connection)
        else:
            directory = tmp_path / f"migrations-through-{through_version}"
            directory.mkdir()
            for migration in MIGRATIONS_DIR.glob("*.sql"):
                if int(migration.name[:4]) <= through_version:
                    shutil.copy2(migration, directory / migration.name)
            apply_migrations(connection, directory=directory)
        connection.execute(
            "INSERT INTO person"
            " (id, name, discord_user_id, phone, role, active, roll_number)"
            " VALUES (?, 'Person One', ?, 'ph-1', 'Admin', ?, ?)",
            (TARGET, old_id, active, roll),
        )
        connection.execute(
            "INSERT INTO person"
            " (id, name, discord_user_id, phone, role, active, roll_number)"
            " VALUES (2, 'Person Two', ?, 'ph-2', 'Admin', 1, 'R-Two')",
            (OTHER,),
        )
    finally:
        connection.close()
    return path


def _state(database: Path) -> dict[str, list[tuple[object, ...]]]:
    connection = connect(database)
    try:
        has_corrections = connection.execute(
            "SELECT 1 FROM sqlite_master"
            " WHERE type = 'table' AND name = 'person_correction'"
        ).fetchone() is not None
        return {
            "person": [
                tuple(row)
                for row in connection.execute(
                    "SELECT * FROM person ORDER BY id"
                ).fetchall()
            ],
            "sessions": [
                tuple(row)
                for row in connection.execute(
                    "SELECT * FROM auth_session ORDER BY id"
                ).fetchall()
            ],
            "challenges": [
                tuple(row)
                for row in connection.execute(
                    "SELECT * FROM otp_challenge ORDER BY id"
                ).fetchall()
            ],
            "corrections": [
                tuple(row)
                for row in connection.execute(
                    "SELECT * FROM person_correction ORDER BY id"
                ).fetchall()
            ]
            if has_corrections
            else [],
            "override_audit": [
                tuple(row)
                for row in connection.execute(
                    "SELECT * FROM roster_override_audit ORDER BY id"
                ).fetchall()
            ],
        }
    finally:
        connection.close()


def _versions(database: Path) -> list[int]:
    connection = connect(database)
    try:
        return [
            int(row["version"])
            for row in connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        ]
    finally:
        connection.close()


def _run(
    capsys: pytest.CaptureFixture[str],
    args: list[str],
) -> tuple[int, str, str]:
    code = main(
        ["roster-correct", *args],
        config=Config({}),
        now=lambda: NOW,
    )
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _assert_no_sensitive(text: str, *values: str) -> None:
    for value in values:
        assert value not in text


def test_dry_run_prints_category_counts_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    before = _state(database)

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            NEW,
            "--reason",
            "fix handover typo",
        ],
    )

    assert code == 0
    assert err == ""
    assert "mode=dry-run" in out
    assert "category=UPDATE_DISCORD_USER_ID" in out
    assert "updated=0" in out
    assert "would_update=1" in out
    _assert_no_sensitive(out + err, ROLL, "r-one", OLD, NEW, "fix handover typo")
    assert _state(database) == before


def test_commit_updates_only_the_discord_id_and_writes_audit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    connection = connect(database)
    try:
        before_person = dict(
            connection.execute(
                "SELECT * FROM person WHERE id = ?", (TARGET,)
            ).fetchone()
        )
        before_other = dict(
            connection.execute("SELECT * FROM person WHERE id = 2").fetchone()
        )
    finally:
        connection.close()

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            NEW,
            "--reason",
            "  fix handover typo  ",
            "--commit",
        ],
    )

    assert code == 0
    assert err == ""
    assert "mode=committed" in out
    assert "category=UPDATE_DISCORD_USER_ID" in out
    assert "updated=1" in out
    assert "sessions_revoked=" in out
    assert "challenges_consumed=" in out
    _assert_no_sensitive(out + err, ROLL, OLD, NEW, "fix handover typo")

    connection = connect(database)
    try:
        after_person = dict(
            connection.execute(
                "SELECT * FROM person WHERE id = ?", (TARGET,)
            ).fetchone()
        )
        after_other = dict(
            connection.execute("SELECT * FROM person WHERE id = 2").fetchone()
        )
        rows = connection.execute(
            "SELECT * FROM person_correction ORDER BY id"
        ).fetchall()
    finally:
        connection.close()

    assert after_person != before_person
    assert after_person["discord_user_id"] == NEW
    for field, value in before_person.items():
        if field != "discord_user_id":
            assert after_person[field] == value
    assert after_other == before_other
    assert len(rows) == 1
    row = rows[0]
    assert row["person_id"] == TARGET
    assert row["reason"] == "fix handover typo"
    assert row["corrected_at"] == NOW
    assert str(row["actor"]).strip() != ""
    assert row["override_flag"] is None


def test_audit_row_contains_masked_and_hashed_ids_never_raw_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    code, _, _ = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            NEW,
            "--reason",
            "roster typo",
            "--commit",
        ],
    )
    assert code == 0

    connection = connect(database)
    try:
        row = connection.execute("SELECT * FROM person_correction").fetchone()
        assert row is not None
        stored = "\n".join(str(value) for value in tuple(row))
        assert OLD not in stored
        assert NEW not in stored
        assert row["old_discord_user_id_masked"] == "[DISCORD_ID]"
        assert row["new_discord_user_id_masked"] == "[DISCORD_ID]"
        assert row["old_discord_user_id_hash"] == hashlib.sha256(
            OLD.encode("utf-8")
        ).hexdigest()
        assert row["new_discord_user_id_hash"] == hashlib.sha256(
            NEW.encode("utf-8")
        ).hexdigest()
    finally:
        connection.close()


def test_duplicate_new_discord_id_is_rejected_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    before = _state(database)

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            OTHER,
            "--reason",
            "duplicate attempt",
            "--commit",
        ],
    )

    assert code == 2
    assert out == ""
    assert "roster-correct failed: DUPLICATE_DISCORD" in err
    _assert_no_sensitive(out + err, ROLL, OLD, NEW, OTHER)
    assert _state(database) == before


@pytest.mark.parametrize("roll", ["R-UNKNOWN", "r-unknown"])
def test_unknown_roll_is_rejected_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], roll: str
) -> None:
    database = _database(tmp_path)
    before = _state(database)

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            roll,
            "--discord-user-id",
            NEW,
            "--reason",
            "wrong roll",
            "--commit",
        ],
    )

    assert code == 2
    assert out == ""
    assert "roster-correct failed: UNKNOWN_ROLL_NUMBER" in err
    _assert_no_sensitive(out + err, roll, ROLL, OLD, NEW)
    assert _state(database) == before


def test_ambiguous_roll_is_rejected_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    connection = connect(database)
    try:
        connection.execute("DROP INDEX person_roll_number_nocase")
        connection.execute(
            "INSERT INTO person"
            " (id, name, discord_user_id, phone, role, active, roll_number)"
            " VALUES (3, 'Person Three', '900000000000000003', 'ph-3',"
            " 'Admin', 1, 'r-one')"
        )
    finally:
        connection.close()
    before = _state(database)

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            NEW,
            "--reason",
            "ambiguous roll",
            "--commit",
        ],
    )

    assert code == 2
    assert out == ""
    assert "roster-correct failed: AMBIGUOUS_ROLL_NUMBER" in err
    _assert_no_sensitive(out + err, ROLL, "r-one", OLD, NEW)
    assert _state(database) == before


def test_commit_revokes_active_sessions_and_pending_otp_challenges(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    connection = connect(database)
    try:
        connection.execute(
            "INSERT INTO auth_session"
            " (id, person_id, token_hash, issued_at, expires_at, revoked_at)"
            " VALUES (1, ?, ?, '2026-12-16T08:00:00+00:00',"
            " '2026-12-23T09:00:00+00:00', NULL)",
            (TARGET, "a" * 64),
        )
        connection.execute(
            "INSERT INTO auth_session"
            " (id, person_id, token_hash, issued_at, expires_at, revoked_at)"
            " VALUES (2, ?, ?, '2026-12-15T08:00:00+00:00',"
            " '2026-12-22T09:00:00+00:00', '2026-12-15T09:00:00+00:00')",
            (TARGET, "b" * 64),
        )
        connection.execute(
            "INSERT INTO auth_session"
            " (id, person_id, token_hash, issued_at, expires_at, revoked_at)"
            " VALUES (3, 2, ?, '2026-12-16T08:00:00+00:00',"
            " '2026-12-23T09:00:00+00:00', NULL)",
            ("c" * 64,),
        )
        for challenge_id, person_id, consumed_at in (
            (1, TARGET, None),
            (2, TARGET, "2026-12-15T09:00:00+00:00"),
            (3, 2, None),
        ):
            connection.execute(
                "INSERT INTO otp_challenge"
                " (id, person_id, code_salt, code_hash, created_at,"
                " expires_at, attempts, consumed_at)"
                " VALUES (?, ?, 'aa', 'bb', '2026-12-16T08:00:00+00:00',"
                " '2026-12-16T08:05:00+00:00', 0, ?)",
                (challenge_id, person_id, consumed_at),
            )
    finally:
        connection.close()

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            NEW,
            "--reason",
            "wrong Discord account",
            "--commit",
        ],
    )

    assert code == 0
    assert err == ""
    assert "sessions_revoked=1" in out
    assert "challenges_consumed=1" in out
    connection = connect(database)
    try:
        sessions = {
            int(row["id"]): row
            for row in connection.execute("SELECT * FROM auth_session").fetchall()
        }
        assert sessions[1]["revoked_at"] == NOW
        assert sessions[2]["revoked_at"] == "2026-12-15T09:00:00+00:00"
        assert sessions[3]["revoked_at"] is None
        challenges = {
            int(row["id"]): row
            for row in connection.execute(
                "SELECT * FROM otp_challenge"
            ).fetchall()
        }
        assert challenges[1]["consumed_at"] == NOW
        assert challenges[2]["consumed_at"] == "2026-12-15T09:00:00+00:00"
        assert challenges[3]["consumed_at"] is None
    finally:
        connection.close()


def test_case_insensitive_roll_lookup_corrects_the_matching_person(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path, roll="R-MiXeD-01")

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            "  r-mixed-01  ",
            "--discord-user-id",
            NEW,
            "--reason",
            "case variant lookup",
            "--commit",
        ],
    )

    assert code == 0
    assert err == ""
    assert "mode=committed" in out
    connection = connect(database)
    try:
        stored = connection.execute(
            "SELECT discord_user_id FROM person WHERE id = ?", (TARGET,)
        ).fetchone()
        other = connection.execute(
            "SELECT discord_user_id FROM person WHERE id = 2"
        ).fetchone()
        correction = connection.execute(
            "SELECT person_id FROM person_correction"
        ).fetchone()
    finally:
        connection.close()
    assert stored["discord_user_id"] == NEW
    assert other["discord_user_id"] == OTHER
    assert correction["person_id"] == TARGET


def test_corrected_person_signs_in_with_new_id_not_old(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    sender = RecordingOtpSender()
    settings = _settings()
    connection = connect(database)
    try:
        request_otp(
            connection,
            roll_number=ROLL,
            sender=sender,
            now=NOW,
            settings=settings,
        )
        assert sender.sent[-1][0] == OLD
        old_session = verify_otp(
            connection,
            roll_number=ROLL,
            code=sender.sent[-1][1],
            now=NOW,
            settings=settings,
        )
        assert authenticate(connection, old_session.token, now=NOW).person_id == TARGET

        code, _, err = _run(
            capsys,
            [
                "--db",
                str(database),
                "--roll-number",
                ROLL,
                "--discord-user-id",
                NEW,
                "--reason",
                "new Discord account",
                "--commit",
            ],
        )
        assert code == 0
        assert err == ""
        with pytest.raises(AuthError):
            authenticate(connection, old_session.token, now=NOW)

        request_otp(
            connection,
            roll_number=ROLL.casefold(),
            sender=sender,
            now=NOW,
            settings=settings,
        )
        assert sender.sent[-1][0] == NEW
        assert sender.sent[-1][0] != OLD
        new_session = verify_otp(
            connection,
            roll_number=ROLL.swapcase(),
            code=sender.sent[-1][1],
            now=NOW,
            settings=settings,
        )
        assert authenticate(connection, new_session.token, now=NOW).person_id == TARGET
    finally:
        connection.close()


@pytest.mark.parametrize(
    "rounded",
    ["90000000000000000", "900000000000000000"],
)
def test_rounded_id_requires_explicit_flag_and_is_audited(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    rounded: str,
) -> None:
    database = _database(tmp_path)
    before = _state(database)
    base_args = [
        "--db",
        str(database),
        "--roll-number",
        ROLL,
        "--discord-user-id",
        rounded,
        "--reason",
        "real id ends in zeros",
    ]

    code, out, err = _run(capsys, [*base_args, "--commit"])
    assert code == 2
    assert out == ""
    assert "roster-correct failed: DISCORD_ID_ROUNDED" in err
    _assert_no_sensitive(out + err, ROLL, OLD, rounded)
    assert _state(database) == before

    code, out, err = _run(
        capsys, [*base_args, "--allow-rounded-discord-id"]
    )
    assert code == 0
    assert "mode=dry-run" in out
    assert "override=DISCORD_ID_ROUNDED" in out
    _assert_no_sensitive(out + err, ROLL, OLD, rounded)
    assert _state(database) == before

    code, out, err = _run(
        capsys,
        [*base_args, "--allow-rounded-discord-id", "--commit"],
    )
    assert code == 0
    assert "mode=committed" in out
    assert "override=DISCORD_ID_ROUNDED" in out
    _assert_no_sensitive(out + err, ROLL, OLD, rounded)
    connection = connect(database)
    try:
        person = connection.execute(
            "SELECT discord_user_id FROM person WHERE id = ?", (TARGET,)
        ).fetchone()
        correction = connection.execute(
            "SELECT override_flag, old_discord_user_id_masked,"
            " new_discord_user_id_masked FROM person_correction"
        ).fetchone()
    finally:
        connection.close()
    assert person["discord_user_id"] == rounded
    assert correction["override_flag"] == "--allow-rounded-discord-id"
    assert correction["old_discord_user_id_masked"] == "[DISCORD_ID]"
    assert correction["new_discord_user_id_masked"] == "[DISCORD_ID]"


def test_same_discord_id_is_rejected_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    before = _state(database)

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            OLD,
            "--reason",
            "no-op correction",
            "--commit",
        ],
    )

    assert code == 2
    assert out == ""
    assert "roster-correct failed: SAME_DISCORD_ID" in err
    _assert_no_sensitive(out + err, ROLL, OLD)
    assert _state(database) == before


def test_inactive_person_can_be_corrected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path, active=0)

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL.lower(),
            "--discord-user-id",
            NEW,
            "--reason",
            "inactive handover",
            "--commit",
        ],
    )

    assert code == 0
    assert err == ""
    assert "mode=committed" in out
    connection = connect(database)
    try:
        person = connection.execute(
            "SELECT active, discord_user_id FROM person WHERE id = ?",
            (TARGET,),
        ).fetchone()
        assert int(person["active"]) == 0
        assert person["discord_user_id"] == NEW
    finally:
        connection.close()


def test_old_missing_discord_id_is_audited_as_masked_not_raw(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path, old_id=None)

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            NEW,
            "--reason",
            "add missing id",
            "--commit",
        ],
    )

    assert code == 0
    assert err == ""
    _assert_no_sensitive(out + err, ROLL, NEW)
    connection = connect(database)
    try:
        row = connection.execute("SELECT * FROM person_correction").fetchone()
        assert row["old_discord_user_id_masked"] == "[NO_DISCORD_ID]"
        assert row["new_discord_user_id_masked"] == "[DISCORD_ID]"
        assert row["old_discord_user_id_hash"] == hashlib.sha256(
            b""
        ).hexdigest()
    finally:
        connection.close()


@pytest.mark.parametrize(
    "bad_id",
    [
        "090000000000000001",
        "9000000000000001",
        "900000000000000000001",
        "90000000000000000x",
    ],
)
def test_invalid_new_discord_ids_are_rejected_without_raw_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], bad_id: str
) -> None:
    database = _database(tmp_path)
    before = _state(database)

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            bad_id,
            "--reason",
            "invalid id",
            "--commit",
        ],
    )

    assert code == 2
    assert out == ""
    assert "roster-correct failed: BAD_DISCORD_ID" in err
    _assert_no_sensitive(out + err, ROLL, OLD, bad_id)
    assert _state(database) == before


def test_database_path_inside_repository_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repository = Path(__file__).resolve().parents[1]
    code, out, err = _run(
        capsys,
        [
            "--db",
            str(repository),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            NEW,
            "--reason",
            "inside repository",
        ],
    )

    assert code == 2
    assert out == ""
    assert "outside the repository" in err
    _assert_no_sensitive(out + err, ROLL, OLD, NEW)


def test_commit_refuses_pending_migrations_without_applying_them(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = _database(tmp_path, through_version=36)
    before = _state(database)
    versions = _versions(database)
    assert versions == list(range(1, 37))

    def fail_apply_migrations(*args: object, **kwargs: object) -> list[int]:
        raise AssertionError("roster-correct must never run migrations")

    monkeypatch.setattr(
        "backend.__main__.apply_migrations", fail_apply_migrations
    )

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            NEW,
            "--reason",
            "fix id",
            "--commit",
        ],
    )

    assert code == 2
    assert out == ""
    assert "roster-correct failed: the database has pending migrations" in err
    assert "pending migrations:" in err
    assert "37: 0037_person_correction" in err
    assert "backup" in err.lower()
    assert "python -m backend migrate" in err
    assert "--backup-dir" in err
    _assert_no_sensitive(out + err, ROLL, OLD, NEW, "fix id")
    assert _state(database) == before
    assert _versions(database) == versions
    connection = connect(database)
    try:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master"
            " WHERE type = 'table' AND name = 'person_correction'"
        ).fetchone()
    finally:
        connection.close()
    assert table is None


def test_dry_run_reports_pending_migrations_without_applying_them(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = _database(tmp_path, through_version=36)
    before = _state(database)
    versions = _versions(database)

    def fail_apply_migrations(*args: object, **kwargs: object) -> list[int]:
        raise AssertionError("roster-correct must never run migrations")

    monkeypatch.setattr(
        "backend.__main__.apply_migrations", fail_apply_migrations
    )

    code, out, err = _run(
        capsys,
        [
            "--db",
            str(database),
            "--roll-number",
            ROLL,
            "--discord-user-id",
            NEW,
            "--reason",
            "fix id",
        ],
    )

    assert code == 0
    assert err == ""
    assert "pending migrations:" in out
    assert "37: 0037_person_correction" in out
    assert "mode=dry-run category=UPDATE_DISCORD_USER_ID" in out
    assert "would_update=1" in out
    _assert_no_sensitive(out + err, ROLL, OLD, NEW, "fix id")
    assert _state(database) == before
    assert _versions(database) == versions


def test_malformed_or_incomplete_arguments_print_usage(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err = _run(capsys, ["--db", "somewhere.db", "--commit"])

    assert code == 2
    assert out == ""
    assert "usage:" in err
