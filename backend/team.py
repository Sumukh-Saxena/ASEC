"""Read-only team hierarchy for Heads and AHs (FR-UI-03/04, NFR-SEC-03).

The view is derived from the roster on every request, never from the token:
``person_vertical`` decides which AHs a Head may see, and
``person_vertical.reports_to`` decides whose volunteers an AH (or that AH's
Head) may see within the shared vertical(s). Only ``name`` and ``role`` leave
this module; phone, email and roll-number data are never read.

Owner decision 2026-12-24 (OD-F-1): My Team is scoped to the viewer's
vertical(s), and Admin is not admitted to the team view at all.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend.authorization import record_denial

REASON_NOT_VERTICAL = "NOT_VERTICAL"
REASON_NOT_AH = "NOT_AH"

OPERATION_TEAM_READ = "TEAM_READ"
OPERATION_TEAM_MEMBERS_READ = "TEAM_MEMBERS_READ"
OPERATION_TEAM_PERSON_TASKS_READ = "TEAM_PERSON_TASKS_READ"
SUBJECT_TYPE_PERSON = "PERSON"


class TeamError(Exception):
    """Base class for team-view failures."""


class TeamAuthorizationError(TeamError):
    """The caller may not read the team it asked for."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class TeamMember:
    """One row of the read-only hierarchy."""

    person_id: int
    name: str
    role: str
    google_display_name: str | None = None
    phone: str | None = None


@dataclass(frozen=True)
class TeamView:
    """The members the caller may see at one level of the hierarchy."""

    members: tuple[TeamMember, ...]


@dataclass(frozen=True)
class PersonTask:
    """One current task of a person in the viewer's team scope (CR3)."""

    task_id: int
    description: str | None
    status: str
    vertical_id: int
    vertical_name: str
    task_state: str
    assignment_status: str


@dataclass(frozen=True)
class PersonTasks:
    """A subordinate's current tasks; only the CR3 allow-list fields."""

    person_id: int
    tasks: tuple[PersonTask, ...]


def _role(connection: sqlite3.Connection, person_id: int) -> str:
    """The person's role, or "" when the person is missing or inactive.

    Service-layer authorization uses this as its active check too, so an
    inactive actor can never be treated as a Head or AH (FR-AUT-05/06).
    """
    row = connection.execute(
        "SELECT role, active FROM person WHERE id = ?", (person_id,)
    ).fetchone()
    if row is None or int(row["active"]) != 1:
        return ""
    return str(row["role"]).strip()


def _vertical_ids(
    connection: sqlite3.Connection, person_id: int
) -> frozenset[int]:
    rows = connection.execute(
        "SELECT vertical_id FROM person_vertical WHERE person_id = ?",
        (person_id,),
    ).fetchall()
    return frozenset(int(row["vertical_id"]) for row in rows)


def _members(
    connection: sqlite3.Connection, sql: str, parameters: tuple[object, ...]
) -> TeamView:
    rows = connection.execute(sql, parameters).fetchall()
    return TeamView(
        members=tuple(
            TeamMember(
                person_id=int(row["id"]),
                name=str(row["name"]),
                role=str(row["role"]),
                google_display_name=(
                    None
                    if row["google_display_name"] is None
                    else str(row["google_display_name"])
                ),
                phone=None if row["phone"] is None else str(row["phone"]),
            )
            for row in rows
        )
    )


def team_overview(
    connection: sqlite3.Connection, *, actor_person_id: int
) -> TeamView:
    """A Head's own-vertical AHs, or an AH's own direct volunteer reports."""
    role = _role(connection, actor_person_id)
    if role == "Head":
        return _members(
            connection,
            "SELECT DISTINCT p.id, p.name, p.role, p.google_display_name, p.phone FROM person AS p"
            " JOIN person_vertical AS pv ON pv.person_id = p.id"
            " WHERE p.active = 1 AND lower(trim(p.role)) = 'ah'"
            " AND p.id != ? AND pv.vertical_id IN ("
            " SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
            " ORDER BY p.id",
            (actor_person_id, actor_person_id),
        )
    if role == "AH":
        return _members(
            connection,
            "SELECT DISTINCT p.id, p.name, p.role, p.google_display_name, p.phone FROM person AS p"
            " JOIN person_vertical AS pv ON pv.person_id = p.id"
            " WHERE p.active = 1 AND pv.reports_to = ?"
            " AND pv.vertical_id IN ("
            " SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
            " AND lower(trim(p.role)) = 'volunteer' ORDER BY p.id",
            (actor_person_id, actor_person_id),
        )
    _deny(connection, actor_person_id, OPERATION_TEAM_READ, None, REASON_NOT_VERTICAL)
    raise TeamAuthorizationError(REASON_NOT_VERTICAL)


def team_members(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    ah_person_id: int,
) -> TeamView:
    """One own-vertical AH's volunteers, for a Head's drill-down."""
    if _role(connection, actor_person_id) != "Head":
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_MEMBERS_READ,
            ah_person_id,
            REASON_NOT_VERTICAL,
        )
        raise TeamAuthorizationError(REASON_NOT_VERTICAL)

    target = connection.execute(
        "SELECT id, role, active FROM person WHERE id = ?", (ah_person_id,)
    ).fetchone()
    if (
        target is None
        or int(target["active"]) != 1
        or str(target["role"]).strip().lower() != "ah"
    ):
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_MEMBERS_READ,
            ah_person_id,
            REASON_NOT_AH,
        )
        raise TeamAuthorizationError(REASON_NOT_AH)

    head_verticals = _vertical_ids(connection, actor_person_id)
    if not (_vertical_ids(connection, ah_person_id) & head_verticals):
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_MEMBERS_READ,
            ah_person_id,
            REASON_NOT_VERTICAL,
        )
        raise TeamAuthorizationError(REASON_NOT_VERTICAL)

    return _members(
        connection,
        "SELECT DISTINCT p.id, p.name, p.role, p.google_display_name, p.phone FROM person AS p"
        " JOIN person_vertical AS pv ON pv.person_id = p.id"
        " WHERE p.active = 1 AND pv.reports_to = ?"
        " AND pv.vertical_id IN ("
        " SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
        " AND lower(trim(p.role)) = 'volunteer' ORDER BY p.id",
        (ah_person_id, actor_person_id),
    )


def person_tasks(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    person_id: int,
) -> PersonTasks:
    """CR3: a subordinate's current tasks, strictly inside the viewer's scope.

    Reuses the ``GET /team`` hierarchy: a Head may read a subordinate AH in one
    of the Head's verticals, or a volunteer reporting to such an AH; an AH may
    read their own direct volunteer reports. COMPLETED, CANCELLED, DENIED and
    still-PENDING (not yet approved) tasks are excluded, and so is every task
    whose responsible vertical is outside the viewer's own verticals.
    """
    actor_role = _role(connection, actor_person_id)
    if actor_role not in ("Head", "AH"):
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_PERSON_TASKS_READ,
            person_id,
            REASON_NOT_VERTICAL,
        )
        raise TeamAuthorizationError(REASON_NOT_VERTICAL)

    target = connection.execute(
        "SELECT id, role, active FROM person WHERE id = ?",
        (person_id,),
    ).fetchone()
    if target is None or int(target["active"]) != 1:
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_PERSON_TASKS_READ,
            person_id,
            REASON_NOT_VERTICAL,
        )
        raise TeamAuthorizationError(REASON_NOT_VERTICAL)

    target_role = str(target["role"]).strip().lower()
    viewer_verticals = _vertical_ids(connection, actor_person_id)
    if actor_role == "AH":
        is_direct_report = (
            connection.execute(
                "SELECT 1 FROM person_vertical"
                " WHERE person_id = ? AND reports_to = ?"
                " AND vertical_id IN ("
                " SELECT vertical_id FROM person_vertical WHERE person_id = ?)",
                (person_id, actor_person_id, actor_person_id),
            ).fetchone()
            is not None
        )
        if target_role != "volunteer" or not is_direct_report:
            _deny(
                connection,
                actor_person_id,
                OPERATION_TEAM_PERSON_TASKS_READ,
                person_id,
                REASON_NOT_VERTICAL,
            )
            raise TeamAuthorizationError(REASON_NOT_VERTICAL)
    else:
        allowed = False
        if target_role == "ah":
            allowed = bool(_vertical_ids(connection, person_id) & viewer_verticals)
        elif target_role == "volunteer":
            manager_rows = connection.execute(
                "SELECT pv.reports_to FROM person_vertical AS pv"
                " JOIN person AS m ON m.id = pv.reports_to"
                " WHERE pv.person_id = ? AND lower(trim(m.role)) = 'ah'"
                " AND pv.vertical_id IN ("
                " SELECT vertical_id FROM person_vertical WHERE person_id = ?)",
                (person_id, actor_person_id),
            ).fetchall()
            allowed = bool(manager_rows)
        if not allowed:
            _deny(
                connection,
                actor_person_id,
                OPERATION_TEAM_PERSON_TASKS_READ,
                person_id,
                REASON_NOT_VERTICAL,
            )
            raise TeamAuthorizationError(REASON_NOT_VERTICAL)

    if not viewer_verticals:
        return PersonTasks(person_id=person_id, tasks=())

    placeholders = ", ".join("?" for _ in viewer_verticals)
    rows = connection.execute(
        "SELECT t.id, t.description, t.approval_state,"
        " COALESCE(t.responsible_vertical_id, t.source_vertical_id)"
        "   AS vertical_id,"
        " v.name AS vertical_name, a.work_status, a.agreement"
        " FROM task_assignee AS a"
        " JOIN task AS t ON t.id = a.task_id"
        " JOIN vertical AS v ON v.id ="
        "   COALESCE(t.responsible_vertical_id, t.source_vertical_id)"
        " WHERE a.person_id = ? AND a.cancelled = 0"
        " AND a.agreement != 'DENIED' AND a.work_status != 'COMPLETED'"
        " AND t.cancellation = 'ACTIVE'"
        " AND t.approval_state NOT IN ('PENDING', 'DENIED')"
        f" AND COALESCE(t.responsible_vertical_id, t.source_vertical_id)"
        f" IN ({placeholders})"
        " ORDER BY t.id",
        (person_id, *tuple(sorted(viewer_verticals))),
    ).fetchall()
    return PersonTasks(
        person_id=person_id,
        tasks=tuple(
            PersonTask(
                task_id=int(row["id"]),
                description=(
                    None if row["description"] is None else str(row["description"])
                ),
                status=str(row["approval_state"]),
                vertical_id=int(row["vertical_id"]),
                vertical_name=str(row["vertical_name"]),
                task_state=str(row["work_status"]),
                assignment_status=str(row["agreement"]),
            )
            for row in rows
        ),
    )


def _deny(
    connection: sqlite3.Connection,
    actor_person_id: int,
    operation: str,
    subject_id: int | None,
    reason: str,
) -> None:
    record_denial(
        connection,
        actor_person_id=actor_person_id,
        operation=operation,
        subject_type=SUBJECT_TYPE_PERSON,
        subject_id=subject_id,
        reason=reason,
    )
