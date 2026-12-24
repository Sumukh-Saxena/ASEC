"""Google Sign-In (Firebase Auth), dev login, and bearer sessions (OD-F-2, FR-ROS-03)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping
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
from backend.config import AuthSettings, Config, ConfigError, load_dev_login_settings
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
