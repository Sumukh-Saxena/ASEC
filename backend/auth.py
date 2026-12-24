"""Google Sign-In (Firebase Auth) and bearer sessions (Slice 2; OD-F-2, FR-ROS-03, NFR-SEC-06).

Every sign-in resolves to exactly one active roster person:

* ``sign_in_with_google`` verifies a Firebase ID token with ``google-auth``
  (never ``firebase-admin``), requires ``sign_in_provider == "google.com"``,
  ``email_verified == True``, domain == ``ALLOWED_EMAIL_DOMAIN``, and
  ``email == lower(roll_number) + "@" + ALLOWED_EMAIL_DOMAIN``.
* First sign-in records ``google_uid`` and ``google_display_name``. A later
  sign-in with a different ``google_uid`` for the same roster row is rejected.
* An unknown email/roll receives ``REASON_UNKNOWN_PERSON`` ("Ask your AH to add you").
* ``dev_login`` is a local-only bypass gated by ``ASEC_DEV_LOGIN_ENABLED``
  (default off), refused in production, requiring ``ASEC_DEV_LOGIN_SECRET``,
  loopback client only, and no forwarding headers (enforced in the API layer).
* A session token is ``secrets.token_urlsafe(32)``, returned once and stored
  only as its SHA-256 hash. Role and verticals always come from the current
  roster row (FR-AUT-05), and an inactive person fails on the next request
  (FR-AUT-07).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from backend.bucketing import parse_event_time
from backend.config import AuthSettings
from backend.db.connection import transaction

logger = logging.getLogger("asec.auth")

GOOGLE_SIGN_IN_KIND = "GOOGLE_SIGN_IN"
DEV_LOGIN_KIND = "DEV_LOGIN"

REASON_UNKNOWN_PERSON = "UNKNOWN_PERSON"
REASON_INACTIVE_PERSON = "INACTIVE_PERSON"
REASON_INVALID_TOKEN = "INVALID_TOKEN"
REASON_INVALID_PROVIDER = "INVALID_PROVIDER"
REASON_EMAIL_NOT_VERIFIED = "EMAIL_NOT_VERIFIED"
REASON_DOMAIN_NOT_ALLOWED = "DOMAIN_NOT_ALLOWED"
REASON_UID_MISMATCH = "UID_MISMATCH"
REASON_AUTH_NOT_CONFIGURED = "AUTH_NOT_CONFIGURED"
REASON_SIGNED_IN = "SIGNED_IN"
REASON_AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
REASON_INVALID_REQUEST = "INVALID_REQUEST"
REASON_DEV_LOGIN_DISABLED = "DEV_LOGIN_DISABLED"
REASON_RATE_LIMITED = "RATE_LIMITED"


class AuthError(Exception):
    """A sign-in or session check failed."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class AuthenticatedPerson:
    """The caller as the current roster row describes them (FR-AUT-05)."""

    person_id: int
    role: str
    vertical_ids: tuple[int, ...]


@dataclass(frozen=True, repr=False)
class Session:
    """One issued session. ``token`` is returned once and never stored in clear."""

    token: str
    person_id: int
    issued_at: str
    expires_at: str

    def __repr__(self) -> str:
        return (
            f"Session(person_id={self.person_id!r}, issued_at={self.issued_at!r},"
            f" expires_at={self.expires_at!r})"
        )

    __str__ = __repr__


@dataclass(frozen=True)
class VerifiedGoogleIdentity:
    """Allow-listed claims extracted from a verified Firebase Google ID token."""

    uid: str
    email: str
    display_name: str | None = None


class GoogleTokenVerifier(Protocol):
    """Verifies a Firebase ID token and returns allow-listed claims."""

    def __call__(
        self, id_token: str, *, project_id: str
    ) -> Mapping[str, object]: ...


def _default_firebase_verifier(
    id_token: str, *, project_id: str
) -> Mapping[str, object]:
    """Verify a Firebase ID token using ``google-auth`` only."""
    try:
        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token as google_id_token
    except ImportError as error:
        raise AuthError(REASON_AUTH_NOT_CONFIGURED) from error

    try:
        claims = google_id_token.verify_firebase_token(
            id_token,
            google_requests.Request(),
            audience=project_id,
        )
    except Exception as error:  # noqa: BLE001 - any verification failure rejects token
        logger.warning("firebase token verification failed error_type=%s", type(error).__name__)
        raise AuthError(REASON_INVALID_TOKEN) from error

    if not isinstance(claims, Mapping):
        raise AuthError(REASON_INVALID_TOKEN)
    return claims


def extract_verified_google_identity(
    claims: Mapping[str, object],
    *,
    allowed_email_domain: str,
) -> VerifiedGoogleIdentity:
    """Validate Firebase Google claims against FR-ROS-03 / OD-F-2."""
    firebase_claim = claims.get("firebase")
    provider = (
        firebase_claim.get("sign_in_provider")
        if isinstance(firebase_claim, Mapping)
        else None
    )
    if provider != "google.com":
        raise AuthError(REASON_INVALID_PROVIDER)

    if claims.get("email_verified") is not True:
        raise AuthError(REASON_EMAIL_NOT_VERIFIED)

    raw_email = claims.get("email")
    if not isinstance(raw_email, str) or "@" not in raw_email:
        raise AuthError(REASON_INVALID_TOKEN)
    email = raw_email.strip().lower()
    _, domain = email.rsplit("@", 1)
    if domain != allowed_email_domain.strip().lower():
        raise AuthError(REASON_DOMAIN_NOT_ALLOWED)

    raw_uid = claims.get("sub") or claims.get("user_id")
    if not isinstance(raw_uid, str) or raw_uid.strip() == "":
        raise AuthError(REASON_INVALID_TOKEN)
    uid = raw_uid.strip()

    raw_name = claims.get("name")
    display_name = (
        raw_name.strip()
        if isinstance(raw_name, str) and raw_name.strip() != ""
        else None
    )
    return VerifiedGoogleIdentity(uid=uid, email=email, display_name=display_name)


def sign_in_with_google(
    connection: sqlite3.Connection,
    *,
    id_token: str,
    allowed_email_domain: str,
    firebase_project_id: str,
    now: str,
    settings: AuthSettings,
    verifier: GoogleTokenVerifier | None = None,
) -> Session:
    """Verify a Firebase Google ID token and issue a 7-day ASEC session."""
    token = id_token.strip()
    if token == "":
        raise AuthError(REASON_INVALID_REQUEST)
    domain = allowed_email_domain.strip().lower()
    project_id = firebase_project_id.strip()
    if domain == "" or project_id == "":
        raise AuthError(REASON_AUTH_NOT_CONFIGURED)

    instant = _instant(now)
    attempted_at = _canonical(instant)

    verify_fn = _default_firebase_verifier if verifier is None else verifier
    claims = verify_fn(token, project_id=project_id)
    identity = extract_verified_google_identity(
        claims, allowed_email_domain=domain
    )
    roll_part = identity.email.split("@", 1)[0]
    roll_hash = _roll_number_hash(roll_part)

    with transaction(connection):
        row = connection.execute(
            "SELECT id, roll_number, active, google_uid FROM person"
            " WHERE lower(roll_number) = ?",
            (roll_part,),
        ).fetchone()

        if row is None:
            _record_attempt(
                connection,
                roll_hash,
                GOOGLE_SIGN_IN_KIND,
                attempted_at,
                succeeded=False,
                reason=REASON_UNKNOWN_PERSON,
            )
            raise AuthError(REASON_UNKNOWN_PERSON)

        expected_email = f"{str(row['roll_number']).strip().lower()}@{domain}"
        if identity.email != expected_email:
            _record_attempt(
                connection,
                roll_hash,
                GOOGLE_SIGN_IN_KIND,
                attempted_at,
                succeeded=False,
                reason=REASON_UNKNOWN_PERSON,
            )
            raise AuthError(REASON_UNKNOWN_PERSON)

        person_id = int(row["id"])
        if int(row["active"]) != 1:
            _record_attempt(
                connection,
                roll_hash,
                GOOGLE_SIGN_IN_KIND,
                attempted_at,
                succeeded=False,
                reason=REASON_INACTIVE_PERSON,
            )
            raise AuthError(REASON_INACTIVE_PERSON)

        saved_uid = row["google_uid"]
        if saved_uid is not None and str(saved_uid) != identity.uid:
            _record_attempt(
                connection,
                roll_hash,
                GOOGLE_SIGN_IN_KIND,
                attempted_at,
                succeeded=False,
                reason=REASON_UID_MISMATCH,
            )
            raise AuthError(REASON_UID_MISMATCH)

        # Save Google UID on first sign-in; keep Google display name updated.
        if saved_uid is None:
            uid_owner = connection.execute(
                "SELECT id FROM person WHERE google_uid = ? AND id != ?",
                (identity.uid, person_id),
            ).fetchone()
            if uid_owner is not None:
                _record_attempt(
                    connection,
                    roll_hash,
                    GOOGLE_SIGN_IN_KIND,
                    attempted_at,
                    succeeded=False,
                    reason=REASON_UID_MISMATCH,
                )
                raise AuthError(REASON_UID_MISMATCH)
            connection.execute(
                "UPDATE person SET google_uid = ?, google_display_name = ? WHERE id = ?",
                (identity.uid, identity.display_name, person_id),
            )
        elif identity.display_name is not None:
            connection.execute(
                "UPDATE person SET google_display_name = ? WHERE id = ?",
                (identity.display_name, person_id),
            )

        session = _create_session(
            connection,
            person_id=person_id,
            instant=instant,
            settings=settings,
        )
        _record_attempt(
            connection,
            roll_hash,
            GOOGLE_SIGN_IN_KIND,
            attempted_at,
            succeeded=True,
            reason=REASON_SIGNED_IN,
        )
    return session


def dev_login(
    connection: sqlite3.Connection,
    *,
    roll_number: str,
    secret: str,
    expected_secret: str,
    now: str,
    settings: AuthSettings,
) -> Session:
    """Local-only dev login (loopback + non-production + secret checked by caller)."""
    normalized = roll_number.strip()
    if normalized == "" or secret.strip() == "":
        raise AuthError(REASON_INVALID_REQUEST)
    if not hmac.compare_digest(secret.encode("utf-8"), expected_secret.encode("utf-8")):
        raise AuthError(REASON_AUTHENTICATION_FAILED)

    instant = _instant(now)
    attempted_at = _canonical(instant)
    roll_hash = _roll_number_hash(normalized)

    with transaction(connection):
        row = connection.execute(
            "SELECT id, active FROM person WHERE roll_number = ? COLLATE NOCASE",
            (normalized,),
        ).fetchone()
        if row is None:
            _record_attempt(
                connection,
                roll_hash,
                DEV_LOGIN_KIND,
                attempted_at,
                succeeded=False,
                reason=REASON_UNKNOWN_PERSON,
            )
            raise AuthError(REASON_UNKNOWN_PERSON)
        if int(row["active"]) != 1:
            _record_attempt(
                connection,
                roll_hash,
                DEV_LOGIN_KIND,
                attempted_at,
                succeeded=False,
                reason=REASON_INACTIVE_PERSON,
            )
            raise AuthError(REASON_INACTIVE_PERSON)

        session = _create_session(
            connection,
            person_id=int(row["id"]),
            instant=instant,
            settings=settings,
        )
        _record_attempt(
            connection,
            roll_hash,
            DEV_LOGIN_KIND,
            attempted_at,
            succeeded=True,
            reason=REASON_SIGNED_IN,
        )
    return session


def authenticate(
    connection: sqlite3.Connection, token: str, *, now: str
) -> AuthenticatedPerson:
    """Resolve a bearer token to the current roster person.

    An unknown, expired or revoked token and an inactive person all raise the
    same ``AUTHENTICATION_FAILED`` error. The role and vertical ids are read
    from the database on every call (FR-AUT-05), so a deactivation ends the
    session on the next request (FR-AUT-07).
    """
    stripped = token.strip()
    if stripped == "":
        raise AuthError(REASON_AUTHENTICATION_FAILED)
    instant = _instant(now)
    row = connection.execute(
        "SELECT s.person_id, s.expires_at, s.revoked_at, p.role, p.active"
        " FROM auth_session AS s"
        " JOIN person AS p ON p.id = s.person_id"
        " WHERE s.token_hash = ?",
        (_token_hash(stripped),),
    ).fetchone()
    if row is None:
        raise AuthError(REASON_AUTHENTICATION_FAILED)
    if row["revoked_at"] is not None:
        raise AuthError(REASON_AUTHENTICATION_FAILED)
    if _instant(str(row["expires_at"])) <= instant:
        raise AuthError(REASON_AUTHENTICATION_FAILED)
    if int(row["active"]) != 1:
        raise AuthError(REASON_AUTHENTICATION_FAILED)
    person_id = int(row["person_id"])
    verticals = tuple(
        int(vertical["vertical_id"])
        for vertical in connection.execute(
            "SELECT vertical_id FROM person_vertical"
            " WHERE person_id = ? ORDER BY vertical_id",
            (person_id,),
        ).fetchall()
    )
    return AuthenticatedPerson(
        person_id=person_id,
        role=str(row["role"]),
        vertical_ids=verticals,
    )


def revoke_session(
    connection: sqlite3.Connection, token: str, *, now: str
) -> bool:
    """Revoke one session; ``True`` when this call revoked it."""
    stripped = token.strip()
    if stripped == "":
        return False
    revoked_at = _canonical(_instant(now))
    with transaction(connection):
        cursor = connection.execute(
            "UPDATE auth_session SET revoked_at = ?"
            " WHERE token_hash = ? AND revoked_at IS NULL",
            (revoked_at, _token_hash(stripped)),
        )
        return cursor.rowcount > 0


def revoke_all_sessions(
    connection: sqlite3.Connection, person_id: int, *, now: str
) -> int:
    """Revoke every active session for ``person_id`` (deactivation, FR-ROS-05)."""
    revoked_at = _canonical(_instant(now))
    cursor = connection.execute(
        "UPDATE auth_session SET revoked_at = ?"
        " WHERE person_id = ? AND revoked_at IS NULL",
        (revoked_at, person_id),
    )
    return cursor.rowcount


def _create_session(
    connection: sqlite3.Connection,
    *,
    person_id: int,
    instant: datetime,
    settings: AuthSettings,
) -> Session:
    token = secrets.token_urlsafe(32)
    issued_at = _canonical(instant)
    expires_at = _canonical(
        instant + timedelta(seconds=settings.session_lifetime_seconds)
    )
    connection.execute(
        "INSERT INTO auth_session"
        " (person_id, token_hash, issued_at, expires_at) VALUES (?, ?, ?, ?)",
        (person_id, _token_hash(token), issued_at, expires_at),
    )
    return Session(
        token=token,
        person_id=person_id,
        issued_at=issued_at,
        expires_at=expires_at,
    )


def _record_attempt(
    connection: sqlite3.Connection,
    roll_hash: str,
    kind: str,
    attempted_at: str,
    *,
    succeeded: bool,
    reason: str,
) -> None:
    connection.execute(
        "INSERT INTO auth_attempt"
        " (roll_number_hash, kind, attempted_at, succeeded, reason)"
        " VALUES (?, ?, ?, ?, ?)",
        (roll_hash, kind, attempted_at, 1 if succeeded else 0, reason),
    )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _roll_number_hash(roll_number: str) -> str:
    canonical = roll_number.strip().casefold()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _instant(value: str) -> datetime:
    return parse_event_time(value)


def _canonical(instant: datetime) -> str:
    return instant.astimezone(UTC).isoformat()
