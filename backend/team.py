"""Read-only team hierarchy and organisation directory (FR-UI-03/04/11).

The view is derived from the roster on every request, never from the token:
``person_vertical`` decides which people a viewer may see, and
``person_vertical.reports_to`` decides whose volunteers an AH may see within
the shared vertical(s).

Progressive disclosure (owner decision 2026-12-26):

* FC/FCO: all verticals -> Heads -> AHs -> Volunteers;
* Head: own vertical(s) -> AHs -> Volunteers;
* AH: own direct-reporting Volunteers.

Phone numbers are part of the authorised directory payloads; each scope is
enforced here on the server, never by the client.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend.authorization import record_denial

REASON_NOT_VERTICAL = "NOT_VERTICAL"
REASON_NOT_AH = "NOT_AH"
REASON_NOT_PERSON = "NOT_PERSON"

OPERATION_TEAM_READ = "TEAM_READ"
OPERATION_TEAM_MEMBERS_READ = "TEAM_MEMBERS_READ"
OPERATION_TEAM_PERSON_TASKS_READ = "TEAM_PERSON_TASKS_READ"
SUBJECT_TYPE_PERSON = "PERSON"

_ORG_ROLES = ("fc", "fco")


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
    vertical_id: int | None
    vertical_name: str | None
    task_state: str
    assignment_status: str
    task_type: str = "INTERNAL"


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


def _normalized(role: str) -> str:
    return role.strip().casefold()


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


_HEAD_SELECT = (
    "SELECT DISTINCT p.id, p.name, p.role, p.google_display_name, p.phone"
    " FROM person AS p"
    " JOIN person_vertical AS pv ON pv.person_id = p.id"
    " WHERE p.active = 1 AND lower(trim(p.role)) = 'head'"
)
_AH_SELECT = (
    "SELECT DISTINCT p.id, p.name, p.role, p.google_display_name, p.phone"
    " FROM person AS p"
    " JOIN person_vertical AS pv ON pv.person_id = p.id"
    " WHERE p.active = 1 AND lower(trim(p.role)) = 'ah'"
)
_VOLUNTEER_SELECT = (
    "SELECT DISTINCT p.id, p.name, p.role, p.google_display_name, p.phone"
    " FROM person AS p"
    " JOIN person_vertical AS pv ON pv.person_id = p.id"
    " WHERE p.active = 1 AND lower(trim(p.role)) = 'volunteer'"
)


def team_overview(
    connection: sqlite3.Connection, *, actor_person_id: int, vertical_id: int | None = None
) -> TeamView:
    """The first level below the caller in the progressive directory."""
    role = _role(connection, actor_person_id)
    normalized = _normalized(role)
    vertical_filter = " AND (? IS NULL OR pv.vertical_id = ?)"
    if normalized in _ORG_ROLES:
        return _members(
            connection,
            _HEAD_SELECT + vertical_filter + " ORDER BY p.id",
            (vertical_id, vertical_id),
        )
    if role == "Head":
        return _members(
            connection,
            _AH_SELECT
            + " AND p.id != ? AND pv.vertical_id IN ("
            " SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
            + vertical_filter + " ORDER BY p.id",
            (actor_person_id, actor_person_id, vertical_id, vertical_id),
        )
    if role == "AH":
        return _members(
            connection,
            _VOLUNTEER_SELECT
            + " AND pv.reports_to = ?"
            " AND pv.vertical_id IN ("
            " SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
            + vertical_filter + " ORDER BY p.id",
            (actor_person_id, actor_person_id, vertical_id, vertical_id),
        )
    _deny(connection, actor_person_id, OPERATION_TEAM_READ, None, REASON_NOT_VERTICAL)
    raise TeamAuthorizationError(REASON_NOT_VERTICAL)


def team_members(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    ah_person_id: int,
    vertical_id: int | None = None,
) -> TeamView:
    """Drill one level down from a selected Head or AH.

    FC/FCO may select a Head (their verticals' AHs) or an AH (that AH's
    reporting volunteers). A Head keeps the FR-UI-04 drill into one own-vertical
    AH's reporting volunteers.
    """
    actor_role = _role(connection, actor_person_id)
    normalized_actor = _normalized(actor_role)
    target = connection.execute(
        "SELECT id, role, active FROM person WHERE id = ?", (ah_person_id,)
    ).fetchone()
    if target is None or int(target["active"]) != 1:
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_MEMBERS_READ,
            ah_person_id,
            REASON_NOT_AH,
        )
        raise TeamAuthorizationError(REASON_NOT_AH)
    target_role = _normalized(str(target["role"]))
    vertical_filter = " AND (? IS NULL OR pv.vertical_id = ?)"

    if normalized_actor in _ORG_ROLES:
        if target_role == "head":
            return _members(
                connection,
                _AH_SELECT
                + " AND pv.reports_to = ? AND pv.vertical_id IN ("
                " SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
                + vertical_filter + " ORDER BY p.id",
                (ah_person_id, ah_person_id, vertical_id, vertical_id),
            )
        if target_role == "ah":
            return _members(
                connection,
                _VOLUNTEER_SELECT
                + " AND pv.reports_to = ?"
                " AND pv.vertical_id IN ("
                " SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
                + vertical_filter + " ORDER BY p.id",
                (ah_person_id, ah_person_id, vertical_id, vertical_id),
            )
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_MEMBERS_READ,
            ah_person_id,
            REASON_NOT_AH,
        )
        raise TeamAuthorizationError(REASON_NOT_AH)

    if actor_role != "Head":
        _deny(
            connection,
            actor_person_id,
            OPERATION_TEAM_MEMBERS_READ,
            ah_person_id,
            REASON_NOT_VERTICAL,
        )
        raise TeamAuthorizationError(REASON_NOT_VERTICAL)
    if target_role != "ah":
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
        _VOLUNTEER_SELECT
        + " AND pv.reports_to = ?"
        " AND pv.vertical_id IN ("
        " SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
        + vertical_filter + " ORDER BY p.id",
        (ah_person_id, actor_person_id, vertical_id, vertical_id),
    )


def _is_delegation_participant(
    connection: sqlite3.Connection, task_id: int, person_id: int
) -> bool:
    row = connection.execute(
        "SELECT 1 FROM task_delegation WHERE task_id = ? AND ("
        "original_creator_id = ? OR original_assignee_id = ?"
        " OR delegated_by_person_id = ? OR delegated_to_person_id = ?) LIMIT 1",
        (task_id, person_id, person_id, person_id, person_id),
    ).fetchone()
    return row is not None


def person_tasks(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    person_id: int,
) -> PersonTasks:
    """A person's current assigned tasks, strictly inside the viewer's scope.

    FC/FCO may read the active tasks of any active Head, AH or Volunteer across
    the organisation. A Head may read a subordinate AH in one of the Head's
    verticals, or a volunteer reporting to an AH in those verticals. An AH may
    read their own direct volunteer reports. COMPLETED, CANCELLED, DENIED and
    still-PENDING tasks are excluded; an ordinary vertical task is visible only
    when its responsible vertical is inside the viewer's verticals. FESTIVAL
    tasks carry no vertical and are included for FC/FCO and for a viewer who is
    the task creator or a delegation participant.
    """
    actor_role = _role(connection, actor_person_id)
    normalized_actor = _normalized(actor_role)
    if normalized_actor not in {"fc", "fco"} and actor_role not in ("Head", "AH"):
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
            REASON_NOT_PERSON,
        )
        raise TeamAuthorizationError(REASON_NOT_VERTICAL)

    target_role = _normalized(str(target["role"]))
    viewer_verticals = _vertical_ids(connection, actor_person_id)
    if normalized_actor in _ORG_ROLES:
        if target_role not in {"head", "ah", "volunteer"}:
            _deny(
                connection,
                actor_person_id,
                OPERATION_TEAM_PERSON_TASKS_READ,
                person_id,
                REASON_NOT_PERSON,
            )
            raise TeamAuthorizationError(REASON_NOT_VERTICAL)
    elif actor_role == "AH":
        if target_role != "volunteer":
            _deny(
                connection,
                actor_person_id,
                OPERATION_TEAM_PERSON_TASKS_READ,
                person_id,
                REASON_NOT_VERTICAL,
            )
            raise TeamAuthorizationError(REASON_NOT_VERTICAL)
        direct_reports = connection.execute(
            "SELECT vertical_id FROM person_vertical"
            " WHERE person_id = ? AND reports_to = ?",
            (person_id, actor_person_id),
        ).fetchall()
        viewer_verticals &= {int(row["vertical_id"]) for row in direct_reports}
        if not viewer_verticals:
            _deny(
                connection,
                actor_person_id,
                OPERATION_TEAM_PERSON_TASKS_READ,
                person_id,
                REASON_NOT_VERTICAL,
            )
            raise TeamAuthorizationError(REASON_NOT_VERTICAL)
    else:  # Head
        if target_role == "ah":
            viewer_verticals &= _vertical_ids(connection, person_id)
        elif target_role == "volunteer":
            manager_rows = connection.execute(
                "SELECT pv.vertical_id FROM person_vertical AS pv"
                " JOIN person AS m ON m.id = pv.reports_to"
                " JOIN person_vertical AS manager ON manager.person_id = m.id"
                " AND manager.vertical_id = pv.vertical_id"
                " WHERE pv.person_id = ? AND lower(trim(m.role)) = 'ah' AND m.active = 1",
                (person_id,),
            ).fetchall()
            viewer_verticals &= {int(row["vertical_id"]) for row in manager_rows}
        else:
            viewer_verticals = frozenset()
        if not viewer_verticals:
            _deny(
                connection,
                actor_person_id,
                OPERATION_TEAM_PERSON_TASKS_READ,
                person_id,
                REASON_NOT_VERTICAL,
            )
            raise TeamAuthorizationError(REASON_NOT_VERTICAL)

    rows = connection.execute(
        "WITH assignments AS ("
        " SELECT task_id, person_id, NULL AS vertical_id, work_status, agreement"
        " FROM task_assignee WHERE cancelled = 0"
        " UNION ALL"
        " SELECT task_id, delegated_to_person_id, vertical_id, work_status, agreement"
        " FROM task_delegation WHERE cancelled = 0"
        ") SELECT t.id, t.description, t.approval_state, t.task_type, t.creator_id,"
        " COALESCE(a.vertical_id, t.responsible_vertical_id) AS vertical_id,"
        " v.name AS vertical_name, a.work_status, a.agreement"
        " FROM assignments AS a"
        " JOIN task AS t ON t.id = a.task_id"
        " LEFT JOIN vertical AS v ON v.id = COALESCE(a.vertical_id, t.responsible_vertical_id)"
        " WHERE a.person_id = ?"
        " AND a.agreement != 'DENIED' AND a.work_status != 'COMPLETED'"
        " AND t.cancellation = 'ACTIVE'"
        " AND t.approval_state NOT IN ('PENDING', 'DENIED')"
        " ORDER BY t.id",
        (person_id,),
    ).fetchall()
    tasks: list[PersonTask] = []
    for row in rows:
        vertical_id = (
            None if row["vertical_id"] is None else int(row["vertical_id"])
        )
        task_type = str(row["task_type"])
        if vertical_id is not None:
            if normalized_actor in _ORG_ROLES:
                in_scope = True
            else:
                in_scope = vertical_id in viewer_verticals
        else:
            in_scope = normalized_actor in _ORG_ROLES or (
                int(row["creator_id"]) == actor_person_id
                or _is_delegation_participant(
                    connection, int(row["id"]), actor_person_id
                )
            )
        if not in_scope:
            continue
        tasks.append(
            PersonTask(
                task_id=int(row["id"]),
                description=(
                    None
                    if row["description"] is None
                    else str(row["description"])
                ),
                status=str(row["approval_state"]),
                vertical_id=vertical_id,
                vertical_name=(
                    None
                    if row["vertical_name"] is None
                    else str(row["vertical_name"])
                ),
                task_state=str(row["work_status"]),
                assignment_status=str(row["agreement"]),
                task_type=task_type,
            )
        )
    return PersonTasks(
        person_id=int(person_id),
        tasks=tuple(tasks),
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
