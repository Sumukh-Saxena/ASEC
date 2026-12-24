"""Google Sign-In (Firebase Auth), dev login, and bearer sessions (OD-F-2, FR-ROS-03)."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from backend.auth import (
    REASON_AUTHENTICATION_FAILED,
    REASON_DEV_LOGIN_DISABLED,
    REASON_DOMAIN_NOT_ALLOWED,
    REASON_EMAIL_NOT_VERIFIED,
    REASON_INACTIVE_PERSON,
    REASON_INVALID_PROVIDER,
    REASON_INVALID_REQUEST,
    REASON_UID_MISMATCH,
    REASON_UNKNOWN_PERSON,
    AuthError,
    authenticate,
    dev_login,
    extract_verified_google_identity,
    revoke_all_sessions,
    revoke_session,
    sign_in_with_google,
)
from backend.config import (
    AuthSettings,
    Config,
    ConfigError,
    load_auth_settings,
    load_dev_login_settings,
)
from backend.db.connection import connect
from backend.db.migrations import apply_migrations

NOW = "2026-12-24T10:00:00+00:00"
DOMAIN = "iitj.ac.in"
PROJECT = "asec-test-proj"


@pytest.fixture()
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    c = connect(tmp_path / "auth.db")
    apply_migrations(c)
    c.execute("INSERT INTO vertical (id, name) VALUES (1, 'PR')")
    c.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active)"
        " VALUES (1, 'Vol One', 'B22CS001', '+919999000001', 'Volunteer', 1)"
    )
    c.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active)"
        " VALUES (2, 'Inactive Vol', 'B22CS002', '+919999000002', 'Volunteer', 0)"
    )
    c.execute(
        "INSERT INTO person_vertical (person_id, vertical_id, reports_to, created_at)"
        " VALUES (1, 1, NULL, ?)",
        (NOW,),
    )
    c.commit()
    yield c
    c.close()


def _claims(
    email: str = "b22cs001@iitj.ac.in",
    uid: str = "uid-1",
    provider: str = "google.com",
    verified: bool = True,
    name: str = "Vol Google",
) -> Mapping[str, object]:
    return {
        "sub": uid,
        "email": email,
        "email_verified": verified,
        "name": name,
        "firebase": {"sign_in_provider": provider},
    }


def test_extract_verified_google_identity_rejects_bad_claims() -> None:
    with pytest.raises(AuthError) as exc:
        extract_verified_google_identity(_claims(provider="password"), allowed_email_domain=DOMAIN)
    assert exc.value.reason == REASON_INVALID_PROVIDER

    with pytest.raises(AuthError) as exc:
        extract_verified_google_identity(_claims(verified=False), allowed_email_domain=DOMAIN)
    assert exc.value.reason == REASON_EMAIL_NOT_VERIFIED

    with pytest.raises(AuthError) as exc:
        extract_verified_google_identity(
            _claims(email="b22cs001@gmail.com"), allowed_email_domain=DOMAIN
        )
    assert exc.value.reason == REASON_DOMAIN_NOT_ALLOWED


def test_sign_in_with_google_lifecycle(conn: sqlite3.Connection) -> None:
    settings = AuthSettings()
    session = sign_in_with_google(
        conn,
        id_token="tok-1",
        allowed_email_domain=DOMAIN,
        firebase_project_id=PROJECT,
        now=NOW,
        settings=settings,
        verifier=lambda _t, *, project_id: _claims(),
    )
    assert "tok" not in repr(session)
    me = authenticate(conn, session.token, now=NOW)
    assert me.person_id == 1
    assert me.role == "Volunteer"
    assert me.vertical_ids == (1,)

    # Saved UID and display name
    row = conn.execute(
        "SELECT google_uid, google_display_name FROM person WHERE id = 1"
    ).fetchone()
    assert row["google_uid"] == "uid-1"
    assert row["google_display_name"] == "Vol Google"

    # Mismatched UID rejected
    with pytest.raises(AuthError) as exc:
        sign_in_with_google(
            conn,
            id_token="tok-2",
            allowed_email_domain=DOMAIN,
            firebase_project_id=PROJECT,
            now=NOW,
            settings=settings,
            verifier=lambda _t, *, project_id: _claims(uid="uid-other"),
        )
    assert exc.value.reason == REASON_UID_MISMATCH

    # Inactive person rejected
    with pytest.raises(AuthError) as exc:
        sign_in_with_google(
            conn,
            id_token="tok-3",
            allowed_email_domain=DOMAIN,
            firebase_project_id=PROJECT,
            now=NOW,
            settings=settings,
            verifier=lambda _t, *, project_id: _claims(email="b22cs002@iitj.ac.in", uid="uid-2"),
        )
    assert exc.value.reason == REASON_INACTIVE_PERSON

    # Unknown person rejected with REASON_UNKNOWN_PERSON
    with pytest.raises(AuthError) as exc:
        sign_in_with_google(
            conn,
            id_token="tok-4",
            allowed_email_domain=DOMAIN,
            firebase_project_id=PROJECT,
            now=NOW,
            settings=settings,
            verifier=lambda _t, *, project_id: _claims(email="b99xx999@iitj.ac.in", uid="uid-9"),
        )
    assert exc.value.reason == REASON_UNKNOWN_PERSON
    attempt = conn.execute(
        "SELECT succeeded, reason FROM auth_attempt"
        " WHERE kind = 'GOOGLE_SIGN_IN' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert tuple(attempt) == (0, REASON_UNKNOWN_PERSON)

    # Revoke works and is idempotent
    assert revoke_session(conn, session.token, now=NOW) is True
    assert revoke_session(conn, session.token, now=NOW) is False
    with pytest.raises(AuthError) as exc:
        authenticate(conn, session.token, now=NOW)
    assert exc.value.reason == REASON_AUTHENTICATION_FAILED


def test_dev_login_and_config_guards(conn: sqlite3.Connection) -> None:
    assert load_dev_login_settings(Config({})).enabled is False
    with pytest.raises(ConfigError):
        load_dev_login_settings(
            Config(
                {
                    "ASEC_DEV_LOGIN_ENABLED": "true",
                    "ASEC_PRODUCTION": "true",
                    "ASEC_DEV_LOGIN_SECRET": "s",
                }
            )
        )
    with pytest.raises(ConfigError):
        load_dev_login_settings(Config({"ASEC_DEV_LOGIN_ENABLED": "true"}))

    session = dev_login(
        conn,
        roll_number="b22cs001",
        secret="dev-secret",
        expected_secret="dev-secret",
        now=NOW,
        settings=AuthSettings(),
    )
    assert authenticate(conn, session.token, now=NOW).person_id == 1
    assert revoke_all_sessions(conn, 1, now=NOW) == 1

    with pytest.raises(AuthError) as exc:
        dev_login(
            conn,
            roll_number="",
            secret="dev-secret",
            expected_secret="dev-secret",
            now=NOW,
            settings=AuthSettings(),
        )
    assert exc.value.reason == REASON_INVALID_REQUEST
    assert REASON_DEV_LOGIN_DISABLED == "DEV_LOGIN_DISABLED"


def _shift(iso: str, seconds: int) -> str:
    return (datetime.fromisoformat(iso) + timedelta(seconds=seconds)).astimezone(UTC).isoformat()


def test_session_token_is_returned_once_and_only_its_sha256_is_stored(
    conn: sqlite3.Connection,
) -> None:
    session = sign_in_with_google(
        conn,
        id_token="tok-hash",
        allowed_email_domain=DOMAIN,
        firebase_project_id=PROJECT,
        now=NOW,
        settings=AuthSettings(),
        verifier=lambda _t, *, project_id: _claims(),
    )
    token = session.token
    assert isinstance(token, str)
    assert len(token) >= 43
    rows = conn.execute("SELECT * FROM auth_session").fetchall()
    assert len(rows) == 1
    assert str(rows[0]["token_hash"]) == hashlib.sha256(token.encode("utf-8")).hexdigest()
    stored = "\n".join(str(value) for value in tuple(rows[0]))
    assert token not in stored
    assert token not in repr(session)
    assert token not in str(session)


def test_session_expires_seven_days_after_sign_in(
    conn: sqlite3.Connection,
) -> None:
    session = sign_in_with_google(
        conn,
        id_token="tok-exp",
        allowed_email_domain=DOMAIN,
        firebase_project_id=PROJECT,
        now=NOW,
        settings=AuthSettings(),
        verifier=lambda _t, *, project_id: _claims(),
    )
    person = authenticate(conn, session.token, now=_shift(NOW, 7 * 24 * 60 * 60 - 1))
    assert person.person_id == 1
    with pytest.raises(AuthError) as raised:
        authenticate(conn, session.token, now=_shift(NOW, 7 * 24 * 60 * 60))
    assert raised.value.reason == REASON_AUTHENTICATION_FAILED


def test_unknown_revoked_expired_and_inactive_sessions_share_one_error(
    conn: sqlite3.Connection,
) -> None:
    def _login(tok: str) -> str:
        return sign_in_with_google(
            conn,
            id_token=tok,
            allowed_email_domain=DOMAIN,
            firebase_project_id=PROJECT,
            now=NOW,
            settings=AuthSettings(),
            verifier=lambda _t, *, project_id: _claims(),
        ).token

    revoked = _login("t1")
    revoke_session(conn, revoked, now=NOW)
    expired = _login("t2")
    inactive_token = _login("t3")
    conn.execute("UPDATE person SET active = 0 WHERE id = 1")

    reasons: list[str] = []
    messages: list[str] = []
    for token, now in (
        ("not-a-real-token", NOW),
        (revoked, NOW),
        (expired, _shift(NOW, 7 * 24 * 60 * 60 + 1)),
        (inactive_token, NOW),
    ):
        with pytest.raises(AuthError) as raised:
            authenticate(conn, token, now=now)
        reasons.append(raised.value.reason)
        messages.append(str(raised.value))

    assert reasons == [REASON_AUTHENTICATION_FAILED] * 4
    assert len(set(messages)) == 1


def test_authenticate_reads_the_current_role_and_verticals_from_the_database(
    conn: sqlite3.Connection,
) -> None:
    session = sign_in_with_google(
        conn,
        id_token="tok-role",
        allowed_email_domain=DOMAIN,
        firebase_project_id=PROJECT,
        now=NOW,
        settings=AuthSettings(),
        verifier=lambda _t, *, project_id: _claims(),
    )
    conn.execute("INSERT INTO vertical (id, name) VALUES (2, 'ATS')")
    conn.execute("DELETE FROM person_vertical WHERE person_id = 1")
    conn.execute("UPDATE person SET role = 'AH' WHERE id = 1")
    conn.execute(
        "INSERT INTO person_vertical (person_id, vertical_id, reports_to, created_at)"
        " VALUES (1, 1, NULL, ?)",
        (NOW,),
    )
    conn.execute(
        "INSERT INTO person_vertical (person_id, vertical_id, reports_to, created_at)"
        " VALUES (1, 2, NULL, ?)",
        (NOW,),
    )
    person = authenticate(conn, session.token, now=NOW)
    assert person.role == "AH"
    assert person.vertical_ids == (1, 2)


def test_auth_settings_are_configuration() -> None:
    settings = load_auth_settings(
        Config(
            {
                "AUTH_OTP_TTL_SECONDS": "120",
                "AUTH_OTP_MAX_ATTEMPTS": "4",
                "AUTH_SESSION_LIFETIME_SECONDS": "3600",
                "AUTH_OTP_REQUEST_LIMIT": "2",
                "AUTH_VERIFY_FAILURE_LIMIT": "7",
                "AUTH_RATE_WINDOW_SECONDS": "60",
            }
        )
    )
    assert settings == AuthSettings(
        otp_ttl_seconds=120,
        otp_max_attempts=4,
        session_lifetime_seconds=3600,
        otp_request_limit=2,
        verify_failure_limit=7,
        rate_window_seconds=60,
    )


def test_auth_settings_blank_values_keep_the_owner_defaults() -> None:
    settings = load_auth_settings(
        Config(
            {
                "AUTH_OTP_TTL_SECONDS": "",
                "AUTH_OTP_MAX_ATTEMPTS": " ",
                "AUTH_SESSION_LIFETIME_SECONDS": "",
                "AUTH_OTP_REQUEST_LIMIT": "",
                "AUTH_VERIFY_FAILURE_LIMIT": "",
                "AUTH_RATE_WINDOW_SECONDS": "",
            }
        )
    )
    assert settings == AuthSettings(
        otp_ttl_seconds=300,
        otp_max_attempts=5,
        session_lifetime_seconds=604800,
        otp_request_limit=3,
        verify_failure_limit=10,
        rate_window_seconds=900,
    )


@pytest.mark.parametrize(
    "values",
    [
        {"AUTH_OTP_TTL_SECONDS": "0"},
        {"AUTH_OTP_TTL_SECONDS": "soon"},
        {"AUTH_OTP_MAX_ATTEMPTS": "0"},
        {"AUTH_SESSION_LIFETIME_SECONDS": "-1"},
    ],
)
def test_auth_settings_reject_invalid_values(values: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        load_auth_settings(Config(values))


def test_the_auth_module_never_reads_the_wall_clock_or_sleeps() -> None:
    source = (Path(__file__).resolve().parents[1] / "backend" / "auth.py").read_text(
        encoding="utf-8"
    )
    assert "datetime.now" not in source
    assert "time.sleep" not in source
    assert "utcnow(" not in source
