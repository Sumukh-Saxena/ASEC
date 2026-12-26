"""Persistent database identity and restored-database safety (Slice B).

The identity row records which festival edition and environment a database
belongs to and whether its data is real or synthetic. It is written once on a
fresh database (``db-init`` or legacy adoption after a verified backup) and is
refused if an operator tries to relabel an existing database. Because it lives
inside SQLite, it survives backup, restore and copy.

Restoring a database brings back credentials and queued work from another
moment in time. Before a restored copy is activated, :func:`sanitize_restored_database`
revokes every auth session, deactivates push endpoints, consumes pending
OAuth/OTP challenges and pauses delivery so nothing historical is silently
sent; an operator must review and resume delivery explicitly. Notification
rows themselves are never re-labelled as delivered.
"""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from typing import Protocol

from backend.db.connection import transaction

IDENTITY_ENVIRONMENTS = ("production", "staging", "testing")
IDENTITY_PROVENANCE = ("real", "synthetic")


class IdentityError(Exception):
    """Stable, sanitized database identity or restoration failure code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class DeploymentIdentity:
    """The single identity row stored in ``deployment_identity``."""

    edition_id: str
    environment: str
    provenance: str
    instance_id: str
    created_at: str


@dataclass(frozen=True)
class RestorationReport:
    """Counts-only outcome of restoring safety onto an imported database."""

    sessions_revoked: int
    endpoints_deactivated: int
    oauth_states_consumed: int
    otp_challenges_consumed: int
    delivery_paused: bool = True


def read_identity(connection: sqlite3.Connection) -> DeploymentIdentity | None:
    """Read the single identity row, or ``None`` when none was written."""
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'deployment_identity'"
    ).fetchone()
    if exists is None:
        return None
    rows = connection.execute(
        "SELECT edition_id, environment, provenance, instance_id, created_at"
        " FROM deployment_identity"
    ).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise IdentityError("DATABASE_IDENTITY_INVALID")
    row = rows[0]
    try:
        identity = DeploymentIdentity(
            edition_id=str(row[0]),
            environment=str(row[1]),
            provenance=str(row[2]),
            instance_id=str(row[3]),
            created_at=str(row[4]),
        )
    except (IndexError, TypeError, ValueError) as error:
        raise IdentityError("DATABASE_IDENTITY_INVALID") from error
    if (
        identity.environment not in IDENTITY_ENVIRONMENTS
        or identity.provenance not in IDENTITY_PROVENANCE
        or identity.edition_id.strip() == ""
        or identity.instance_id.strip() == ""
    ):
        raise IdentityError("DATABASE_IDENTITY_INVALID")
    return identity


def require_identity(connection: sqlite3.Connection) -> DeploymentIdentity:
    """Read the identity or refuse when it was never initialized."""
    identity = read_identity(connection)
    if identity is None:
        raise IdentityError("DATABASE_IDENTITY_MISSING")
    return identity


def write_identity(
    connection: sqlite3.Connection,
    *,
    edition_id: str,
    environment: str,
    provenance: str,
    now: str,
    instance_id: str | None = None,
) -> DeploymentIdentity:
    """Write the one identity row; refuse relabeling an existing database."""
    edition = edition_id.strip()
    if edition == "":
        raise IdentityError("INVALID_EDITION_ID")
    if environment not in IDENTITY_ENVIRONMENTS:
        raise IdentityError("INVALID_ENVIRONMENT")
    if provenance not in IDENTITY_PROVENANCE:
        raise IdentityError("INVALID_PROVENANCE")
    if (
        environment in {"production", "staging"} and provenance != "real"
    ) or (environment == "testing" and provenance != "synthetic"):
        raise IdentityError("INVALID_IDENTITY_COMBINATION")
    created_at = now.strip()
    if created_at == "":
        raise IdentityError("INVALID_TIMESTAMP")
    identifier = uuid.uuid4().hex if instance_id is None else instance_id.strip()
    if identifier == "":
        raise IdentityError("INVALID_INSTANCE_ID")
    with transaction(connection):
        existing = read_identity(connection)
        if existing is not None:
            raise IdentityError("DATABASE_ALREADY_INITIALIZED")
        connection.execute(
            "INSERT INTO deployment_identity"
            " (id, edition_id, environment, provenance, instance_id, created_at)"
            " VALUES (1, ?, ?, ?, ?, ?)",
            (edition, environment, provenance, identifier, created_at),
        )
    return DeploymentIdentity(
        edition_id=edition,
        environment=environment,
        provenance=provenance,
        instance_id=identifier,
        created_at=created_at,
    )


class _ProfileLike(Protocol):
    @property
    def festival_id(self) -> str: ...

    @property
    def environment(self) -> str: ...

    @property
    def provenance(self) -> str: ...


def check_profile_database(
    profile: _ProfileLike, identity: DeploymentIdentity | None
) -> None:
    """Refuse a profile/database mismatch using stable sanitized codes."""
    if identity is None:
        raise IdentityError("DATABASE_IDENTITY_MISSING")
    edition_id = str(profile.festival_id)
    environment = str(profile.environment)
    provenance = str(profile.provenance)
    if identity.edition_id != edition_id:
        raise IdentityError("DATABASE_EDITION_MISMATCH")
    if identity.environment != environment:
        raise IdentityError("DATABASE_ENVIRONMENT_MISMATCH")
    if identity.provenance != provenance:
        raise IdentityError("DATABASE_PROVENANCE_MISMATCH")
    if environment == "production" and identity.provenance != "real":
        raise IdentityError("PRODUCTION_REJECTS_SYNTHETIC_DATABASE")
    if environment == "testing" and identity.provenance != "synthetic":
        raise IdentityError("TESTING_REJECTS_REAL_DATABASE")


def sanitize_restored_database(
    connection: sqlite3.Connection, *, now: str
) -> RestorationReport:
    """Apply restored-database safety inside one transaction.

    Never changes ``notification.delivery_state``: queued historical
    notifications stay queued (not falsely marked delivered) and delivery is
    paused until an Admin explicitly resumes it after review.
    """
    stamp = now.strip()
    if stamp == "":
        raise IdentityError("INVALID_TIMESTAMP")
    with transaction(connection):
        connection.execute(
            "UPDATE deployment_identity SET instance_id = ? WHERE id = 1",
            (uuid.uuid4().hex,),
        )
        sessions = connection.execute(
            "UPDATE auth_session SET revoked_at = ? WHERE revoked_at IS NULL",
            (stamp,),
        )
        endpoints = connection.execute(
            "UPDATE push_endpoint SET active = 0 WHERE active != 0"
        )
        oauth = connection.execute(
            "UPDATE discord_oauth_state SET consumed_at = ?"
            " WHERE consumed_at IS NULL",
            (stamp,),
        )
        challenges = connection.execute(
            "UPDATE otp_challenge SET consumed_at = ? WHERE consumed_at IS NULL",
            (stamp,),
        )
        connection.execute(
            "INSERT INTO system_control (name, paused, updated_at, updated_by)"
            " VALUES ('DELIVERY', 1, ?, NULL)"
            " ON CONFLICT (name) DO UPDATE SET paused = 1,"
            " updated_at = excluded.updated_at, updated_by = NULL",
            (stamp,),
        )
    return RestorationReport(
        sessions_revoked=max(0, int(sessions.rowcount)),
        endpoints_deactivated=max(0, int(endpoints.rowcount)),
        oauth_states_consumed=max(0, int(oauth.rowcount)),
        otp_challenges_consumed=max(0, int(challenges.rowcount)),
        delivery_paused=True,
    )
