"""Privacy notice configuration and consent records (Sprint 2 S6).

The notice is read as exact UTF-8 text. Consent records are insert-only and
bind an authenticated roster person to one notice version and that text's
SHA-256 digest. Enforcement is intentionally outside this S6 slice.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass

from backend.config import DEFAULT_FESTIVAL_ID, Config, ConfigError
from backend.db.connection import transaction

PRIVACY_NOTICE_VERSION_KEY = "PRIVACY_NOTICE_VERSION"
PRIVACY_NOTICE_FILE_KEY = "PRIVACY_NOTICE_FILE"
PRIVACY_NOTICE_REVIEW_MARKER = "LEGAL REVIEW REQUIRED"


@dataclass(frozen=True)
class PrivacyNotice:
    """The configured notice served by this API process."""

    version: str
    text: str
    text_sha256: str


@dataclass(frozen=True)
class ConsentRecord:
    """One immutable accepted notice version for one festival."""

    person_id: int
    notice_version: str
    accepted_at: str
    text_sha256: str
    festival_id: str = DEFAULT_FESTIVAL_ID


@dataclass(frozen=True)
class ConsentPolicy:
    """Active festival consent policy enforced before AI processing."""

    festival_id: str
    notice_version: str | None
    text_sha256: str | None


def consent_policy_from_notice(
    notice: PrivacyNotice | None,
    *,
    festival_id: str,
    required: bool = False,
) -> ConsentPolicy | None:
    """Build a :class:`ConsentPolicy` from the loaded notice, or ``None``."""
    if notice is None:
        if not required:
            return None
        return ConsentPolicy(
            festival_id=festival_id,
            notice_version=None,
            text_sha256=None,
        )
    return ConsentPolicy(
        festival_id=festival_id,
        notice_version=notice.version,
        text_sha256=notice.text_sha256,
    )


def is_person_consented(
    connection: sqlite3.Connection,
    *,
    person_id: int,
    policy: ConsentPolicy,
) -> bool:
    """True when ``person_id`` is active and accepted the exact festival notice."""
    if policy.notice_version is None or policy.text_sha256 is None:
        return False
    row = connection.execute(
        "SELECT 1"
        "  FROM consent_record AS cr"
        "  JOIN person AS p ON p.id = cr.person_id"
        " WHERE cr.person_id = ?"
        "   AND p.active = 1"
        "   AND cr.festival_id = ?"
        "   AND cr.notice_version = ?"
        "   AND cr.text_sha256 = ?"
        " LIMIT 1",
        (person_id, policy.festival_id, policy.notice_version, policy.text_sha256),
    ).fetchone()
    return row is not None


class StaleNoticeVersionError(Exception):
    """Raised when a client submits a version other than the configured one."""


def load_privacy_notice(config: Config) -> PrivacyNotice | None:
    """Load and hash the configured notice, or return ``None`` if not configured.

    If either setting is absent or blank, the feature is treated as unconfigured.
    A complete configuration with an unreadable, invalid UTF-8, or empty file is
    an error so the process cannot silently serve a different notice.
    """
    version = config.get(PRIVACY_NOTICE_VERSION_KEY)
    notice_file = config.get(PRIVACY_NOTICE_FILE_KEY)
    if (
        version is None
        or version.strip() == ""
        or notice_file is None
        or notice_file.strip() == ""
    ):
        return None
    normalized_version = version.strip()
    if len(normalized_version) > 128:
        raise ConfigError(f"{PRIVACY_NOTICE_VERSION_KEY} must be at most 128 characters")
    try:
        with open(notice_file, encoding="utf-8", newline="") as handle:
            text = handle.read()
    except (OSError, UnicodeError) as error:
        raise ConfigError(
            f"configured notice cannot be read; check {PRIVACY_NOTICE_FILE_KEY}"
        ) from error
    if text.strip() == "":
        raise ConfigError(f"configured notice is empty; check {PRIVACY_NOTICE_FILE_KEY}")
    return PrivacyNotice(
        version=normalized_version,
        text=text,
        text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def latest_consent(
    connection: sqlite3.Connection,
    *,
    person_id: int,
    festival_id: str = DEFAULT_FESTIVAL_ID,
) -> ConsentRecord | None:
    """Return the caller's latest recorded acceptance for ``festival_id``, if any."""
    row = connection.execute(
        "SELECT person_id, festival_id, notice_version, accepted_at, text_sha256"
        " FROM consent_record WHERE person_id = ? AND festival_id = ?"
        " ORDER BY accepted_at DESC, rowid DESC LIMIT 1",
        (person_id, festival_id),
    ).fetchone()
    if row is None:
        return None
    return ConsentRecord(
        person_id=int(row["person_id"]),
        notice_version=str(row["notice_version"]),
        accepted_at=str(row["accepted_at"]),
        text_sha256=str(row["text_sha256"]),
        festival_id=str(row["festival_id"]),
    )


def accept_notice(
    connection: sqlite3.Connection,
    *,
    person_id: int,
    notice: PrivacyNotice,
    notice_version: str,
    accepted_at: str,
    festival_id: str = DEFAULT_FESTIVAL_ID,
) -> tuple[ConsentRecord, bool]:
    """Record the current version once for ``festival_id``; return ``(record, created)``.

    The immediate transaction makes simultaneous duplicate submissions resolve
    to one row and return the original acceptance timestamp and text hash.
    """
    if notice_version != notice.version:
        raise StaleNoticeVersionError
    with transaction(connection):
        row = connection.execute(
            "SELECT person_id, festival_id, notice_version, accepted_at, text_sha256"
            " FROM consent_record"
            " WHERE person_id = ? AND festival_id = ? AND notice_version = ?",
            (person_id, festival_id, notice.version),
        ).fetchone()
        if row is not None:
            return (
                ConsentRecord(
                    person_id=int(row["person_id"]),
                    notice_version=str(row["notice_version"]),
                    accepted_at=str(row["accepted_at"]),
                    text_sha256=str(row["text_sha256"]),
                    festival_id=str(row["festival_id"]),
                ),
                False,
            )
        connection.execute(
            "INSERT INTO consent_record"
            " (person_id, festival_id, notice_version, accepted_at, text_sha256)"
            " VALUES (?, ?, ?, ?, ?)",
            (person_id, festival_id, notice.version, accepted_at, notice.text_sha256),
        )
    return (
        ConsentRecord(
            person_id=person_id,
            notice_version=notice.version,
            accepted_at=accepted_at,
            text_sha256=notice.text_sha256,
            festival_id=festival_id,
        ),
        True,
    )


def consent_status_payload(
    notice: PrivacyNotice | None, record: ConsentRecord | None
) -> dict[str, str | None]:
    """Serialize the required version and the caller's latest acceptance."""
    if notice is None:
        return {
            "required_version": None,
            "accepted_version": None,
            "accepted_at": None,
        }
    return {
        "required_version": notice.version,
        "accepted_version": None if record is None else record.notice_version,
        "accepted_at": None if record is None else record.accepted_at,
    }


def consent_record_payload(record: ConsentRecord) -> dict[str, str]:
    """Return the public portion of one accepted record."""
    return {
        "accepted_version": record.notice_version,
        "accepted_at": record.accepted_at,
    }
