"""Canonical task lifecycle and hierarchical delegation service."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import NoReturn

from backend.authorization import (
    AuthorizationError,
    record_denial,
    require_active_actor,
)
from backend.db.connection import transaction
from backend.festival_escalations import EscalationSummary, record_decline_on_escalation
from backend.notification_events import (
    EVENT_ASSIGNEE_ACCEPTED,
    EVENT_ASSIGNEE_DENIED,
    EVENT_DELEGATION_ACCEPTED,
    EVENT_DELEGATION_CANCELLED,
    EVENT_DELEGATION_COMPLETED,
    EVENT_DELEGATION_DENIED,
    EVENT_DELEGATION_PROGRESS,
    EVENT_DELEGATION_REASSIGNED,
    EVENT_FESTIVAL_TASK_STATUS_CHANGED,
    EVENT_TASK_CANCELLED,
    EVENT_TASK_DECLINED,
    EVENT_TASK_DELEGATED,
    EVENT_TASK_EDITED,
    EVENT_TASK_REASSIGNED,
    EVENT_WORK_COMPLETED,
    delegation_event_key,
    festival_task_event_key,
    stage_notification,
    task_assignee_key,
)

REASON_NOT_ADMIN = "NOT_ADMIN"
REASON_NOT_TASK_VIEWER = "NOT_TASK_VIEWER"
REASON_NOT_TASK_OWNER = "NOT_TASK_OWNER"
REASON_NOT_ASSIGNEE = "NOT_ASSIGNEE"
REASON_NOT_VOLUNTEER = "NOT_VOLUNTEER"
REASON_NOT_IN_VERTICAL = "NOT_IN_VERTICAL"
REASON_NOT_RESPONSIBLE_HEAD = "NOT_RESPONSIBLE_HEAD"
REASON_NOT_DELEGATOR = "NOT_DELEGATOR"
REASON_NOT_RESPONSIBLE = "NOT_RESPONSIBLE"
REASON_NOT_DELEGATEE = "NOT_DELEGATEE"
REASON_NOT_DELEGATION_UPSTREAM = "NOT_DELEGATION_UPSTREAM"
REASON_RECIPIENT_NOT_FOUND = "RECIPIENT_NOT_FOUND"
REASON_RECIPIENT_INACTIVE = "RECIPIENT_INACTIVE"
REASON_RECIPIENT_NOT_ALLOWED = "RECIPIENT_NOT_ALLOWED"
REASON_SELF_DELEGATION = "SELF_DELEGATION"
REASON_DELEGATION_CYCLE = "DELEGATION_CYCLE"
REASON_DUPLICATE_RECIPIENT = "DUPLICATE_RECIPIENT"

OPERATION_TASK_VIEW = "TASK_VIEW"
OPERATION_TASK_PROGRESS = "TASK_PROGRESS"
OPERATION_TASK_CLAIM = "TASK_CLAIM"
OPERATION_TASK_AGREEMENT = "TASK_AGREEMENT"
OPERATION_TASK_STATUS = "TASK_STATUS"
OPERATION_TASK_EDIT = "TASK_EDIT"
OPERATION_TASK_REASSIGN = "TASK_REASSIGN"
OPERATION_TASK_CANCEL = "TASK_CANCEL"
OPERATION_TASK_DECLINE = "TASK_DECLINE"
OPERATION_TASK_DELEGATE = "TASK_DELEGATE"
OPERATION_DELEGATION_READ = "DELEGATION_READ"
OPERATION_DELEGATION_AGREEMENT = "DELEGATION_AGREEMENT"
OPERATION_DELEGATION_STATUS = "DELEGATION_STATUS"
OPERATION_DELEGATION_CANCEL = "DELEGATION_CANCEL"
OPERATION_DELEGATION_REASSIGN = "DELEGATION_REASSIGN"

SUBJECT_TYPE_TASK = "TASK"
SUBJECT_TYPE_DELEGATION = "TASK_DELEGATION"

LIVE_APPROVAL_STATES = ("NOT_REQUIRED", "APPROVED")
AGREEMENTS = ("AWAITING", "ACCEPTED", "DENIED")
WORK_STATUSES = ("NOT_STARTED", "IN_PROGRESS", "COMPLETED")
_CANCELLABLE_WORK_STATUSES = ("NOT_STARTED", "IN_PROGRESS")
DELEGATOR_ROLES = frozenset({"fc", "fco", "head", "ah"})

_MISSING: object = object()


class TaskError(Exception):
    """Base class for task-service failures."""


class TaskNotFoundError(TaskError):
    """The task/delegation id does not exist or is hidden."""


class TaskAuthorizationError(AuthorizationError, TaskError):
    """The caller may not perform this operation."""


class TaskStateError(TaskError):
    """The requested transition/value is not allowed."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class TaskCapacityError(TaskError):
    """An OPEN task has no remaining place."""


class InvalidAgreementError(TaskError):
    """The agreement value is not a valid token."""

    def __init__(self, agreement: str) -> None:
        self.agreement = agreement
        super().__init__(f"invalid agreement: {agreement}")


class StaleTaskVersionError(TaskError):
    """``expected_version`` does not match the stored version."""

    def __init__(self, expected: int, current: int, snapshot: TaskSummary) -> None:
        self.expected = expected
        self.current = current
        self.snapshot = snapshot
        super().__init__(f"stale task version: expected {expected}, current {current}")


class DelegationNotFoundError(TaskNotFoundError):
    """The delegation id does not exist or is hidden."""


class DelegationAuthorizationError(TaskAuthorizationError):
    """The caller may not perform this delegation operation."""


class DelegationStateError(TaskStateError):
    """The delegation transition/value is not allowed."""


def _require_count_row(row: sqlite3.Row | None) -> sqlite3.Row:
    if row is None:
        raise TaskStateError("capacity count query returned no row")
    return row


@dataclass(frozen=True)
class TaskEdit:
    description: object = _MISSING
    people_needed: object = _MISSING
    attributes: object = _MISSING


@dataclass(frozen=True)
class AssignedBy:
    person_id: int
    name: str
    role: str


@dataclass(frozen=True)
class MyAssignment:
    agreement: str
    work_status: str
    assigned_by: AssignedBy | None = None


@dataclass(frozen=True)
class TaskSummary:
    id: int
    task_type: str
    source_vertical_id: int | None
    responsible_vertical_id: int | None
    creator_id: int
    creator_role: str
    description: str
    assignment_mode: str
    people_needed: int | None
    people_needed_unlimited: bool
    cancellation: str
    version: int
    accepted_count: int
    completed_count: int
    proposal_id: int | None
    origin: str
    my_assignment: MyAssignment | None = None
    escalation: EscalationSummary | None = None
    approval_state: str = "NOT_REQUIRED"
    updated_at: str | None = None
    approval_request_id: int | None = None
    declined: bool = False


@dataclass(frozen=True)
class TaskAssigneeProgress:
    person_id: int
    name: str
    agreement: str
    work_status: str
    cancelled: bool


@dataclass(frozen=True)
class TaskProgress:
    task_id: int
    people_needed: int | None
    accepted_count: int
    completed_count: int
    assignees: tuple[TaskAssigneeProgress, ...]


@dataclass(frozen=True)
class DelegationSummary:
    id: int
    task_id: int
    parent_delegation_id: int | None
    root_assignment_id: int
    original_creator_id: int
    original_assignee_id: int
    delegated_by_person_id: int
    delegated_by_name: str
    delegated_by_role: str
    delegated_to_person_id: int
    delegated_to_name: str
    delegated_to_role: str
    vertical_id: int | None
    agreement: str
    agreed_at: str | None
    work_status: str
    cancelled: bool
    created_at: str
    updated_at: str
    client_request_id: str | None
    reassigned_from_delegation_id: int | None
    active_child_count: int = 0


@dataclass(frozen=True)
class TaskHistoryEntry:
    id: int
    task_id: int
    field_name: str
    old_value: str | None
    new_value: str | None
    changed_at: str
    actor_person_id: int
    actor_role: str
    actor_vertical_id: int | None
    reason: str


def _role(actor: sqlite3.Row) -> str:
    return str(actor["role"]).strip().casefold()


def _require_actor(
    connection: sqlite3.Connection,
    actor_person_id: int,
    *,
    operation: str,
    subject_id: int | None,
    subject_type: str = SUBJECT_TYPE_TASK,
) -> sqlite3.Row:
    try:
        return require_active_actor(
            connection,
            actor_person_id,
            operation=operation,
            subject_type=subject_type,
            subject_id=subject_id,
        )
    except AuthorizationError as exc:
        raise TaskAuthorizationError(exc.reason) from exc


def _deny_and_raise(
    connection: sqlite3.Connection,
    actor_person_id: int | None,
    *,
    operation: str,
    subject_id: int | None,
    reason: str,
    subject_type: str = SUBJECT_TYPE_TASK,
) -> NoReturn:
    record_denial(
        connection,
        actor_person_id=actor_person_id,
        operation=operation,
        subject_type=subject_type,
        subject_id=subject_id,
        reason=reason,
    )
    raise TaskAuthorizationError(reason)


def _is_admin(actor: sqlite3.Row) -> bool:
    return _role(actor) == "admin"


def _participant_clause(viewer_placeholder: str = "?") -> str:
    return (
        "EXISTS (SELECT 1 FROM task_delegation AS d WHERE d.task_id = t.id"
        " AND (d.original_creator_id = " + viewer_placeholder
        + " OR d.original_assignee_id = " + viewer_placeholder
        + " OR d.delegated_by_person_id = " + viewer_placeholder
        + " OR d.delegated_to_person_id = " + viewer_placeholder + "))"
    )


def _visibility_clauses(
    connection: sqlite3.Connection,
    actor: sqlite3.Row,
    *,
    viewer_person_id: int,
    include_cancelled: bool,
    include_hidden: bool,
) -> tuple[list[str], list[object]]:
    clauses: list[str] = []
    parameters: list[object] = []
    if not include_hidden:
        clauses.append("t.approval_state IN ('NOT_REQUIRED', 'APPROVED')")
    if not include_cancelled:
        clauses.append("t.cancellation = 'ACTIVE'")

    role = _role(actor)
    if role == "admin":
        return clauses or ["1 = 1"], parameters

    participant = _participant_clause()
    if role in ("fc", "fco"):
        clauses.append(
            "(t.creator_id = ? OR EXISTS (SELECT 1 FROM task_assignee AS a"
            " WHERE a.task_id = t.id AND a.person_id = ?"
            " AND a.agreement != 'DENIED' AND a.cancelled = 0)"
            " OR " + participant + ")"
        )
        parameters.extend(
            [viewer_person_id, viewer_person_id] + [viewer_person_id] * 4
        )
        return clauses, parameters
    if role == "head":
        clauses.append(
            "(t.source_vertical_id IN (SELECT vertical_id FROM person_vertical"
            " WHERE person_id = ?)"
            " OR t.responsible_vertical_id IN (SELECT vertical_id FROM"
            " person_vertical WHERE person_id = ?)"
            " OR t.creator_id = ?"
            " OR EXISTS (SELECT 1 FROM task_assignee AS a WHERE a.task_id = t.id"
            " AND a.person_id = ? AND a.agreement != 'DENIED' AND a.cancelled = 0)"
            " OR " + participant + ")"
        )
        parameters.extend([viewer_person_id] * 3 + [viewer_person_id] + [viewer_person_id] * 4)
        return clauses, parameters
    if role == "ah":
        clauses.append(
            "(t.creator_id = ? OR EXISTS (SELECT 1 FROM task_assignee AS a"
            " WHERE a.task_id = t.id AND a.person_id = ?"
            " AND a.agreement != 'DENIED' AND a.cancelled = 0)"
            " OR " + participant + ")"
        )
        parameters.extend(
            [viewer_person_id, viewer_person_id] + [viewer_person_id] * 4
        )
        return clauses, parameters
    if role == "volunteer":
        clauses.append(
            "(EXISTS (SELECT 1 FROM task_assignee AS a WHERE a.task_id = t.id"
            " AND a.person_id = ? AND a.agreement != 'DENIED' AND a.cancelled = 0)"
            " OR (t.assignment_mode = 'OPEN' AND (t.responsible_vertical_id IN"
            " (SELECT vertical_id FROM person_vertical WHERE person_id = ?)"
            " OR t.responsible_vertical_id IS NULL))"
            " OR " + participant + ")"
        )
        parameters.extend(
            [viewer_person_id, viewer_person_id] + [viewer_person_id] * 4
        )
        return clauses, parameters
    _deny_and_raise(
        connection,
        viewer_person_id,
        operation=OPERATION_TASK_VIEW,
        subject_id=None,
        reason=REASON_NOT_TASK_VIEWER,
    )


_SUMMARY_SELECT = (
    "SELECT t.id, t.proposal_id, t.origin, t.task_type, t.source_vertical_id,"
    " t.responsible_vertical_id, t.creator_id, t.approval_state, t.updated_at,"
    " (SELECT r.id FROM approval_request AS r WHERE r.task_id = t.id) AS approval_request_id,"
    " EXISTS (SELECT 1 FROM notification AS n WHERE n.task_id = t.id"
    " AND n.event_type = 'TASK_DECLINED') AS declined,"
    " COALESCE((SELECT trim(h.actor_role) FROM task_history AS h"
    "   WHERE h.task_id = t.id AND h.field_name = 'TASK_CREATED'"
    "   ORDER BY h.id LIMIT 1), creator.role) AS creator_role,"
    " t.description, t.assignment_mode, t.people_needed,"
    " t.people_needed_unlimited, t.cancellation, t.version,"
    " (SELECT COUNT(*) FROM task_assignee AS a WHERE a.task_id = t.id"
    " AND a.agreement = 'ACCEPTED' AND a.cancelled = 0) AS accepted_count,"
    " (SELECT COUNT(*) FROM task_assignee AS a WHERE a.task_id = t.id"
    " AND a.work_status = 'COMPLETED' AND a.cancelled = 0) AS completed_count,"
    " e.id AS escalation_id, e.title AS escalation_title,"
    " e.reason AS escalation_description, e.status AS escalation_status,"
    " e.raised_at AS escalation_raised_at, e.updated_at AS escalation_updated_at"
    " FROM task AS t"
    " LEFT JOIN person AS creator ON creator.id = t.creator_id"
    " LEFT JOIN task_escalation AS e ON e.task_id = t.id"
)

_MY_ASSIGNMENT_SELECT = (
    "SELECT a.task_id, a.agreement, a.work_status, a.assigned_by_person_id,"
    " t.assignment_mode, p.name AS assigned_by_name, p.role AS assigned_by_role"
    " FROM task_assignee AS a"
    " JOIN task AS t ON t.id = a.task_id"
    " LEFT JOIN person AS p ON p.id = a.assigned_by_person_id"
)


def _my_assignment(row: sqlite3.Row) -> MyAssignment:
    assigned_by: AssignedBy | None = None
    if (
        str(row["assignment_mode"]) == "EXPLICIT"
        and row["assigned_by_person_id"] is not None
    ):
        assigned_by = AssignedBy(
            person_id=int(row["assigned_by_person_id"]),
            name=str(row["assigned_by_name"]),
            role=str(row["assigned_by_role"]),
        )
    return MyAssignment(
        agreement=str(row["agreement"]),
        work_status=str(row["work_status"]),
        assigned_by=assigned_by,
    )


def _my_assignments_for_caller(
    connection: sqlite3.Connection, person_id: int
) -> dict[int, MyAssignment]:
    rows = connection.execute(
        f"{_MY_ASSIGNMENT_SELECT} WHERE a.person_id = ? AND a.cancelled = 0"
        " ORDER BY a.id",
        (person_id,),
    ).fetchall()
    return {int(row["task_id"]): _my_assignment(row) for row in rows}


def _my_assignment_for_caller(
    connection: sqlite3.Connection, task_id: int, person_id: int
) -> MyAssignment | None:
    row = connection.execute(
        f"{_MY_ASSIGNMENT_SELECT}"
        " WHERE a.task_id = ? AND a.person_id = ? AND a.cancelled = 0"
        " ORDER BY a.id DESC LIMIT 1",
        (task_id, person_id),
    ).fetchone()
    if row is None:
        return None
    return _my_assignment(row)


def _optional_int(value: object) -> int | None:
    return None if value is None else int(str(value))


def _summary(
    row: sqlite3.Row, *, my_assignment: MyAssignment | None = None
) -> TaskSummary:
    return TaskSummary(
        id=int(row["id"]),
        task_type=str(row["task_type"]),
        source_vertical_id=_optional_int(row["source_vertical_id"]),
        responsible_vertical_id=_optional_int(row["responsible_vertical_id"]),
        creator_id=int(row["creator_id"]),
        creator_role=str(row["creator_role"]),
        description=str(row["description"]),
        assignment_mode=str(row["assignment_mode"]),
        people_needed=(
            None if row["people_needed"] is None else int(row["people_needed"])
        ),
        people_needed_unlimited=bool(int(row["people_needed_unlimited"])),
        cancellation=str(row["cancellation"]),
        version=int(row["version"]),
        accepted_count=int(row["accepted_count"]),
        completed_count=int(row["completed_count"]),
        proposal_id=(
            None if row["proposal_id"] is None else int(row["proposal_id"])
        ),
        origin=str(row["origin"]),
        my_assignment=my_assignment,
        escalation=(
            None
            if row["escalation_id"] is None
            else EscalationSummary(
                id=int(row["escalation_id"]),
                title=str(row["escalation_title"]),
                description=row["escalation_description"],
                status=str(row["escalation_status"]),
                raised_at=str(row["escalation_raised_at"]),
                updated_at=str(row["escalation_updated_at"]),
            )
        ),
        approval_state=str(row["approval_state"]),
        updated_at=None if row["updated_at"] is None else str(row["updated_at"]),
        approval_request_id=_optional_int(row["approval_request_id"]),
        declined=bool(row["declined"]),
    )


def visible_tasks(
    connection: sqlite3.Connection,
    *,
    viewer_person_id: int,
    include_cancelled: bool = False,
    include_hidden: bool = False,
    scope: str | None = None,
) -> tuple[TaskSummary, ...]:
    actor = _require_actor(
        connection,
        viewer_person_id,
        operation=OPERATION_TASK_VIEW,
        subject_id=None,
    )
    if include_hidden and _role(actor) != "admin":
        _deny_and_raise(
            connection,
            viewer_person_id,
            operation=OPERATION_TASK_VIEW,
            subject_id=None,
            reason=REASON_NOT_ADMIN,
        )
    parameters: list[object]
    if scope == "created":
        clauses, parameters = ["t.creator_id = ?"], [viewer_person_id]
    else:
        clauses, parameters = _visibility_clauses(
            connection,
            actor,
            viewer_person_id=viewer_person_id,
            include_cancelled=include_cancelled or scope is not None,
            include_hidden=include_hidden,
        )
        if scope == "assigned":
            clauses.append(
                "(EXISTS (SELECT 1 FROM task_assignee a WHERE a.task_id = t.id"
                " AND a.person_id = ? AND a.agreement != 'DENIED' AND a.cancelled = 0)"
                " OR EXISTS (SELECT 1 FROM task_delegation d WHERE d.task_id = t.id"
                " AND d.delegated_to_person_id = ? AND d.agreement != 'DENIED'"
                " AND d.cancelled = 0))"
            )
            parameters.extend([viewer_person_id, viewer_person_id])
        elif scope == "delegated":
            clauses.append(
                "EXISTS (SELECT 1 FROM task_delegation d WHERE d.task_id = t.id"
                " AND d.delegated_by_person_id = ?)"
            )
            parameters.append(viewer_person_id)
    rows = connection.execute(
        f"{_SUMMARY_SELECT} WHERE {' AND '.join(clauses)} ORDER BY t.id",
        parameters,
    ).fetchall()
    assignments = (
        _my_assignments_for_caller(connection, viewer_person_id) if rows else {}
    )
    return tuple(
        _summary(row, my_assignment=assignments.get(int(row["id"])))
        for row in rows
    )


def get_task_summary(
    connection: sqlite3.Connection,
    task_id: int,
    *,
    viewer_person_id: int,
    include_cancelled: bool = False,
) -> TaskSummary:
    actor = _require_actor(
        connection,
        viewer_person_id,
        operation=OPERATION_TASK_VIEW,
        subject_id=task_id,
    )
    clauses, parameters = _visibility_clauses(
        connection,
        actor,
        viewer_person_id=viewer_person_id,
        include_cancelled=include_cancelled,
        include_hidden=False,
    )
    row = connection.execute(
        f"{_SUMMARY_SELECT} WHERE t.id = ? AND {' AND '.join(clauses)}",
        (task_id, *parameters),
    ).fetchone()
    if row is None:
        raise TaskNotFoundError(f"task {task_id} not found")
    return _summary(
        row,
        my_assignment=_my_assignment_for_caller(
            connection, task_id, viewer_person_id
        ),
    )


def get_created_task_summary(
    connection: sqlite3.Connection,
    task_id: int,
    *,
    creator_person_id: int,
) -> TaskSummary:
    _require_actor(
        connection,
        creator_person_id,
        operation=OPERATION_TASK_VIEW,
        subject_id=task_id,
    )
    row = connection.execute(
        f"{_SUMMARY_SELECT} WHERE t.id = ? AND t.creator_id = ?",
        (task_id, creator_person_id),
    ).fetchone()
    if row is None:
        raise TaskNotFoundError(f"task {task_id} not found")
    return _summary(
        row,
        my_assignment=_my_assignment_for_caller(
            connection, task_id, creator_person_id
        ),
    )


def task_history(
    connection: sqlite3.Connection,
    task_id: int,
    *,
    viewer_person_id: int,
) -> tuple[TaskHistoryEntry, ...]:
    get_task_summary(
        connection, task_id, viewer_person_id=viewer_person_id,
        include_cancelled=True,
    )
    rows = connection.execute(
        "SELECT id, task_id, field_name, old_value, new_value, changed_at,"
        " actor_person_id, actor_role, actor_vertical_id, reason"
        " FROM task_history WHERE task_id = ? ORDER BY changed_at, id",
        (task_id,),
    ).fetchall()
    return tuple(
        TaskHistoryEntry(
            id=int(row["id"]),
            task_id=int(row["task_id"]),
            field_name=str(row["field_name"]),
            old_value=row["old_value"],
            new_value=row["new_value"],
            changed_at=str(row["changed_at"]),
            actor_person_id=int(row["actor_person_id"]),
            actor_role=str(row["actor_role"]),
            actor_vertical_id=_optional_int(row["actor_vertical_id"]),
            reason=str(row["reason"]),
        )
        for row in rows
    )


def _live_task_row(
    connection: sqlite3.Connection, task_id: int
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM task WHERE id = ?"
        " AND approval_state IN ('NOT_REQUIRED', 'APPROVED')"
        " AND cancellation = 'ACTIVE'",
        (task_id,),
    ).fetchone()


def _task_vertical_ids(task: sqlite3.Row) -> list[int]:
    ids: list[int] = []
    for column in ("responsible_vertical_id", "source_vertical_id"):
        value = task[column]
        if value is not None and int(value) not in ids:
            ids.append(int(value))
    return ids


def _is_member(
    connection: sqlite3.Connection, person_id: int, vertical_id: int
) -> bool:
    row = connection.execute(
        "SELECT 1 FROM person_vertical WHERE person_id = ? AND vertical_id = ?",
        (person_id, vertical_id),
    ).fetchone()
    return row is not None


def _member_of_any(
    connection: sqlite3.Connection, person_id: int, vertical_ids: list[int]
) -> bool:
    return any(_is_member(connection, person_id, vid) for vid in vertical_ids)


def _delegation_participant(
    connection: sqlite3.Connection, task_id: int, person_id: int
) -> bool:
    row = connection.execute(
        "SELECT 1 FROM task_delegation WHERE task_id = ? AND ("
        "original_creator_id = ? OR original_assignee_id = ?"
        " OR delegated_by_person_id = ? OR delegated_to_person_id = ?)"
        " LIMIT 1",
        (task_id, person_id, person_id, person_id, person_id),
    ).fetchone()
    return row is not None


def _may_read_progress(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    actor: sqlite3.Row,
    viewer_person_id: int,
) -> bool:
    role = _role(actor)
    if role == "admin":
        return True
    task_id = int(task["id"])
    if int(task["creator_id"]) == viewer_person_id:
        return True
    if _active_assignment(connection, task_id, viewer_person_id) is not None:
        return True
    if _delegation_participant(connection, task_id, viewer_person_id):
        return True
    if role == "head":
        vertical_ids = _task_vertical_ids(task)
        if _member_of_any(connection, viewer_person_id, vertical_ids):
            return True
    return False


def task_progress(
    connection: sqlite3.Connection,
    task_id: int,
    *,
    viewer_person_id: int,
    include_created: bool = False,
) -> TaskProgress:
    actor = _require_actor(
        connection,
        viewer_person_id,
        operation=OPERATION_TASK_PROGRESS,
        subject_id=task_id,
    )
    task = _live_task_row(connection, task_id)
    if task is None and include_created:
        task = connection.execute(
            "SELECT * FROM task WHERE id = ? AND creator_id = ?",
            (task_id, viewer_person_id),
        ).fetchone()
    if task is None:
        raise TaskNotFoundError(f"task {task_id} not found")
    if not _may_read_progress(connection, task, actor, viewer_person_id):
        _deny_and_raise(
            connection,
            viewer_person_id,
            operation=OPERATION_TASK_PROGRESS,
            subject_id=task_id,
            reason=REASON_NOT_TASK_VIEWER,
        )
    rows = connection.execute(
        "SELECT a.person_id, p.name, a.agreement, a.work_status, a.cancelled"
        " FROM task_assignee AS a JOIN person AS p ON p.id = a.person_id"
        " WHERE a.task_id = ? ORDER BY a.id",
        (task_id,),
    ).fetchall()
    assignees = tuple(
        TaskAssigneeProgress(
            person_id=int(row["person_id"]),
            name=str(row["name"]),
            agreement=str(row["agreement"]),
            work_status=str(row["work_status"]),
            cancelled=bool(int(row["cancelled"])),
        )
        for row in rows
    )
    return TaskProgress(
        task_id=task_id,
        people_needed=(
            None if task["people_needed"] is None else int(task["people_needed"])
        ),
        accepted_count=sum(
            1
            for a in assignees
            if a.agreement == "ACCEPTED" and not a.cancelled
        ),
        completed_count=sum(
            1
            for a in assignees
            if a.work_status == "COMPLETED" and not a.cancelled
        ),
        assignees=assignees,
    )

def _now() -> str:
    return datetime.now(UTC).isoformat()


def _actor_vertical_id(
    connection: sqlite3.Connection,
    actor_person_id: int,
    task: sqlite3.Row | None,
) -> int | None:
    rows = connection.execute(
        "SELECT vertical_id FROM person_vertical WHERE person_id = ?"
        " ORDER BY vertical_id",
        (actor_person_id,),
    ).fetchall()
    vertical_ids = [int(row["vertical_id"]) for row in rows]
    if task is not None:
        for candidate in _task_vertical_ids(task):
            if candidate in vertical_ids:
                return candidate
    return vertical_ids[0] if vertical_ids else None


def _record_history(
    connection: sqlite3.Connection,
    *,
    task_id: int,
    field_name: str,
    old_value: object,
    new_value: object,
    actor: sqlite3.Row,
    task: sqlite3.Row | None,
    reason: str,
    changed_at: str,
) -> int:
    cursor = connection.execute(
        "INSERT INTO task_history (task_id, field_name, old_value, new_value,"
        " changed_at, actor_person_id, actor_model_id, actor_model_version,"
        " actor_role, actor_vertical_id, reason)"
        " VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, ?)",
        (
            task_id,
            field_name,
            None if old_value is None else str(old_value),
            None if new_value is None else str(new_value),
            changed_at,
            int(actor["id"]),
            str(actor["role"]),
            _actor_vertical_id(connection, int(actor["id"]), task),
            reason,
        ),
    )
    return int(cursor.lastrowid or 0)


def _notify(
    connection: sqlite3.Connection,
    *,
    event_type: str,
    task_id: int,
    recipient_person_id: int,
    created_at: str,
    history_id: int | None = None,
) -> bool:
    return stage_notification(
        connection,
        event_type=event_type,
        recipient_person_id=recipient_person_id,
        dedupe_key=(task_assignee_key(event_type, task_id, recipient_person_id)
                    if history_id is None else festival_task_event_key(
                        event_type, task_id, recipient_person_id, history_id
                    )),
        created_at=created_at,
        task_id=task_id,
        task_history_id=history_id,
    )


def _active_assignee_person_ids(
    connection: sqlite3.Connection, task_id: int
) -> tuple[int, ...]:
    rows = connection.execute(
        "SELECT person_id FROM task_assignee WHERE task_id = ? AND cancelled = 0"
        " AND agreement != 'DENIED' ORDER BY id",
        (task_id,),
    ).fetchall()
    return tuple(dict.fromkeys(int(row["person_id"]) for row in rows))


def _active_assignment(
    connection: sqlite3.Connection, task_id: int, person_id: int
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM task_assignee WHERE task_id = ? AND person_id = ?"
        " AND agreement != 'DENIED' AND cancelled = 0"
        " ORDER BY id DESC LIMIT 1",
        (task_id, person_id),
    ).fetchone()


def _creator_role(connection: sqlite3.Connection, task: sqlite3.Row) -> str:
    row = connection.execute(
        "SELECT role FROM person WHERE id = ?", (int(task["creator_id"]),)
    ).fetchone()
    if row is None:
        return ""
    return str(row["role"]).strip().casefold()


def _require_task_owner(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    actor: sqlite3.Row,
    actor_person_id: int,
) -> None:
    """The creator, Admin or authorized responsible Head (FR-TSK-16/17)."""
    if _is_admin(actor):
        return
    if int(task["creator_id"]) == actor_person_id:
        return
    vertical_id = _optional_int(task["responsible_vertical_id"])
    if (
        _role(actor) == "head"
        and _creator_role(connection, task) not in {"fc", "fco"}
        and vertical_id is not None
        and _is_member(connection, actor_person_id, vertical_id)
    ):
        return
    raise TaskAuthorizationError(REASON_NOT_TASK_OWNER)


def _require_edit_or_reassign_owner(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    actor: sqlite3.Row,
    actor_person_id: int,
) -> None:
    _require_task_owner(connection, task, actor, actor_person_id)
    if _is_admin(actor):
        return
    if _creator_role(connection, task) == "fc" or _role(actor) == "fc":
        raise TaskAuthorizationError(REASON_NOT_TASK_OWNER)


def _current_summary(connection: sqlite3.Connection, task_id: int) -> TaskSummary:
    row = connection.execute(
        f"{_SUMMARY_SELECT} WHERE t.id = ?", (task_id,)
    ).fetchone()
    if row is None:
        raise TaskNotFoundError(f"task {task_id} not found")
    return _summary(row)


def _record_stale_history(
    connection: sqlite3.Connection,
    task_id: int,
    actor: sqlite3.Row,
    error: StaleTaskVersionError,
) -> None:
    task = _live_task_row(connection, task_id)
    with transaction(connection):
        _record_history(
            connection,
            task_id=task_id,
            field_name="version",
            old_value=error.expected,
            new_value=error.current,
            actor=actor,
            task=task,
            reason="STALE_EDIT",
            changed_at=_now(),
        )


def claim_open_task(
    connection: sqlite3.Connection, task_id: int, actor_person_id: int
) -> int:
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_TASK_CLAIM,
        subject_id=task_id,
    )
    try:
        with transaction(connection):
            task = _live_task_row(connection, task_id)
            if task is None:
                raise TaskNotFoundError(f"task {task_id} not found")
            if _role(actor) != "volunteer":
                raise TaskAuthorizationError(REASON_NOT_VOLUNTEER)
            responsible = task["responsible_vertical_id"]
            if responsible is not None and not _is_member(
                connection, actor_person_id, int(responsible)
            ):
                raise TaskAuthorizationError(REASON_NOT_IN_VERTICAL)
            if str(task["assignment_mode"]) != "OPEN":
                raise TaskStateError("NOT_OPEN")
            if _active_assignment(connection, task_id, actor_person_id) is not None:
                raise TaskStateError("ALREADY_JOINED")
            if _is_active_delegate(connection, task_id, actor_person_id):
                raise TaskStateError("ALREADY_ASSIGNED")
            if task["people_needed"] is not None:
                count_row = _require_count_row(
                    connection.execute(
                        "SELECT COUNT(*) AS n FROM task_assignee WHERE task_id = ?"
                        " AND agreement = 'ACCEPTED' AND cancelled = 0",
                        (task_id,),
                    ).fetchone()
                )
                if int(count_row["n"]) >= int(task["people_needed"]):
                    raise TaskCapacityError("task is full")
            now = _now()
            cursor = connection.execute(
                "INSERT INTO task_assignee (task_id, person_id, agreement,"
                " agreed_at, work_status, cancelled, added_at)"
                " VALUES (?, ?, 'ACCEPTED', ?, 'NOT_STARTED', 0, ?)",
                (task_id, actor_person_id, now, now),
            )
            connection.execute(
                "UPDATE task SET updated_at = ? WHERE id = ?", (now, task_id)
            )
            _record_history(
                connection,
                task_id=task_id,
                field_name="agreement",
                old_value=None,
                new_value="ACCEPTED",
                actor=actor,
                task=task,
                reason="CLAIM",
                changed_at=now,
            )
            _notify(
                connection,
                event_type=EVENT_ASSIGNEE_ACCEPTED,
                task_id=task_id,
                recipient_person_id=int(task["creator_id"]),
                created_at=now,
            )
            return int(cursor.lastrowid or 0)
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_TASK_CLAIM,
            subject_id=task_id,
            reason=error.reason,
        )


def set_agreement(
    connection: sqlite3.Connection,
    task_id: int,
    actor_person_id: int,
    assignee_person_id: int,
    agreement: str,
    *, now: str | None = None,
) -> None:
    if agreement not in ("ACCEPTED", "DENIED"):
        raise InvalidAgreementError(agreement)
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_TASK_AGREEMENT,
        subject_id=task_id,
    )
    on_behalf = actor_person_id != assignee_person_id
    try:
        with transaction(connection):
            task = _live_task_row(connection, task_id)
            if task is None:
                raise TaskNotFoundError(f"task {task_id} not found")
            if on_behalf and not _is_admin(actor):
                raise TaskAuthorizationError(REASON_NOT_ASSIGNEE)
            row = _active_assignment(connection, task_id, assignee_person_id)
            if row is None:
                denied_row = connection.execute(
                    "SELECT 1 FROM task_assignee WHERE task_id = ? AND person_id = ?"
                    " AND agreement = 'DENIED'",
                    (task_id, assignee_person_id),
                ).fetchone()
                raise TaskStateError(
                    "ALREADY_DENIED" if denied_row is not None else "NOT_ASSIGNED"
                )
            if str(row["agreement"]) != "AWAITING":
                current = str(row["agreement"])
                if current == agreement:
                    raise TaskStateError("NO_CHANGE")
                raise TaskStateError("ALREADY_DECIDED")
            now = now or _now()
            connection.execute(
                "UPDATE task_assignee SET agreement = ?, agreed_at = ? WHERE id = ?",
                (agreement, now, int(row["id"])),
            )
            connection.execute(
                "UPDATE task SET updated_at = ? WHERE id = ?", (now, task_id)
            )
            _record_history(
                connection,
                task_id=task_id,
                field_name="agreement",
                old_value="AWAITING",
                new_value=agreement,
                actor=actor,
                task=task,
                reason="ADMIN_ON_BEHALF" if on_behalf else "SELF_ACTION",
                changed_at=now,
            )
            _notify(
                connection,
                event_type=(
                    EVENT_ASSIGNEE_ACCEPTED
                    if agreement == "ACCEPTED"
                    else EVENT_ASSIGNEE_DENIED
                ),
                task_id=task_id,
                recipient_person_id=int(task["creator_id"]),
                created_at=now,
            )
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_TASK_AGREEMENT,
            subject_id=task_id,
            reason=error.reason,
        )


def update_work_status(
    connection: sqlite3.Connection,
    task_id: int,
    actor_person_id: int,
    status: str,
    *,
    assignee_person_id: int | None = None,
    now: str | None = None,
) -> None:
    target_person_id = (
        actor_person_id if assignee_person_id is None else assignee_person_id
    )
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_TASK_STATUS,
        subject_id=task_id,
    )
    override = target_person_id != actor_person_id
    try:
        with transaction(connection):
            task = _live_task_row(connection, task_id)
            if task is None:
                raise TaskNotFoundError(f"task {task_id} not found")
            if override and not _is_admin(actor):
                raise TaskAuthorizationError(REASON_NOT_ASSIGNEE)
            row = connection.execute(
                "SELECT * FROM task_assignee WHERE task_id = ? AND person_id = ?"
                " AND agreement = 'ACCEPTED' AND cancelled = 0"
                " ORDER BY id DESC LIMIT 1",
                (task_id, target_person_id),
            ).fetchone()
            if row is None:
                raise TaskStateError("NOT_ACCEPTED")
            current = str(row["work_status"])
            if status == current:
                raise TaskStateError("NO_CHANGE")
            if current == "COMPLETED":
                raise TaskStateError("COMPLETED_FINAL")
            if (current, status) not in (
                ("NOT_STARTED", "IN_PROGRESS"),
                ("IN_PROGRESS", "COMPLETED"),
            ):
                raise TaskStateError("INVALID_TRANSITION")
            if status == "COMPLETED" and _task_assignee_has_incomplete_downstream(
                connection, task_id, target_person_id
            ):
                raise TaskStateError("DOWNSTREAM_INCOMPLETE")
            now = now or _now()
            connection.execute(
                "UPDATE task_assignee SET work_status = ? WHERE id = ?",
                (status, int(row["id"])),
            )
            connection.execute(
                "UPDATE task SET updated_at = ? WHERE id = ?", (now, task_id)
            )
            history_id = _record_history(
                connection,
                task_id=task_id,
                field_name="work_status",
                old_value=current,
                new_value=status,
                actor=actor,
                task=task,
                reason="ADMIN_OVERRIDE" if override else "STATUS_UPDATE",
                changed_at=now,
            )
            if task["task_type"] == "FESTIVAL" or status == "COMPLETED":
                festival = task["task_type"] == "FESTIVAL"
                _notify(
                    connection,
                    event_type=(
                        EVENT_FESTIVAL_TASK_STATUS_CHANGED if festival else EVENT_WORK_COMPLETED
                    ),
                    task_id=task_id,
                    recipient_person_id=int(task["creator_id"]),
                    created_at=now,
                    history_id=history_id if festival else None,
                )
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_TASK_STATUS,
            subject_id=task_id,
            reason=error.reason,
        )


def _clean_description(value: object) -> str:
    if not isinstance(value, str):
        raise TaskStateError("INVALID_DESCRIPTION")
    cleaned = value.strip()
    if not cleaned:
        raise TaskStateError("INVALID_DESCRIPTION")
    return cleaned


def _normalized_attributes(
    value: object,
) -> tuple[tuple[str, str | None], ...]:
    if value is None:
        return ()
    if not isinstance(value, (tuple, list)):
        raise TaskStateError("INVALID_ATTRIBUTE")
    pairs: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise TaskStateError("INVALID_ATTRIBUTE")
        key, raw_value = item
        if not isinstance(key, str) or not key.strip():
            raise TaskStateError("INVALID_ATTRIBUTE")
        clean_key = key.strip()
        if clean_key in seen:
            raise TaskStateError("DUPLICATE_ATTRIBUTE")
        seen.add(clean_key)
        pairs.append((clean_key, None if raw_value is None else str(raw_value)))
    return tuple(pairs)


def _plan_edit(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    task_id: int,
    changes: TaskEdit,
) -> tuple[
    dict[str, object],
    list[tuple[str, object, object]],
    tuple[tuple[str, str | None], ...] | None,
]:
    updates: dict[str, object] = {}
    history: list[tuple[str, object, object]] = []
    attributes: tuple[tuple[str, str | None], ...] | None = None

    if changes.description is not _MISSING:
        description = _clean_description(changes.description)
        if description != str(task["description"]):
            updates["description"] = description
            history.append(("description", str(task["description"]), description))
    if changes.people_needed is not _MISSING:
        if str(task["assignment_mode"]) != "OPEN":
            raise TaskStateError("NOT_OPEN")
        if bool(int(task["people_needed_unlimited"])):
            raise TaskStateError("UNLIMITED_CAPACITY")
        value = changes.people_needed
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise TaskStateError("INVALID_PEOPLE_NEEDED")
        count_row = _require_count_row(
            connection.execute(
                "SELECT COUNT(*) AS n FROM task_assignee WHERE task_id = ?"
                " AND agreement = 'ACCEPTED' AND cancelled = 0",
                (task_id,),
            ).fetchone()
        )
        if value < int(count_row["n"]):
            raise TaskStateError("CAPACITY_BELOW_ACCEPTED")
        current = task["people_needed"]
        if current is None or int(current) != value:
            updates["people_needed"] = value
            history.append(
                ("people_needed", None if current is None else int(current), value)
            )
    if changes.attributes is not _MISSING:
        attributes = _normalized_attributes(changes.attributes)
        rows = connection.execute(
            "SELECT attr_key, attr_value FROM task_attribute WHERE task_id = ?",
            (task_id,),
        ).fetchall()
        current_attributes = {
            str(row["attr_key"]): (
                None if row["attr_value"] is None else str(row["attr_value"])
            )
            for row in rows
        }
        replacement = dict(attributes)
        if current_attributes != replacement:
            for key in sorted(set(current_attributes) | set(replacement)):
                old_value = current_attributes.get(key, _MISSING)
                new_value = replacement.get(key, _MISSING)
                if old_value is _MISSING and new_value is _MISSING:
                    continue
                if old_value != new_value:
                    history.append(
                        (
                            f"attribute:{key}",
                            None if old_value is _MISSING else old_value,
                            None if new_value is _MISSING else new_value,
                        )
                    )
        else:
            attributes = None
    return updates, history, attributes


def edit_task(
    connection: sqlite3.Connection,
    task_id: int,
    actor_person_id: int,
    expected_version: int,
    changes: TaskEdit,
) -> int:
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_TASK_EDIT,
        subject_id=task_id,
    )
    try:
        with transaction(connection):
            task = _live_task_row(connection, task_id)
            if task is None:
                raise TaskNotFoundError(f"task {task_id} not found")
            _require_edit_or_reassign_owner(connection, task, actor, actor_person_id)
            current_version = int(task["version"])
            if expected_version != current_version:
                raise StaleTaskVersionError(
                    expected_version,
                    current_version,
                    _current_summary(connection, task_id),
                )
            updates, history, attributes = _plan_edit(
                connection, task, task_id, changes
            )
            if not updates and not history and attributes is None:
                raise TaskStateError("NO_CHANGE")
            now = _now()
            if "description" in updates:
                connection.execute(
                    "UPDATE task SET description = ? WHERE id = ?",
                    (updates["description"], task_id),
                )
            if "people_needed" in updates:
                connection.execute(
                    "UPDATE task SET people_needed = ? WHERE id = ?",
                    (updates["people_needed"], task_id),
                )
            if attributes is not None:
                connection.execute(
                    "DELETE FROM task_attribute WHERE task_id = ?", (task_id,)
                )
                connection.executemany(
                    "INSERT INTO task_attribute (task_id, attr_key, attr_value)"
                    " VALUES (?, ?, ?)",
                    [(task_id, key, value) for key, value in attributes],
                )
            connection.execute(
                "UPDATE task SET version = version + 1, updated_at = ? WHERE id = ?",
                (now, task_id),
            )
            for field_name, old_value, new_value in history:
                _record_history(
                    connection,
                    task_id=task_id,
                    field_name=field_name,
                    old_value=old_value,
                    new_value=new_value,
                    actor=actor,
                    task=task,
                    reason="EDIT",
                    changed_at=now,
                )
            for person_id in _active_assignee_person_ids(connection, task_id):
                _notify(
                    connection,
                    event_type=EVENT_TASK_EDITED,
                    task_id=task_id,
                    recipient_person_id=person_id,
                    created_at=now,
                )
            return current_version + 1
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_TASK_EDIT,
            subject_id=task_id,
            reason=error.reason,
        )
    except StaleTaskVersionError as error:
        _record_stale_history(connection, task_id, actor, error)
        raise


def _validate_reassign_assignee(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    actor: sqlite3.Row,
    actor_person_id: int,
    person_id: int,
) -> None:
    person = connection.execute(
        "SELECT id, active, role FROM person WHERE id = ?", (person_id,)
    ).fetchone()
    if person is None:
        raise TaskStateError("ASSIGNEE_NOT_FOUND")
    if int(person["active"]) != 1:
        raise TaskStateError("ASSIGNEE_INACTIVE")
    target_role = str(person["role"]).strip().casefold()
    creator_id = int(task["creator_id"])
    creator_role = _creator_role(connection, task)
    task_type = str(task["task_type"])
    vertical_ids = _task_vertical_ids(task)

    def allowed(roles: set[str]) -> None:
        if target_role not in roles:
            raise TaskStateError("ASSIGNEE_ROLE_NOT_ALLOWED")

    if _is_admin(actor) and creator_role not in ("fc", "fco", "head", "ah"):
        allowed({"head", "ah", "volunteer"})
        return
    if creator_role == "fc":
        allowed({"head", "fco"})
        return
    if creator_role == "fco":
        allowed({"head", "ah", "volunteer"})
        if vertical_ids and not _member_of_any(connection, person_id, vertical_ids):
            raise TaskStateError("ASSIGNEE_ROLE_NOT_ALLOWED")
        return
    if creator_role == "head":
        if task_type == "CROSS_VERTICAL":
            allowed({"head", "ah"})
            responsible = task["responsible_vertical_id"]
            if responsible is None or not _is_member(
                connection, person_id, int(responsible)
            ):
                raise TaskStateError("ASSIGNEE_ROLE_NOT_ALLOWED")
            return
        allowed({"ah", "volunteer"})
        if vertical_ids:
            if not _member_of_any(connection, person_id, vertical_ids):
                raise TaskStateError("ASSIGNEE_ROLE_NOT_ALLOWED")
        else:
            creator_verticals = connection.execute(
                "SELECT vertical_id FROM person_vertical WHERE person_id = ?",
                (creator_id,),
            ).fetchall()
            ids = [int(r["vertical_id"]) for r in creator_verticals]
            if not ids or not _member_of_any(connection, person_id, ids):
                raise TaskStateError("ASSIGNEE_ROLE_NOT_ALLOWED")
        return
    if creator_role == "ah":
        if task_type == "CROSS_VERTICAL":
            allowed({"ah"})
            responsible = task["responsible_vertical_id"]
            if responsible is None or not _is_member(
                connection, person_id, int(responsible)
            ):
                raise TaskStateError("ASSIGNEE_ROLE_NOT_ALLOWED")
            return
        allowed({"volunteer"})
        vertical_ids = vertical_ids or [
            int(r["vertical_id"])
            for r in connection.execute(
                "SELECT vertical_id FROM person_vertical WHERE person_id = ?",
                (creator_id,),
            ).fetchall()
        ]
        if not vertical_ids:
            raise TaskStateError("ASSIGNEE_ROLE_NOT_ALLOWED")
        placeholders = ",".join("?" for _ in vertical_ids)
        row = connection.execute(
            "SELECT 1 FROM person_vertical WHERE person_id = ?"
            " AND reports_to = ? AND vertical_id IN (" + placeholders + ")",
            (person_id, creator_id, *vertical_ids),
        ).fetchone()
        if row is None:
            raise TaskStateError("ASSIGNEE_ROLE_NOT_ALLOWED")
        return
    # Legacy/Admin-created tasks: preserve active non-FC/FCO pool.
    allowed({"head", "ah", "volunteer"})
    if _is_admin(actor) and person_id == actor_person_id:
        return


def reassign_task(
    connection: sqlite3.Connection,
    task_id: int,
    actor_person_id: int,
    expected_version: int,
    *,
    add: tuple[int, ...] = (),
    remove: tuple[int, ...] = (),
) -> int:
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_TASK_REASSIGN,
        subject_id=task_id,
    )
    add_ids = tuple(dict.fromkeys(int(person) for person in add))
    remove_ids = tuple(dict.fromkeys(int(person) for person in remove))
    if len(add_ids) != len(add):
        raise TaskStateError("DUPLICATE_ASSIGNEE")
    try:
        with transaction(connection):
            task = _live_task_row(connection, task_id)
            if task is None:
                raise TaskNotFoundError(f"task {task_id} not found")
            _require_edit_or_reassign_owner(connection, task, actor, actor_person_id)
            current_version = int(task["version"])
            if expected_version != current_version:
                raise StaleTaskVersionError(
                    expected_version,
                    current_version,
                    _current_summary(connection, task_id),
                )
            removals: list[tuple[int, int]] = []
            for person_id in remove_ids:
                row = _active_assignment(connection, task_id, person_id)
                if row is None:
                    raise TaskStateError("NOT_ASSIGNED")
                if row["work_status"] == "COMPLETED":
                    raise TaskStateError("COMPLETED_FINAL")
                removals.append((int(row["id"]), person_id))
            additions: list[int] = []
            for person_id in add_ids:
                _validate_reassign_assignee(
                    connection, task, actor, actor_person_id, person_id
                )
                if (
                    person_id not in remove_ids
                    and _active_assignment(connection, task_id, person_id) is not None
                ) or _is_active_delegate(connection, task_id, person_id):
                    raise TaskStateError("ALREADY_ASSIGNED")
                additions.append(person_id)
            if not removals and not additions:
                raise TaskStateError("NO_CHANGE")
            now = _now()
            for row_id, person_id in removals:
                connection.execute(
                    "UPDATE task_assignee SET cancelled = 1 WHERE id = ?",
                    (row_id,),
                )
                _cancel_delegations_for_removed_assignee(
                    connection,
                    assignment_id=row_id,
                    actor=actor,
                    task=task,
                    reason="ASSIGNEE_REMOVED",
                    now=now,
                )
                _record_history(
                    connection,
                    task_id=task_id,
                    field_name="assignee",
                    old_value=person_id,
                    new_value="REMOVED",
                    actor=actor,
                    task=task,
                    reason="REASSIGN",
                    changed_at=now,
                )
            for person_id in additions:
                connection.execute(
                    "INSERT INTO task_assignee (task_id, person_id, agreement,"
                    " agreed_at, work_status, cancelled, added_at,"
                    " assigned_by_person_id)"
                    " VALUES (?, ?, 'AWAITING', NULL, 'NOT_STARTED', 0, ?, ?)",
                    (task_id, person_id, now, actor_person_id),
                )
                _record_history(
                    connection,
                    task_id=task_id,
                    field_name="assignee",
                    old_value=None,
                    new_value=person_id,
                    actor=actor,
                    task=task,
                    reason="REASSIGN",
                    changed_at=now,
                )
            connection.execute(
                "UPDATE task SET version = version + 1, updated_at = ? WHERE id = ?",
                (now, task_id),
            )
            for person_id in dict.fromkeys((*remove_ids, *add_ids)):
                _notify(
                    connection,
                    event_type=EVENT_TASK_REASSIGNED,
                    task_id=task_id,
                    recipient_person_id=person_id,
                    created_at=now,
                )
            return current_version + 1
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_TASK_REASSIGN,
            subject_id=task_id,
            reason=error.reason,
        )
    except StaleTaskVersionError as error:
        _record_stale_history(connection, task_id, actor, error)
        raise


def _cancel_live_task(
    connection: sqlite3.Connection,
    *,
    task_id: int,
    task: sqlite3.Row,
    actor: sqlite3.Row,
    reason: str,
    now: str,
) -> None:
    all_rows = connection.execute(
        "SELECT id, person_id, agreement, work_status FROM task_assignee"
        " WHERE task_id = ? AND cancelled = 0",
        (task_id,),
    ).fetchall()
    if all_rows and all(
        str(row["agreement"]) == "ACCEPTED"
        and str(row["work_status"]) == "COMPLETED"
        for row in all_rows
    ):
        raise TaskStateError("COMPLETED_FINAL")
    unfinished = [
        row
        for row in all_rows
        if str(row["work_status"]) in _CANCELLABLE_WORK_STATUSES
        or str(row["agreement"]) == "AWAITING"
    ]
    connection.execute(
        "UPDATE task SET cancellation = 'CANCELLED',"
        " version = version + 1, updated_at = ? WHERE id = ?",
        (now, task_id),
    )
    for row in unfinished:
        connection.execute(
            "UPDATE task_assignee SET cancelled = 1 WHERE id = ?",
            (int(row["id"]),),
        )
    _cancel_all_task_delegations(
        connection,
        task_id=task_id,
        actor=actor,
        task=task,
        reason=reason,
        now=now,
    )
    history_id = _record_history(
        connection,
        task_id=task_id,
        field_name="cancellation",
        old_value="ACTIVE",
        new_value="CANCELLED",
        actor=actor,
        task=task,
        reason=reason,
        changed_at=now,
    )
    for row in unfinished:
        festival = task["task_type"] == "FESTIVAL"
        _notify(
            connection,
            event_type=EVENT_FESTIVAL_TASK_STATUS_CHANGED if festival else EVENT_TASK_CANCELLED,
            task_id=task_id,
            recipient_person_id=int(row["person_id"]),
            created_at=now,
            history_id=history_id if festival else None,
        )


def cancel_task(
    connection: sqlite3.Connection,
    task_id: int,
    actor_person_id: int,
    reason: str,
    *, now: str | None = None,
) -> None:
    cleaned_reason = reason.strip()
    if not cleaned_reason:
        raise TaskStateError("REASON_REQUIRED")
    if len(cleaned_reason) > 1000:
        raise TaskStateError("REASON_TOO_LONG")
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_TASK_CANCEL,
        subject_id=task_id,
    )
    try:
        with transaction(connection):
            task = _live_task_row(connection, task_id)
            if task is None:
                raise TaskNotFoundError(f"task {task_id} not found")
            _require_task_owner(connection, task, actor, actor_person_id)
            _cancel_live_task(
                connection,
                task_id=task_id,
                task=task,
                actor=actor,
                reason=cleaned_reason,
                now=now or _now(),
            )
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_TASK_CANCEL,
            subject_id=task_id,
            reason=error.reason,
        )


def decline_head_task(
    connection: sqlite3.Connection,
    task_id: int,
    actor_person_id: int,
    reason: str,
) -> int | None:
    """Receiving Head declines a Head-created cross-vertical task (no auto-escalation)."""
    cleaned_reason = reason.strip()
    if not cleaned_reason:
        raise TaskStateError("REASON_REQUIRED")
    if len(cleaned_reason) > 1000:
        raise TaskStateError("REASON_TOO_LONG")
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_TASK_DECLINE,
        subject_id=task_id,
    )
    try:
        with transaction(connection):
            task = _live_task_row(connection, task_id)
            if task is None:
                raise TaskNotFoundError(f"task {task_id} not found")
            responsible = task["responsible_vertical_id"]
            if (
                _role(actor) != "head"
                or responsible is None
                or not _is_member(connection, actor_person_id, int(responsible))
            ):
                raise TaskAuthorizationError(REASON_NOT_RESPONSIBLE_HEAD)
            creator_history = connection.execute(
                "SELECT 1 FROM task_history WHERE task_id = ?"
                " AND field_name = 'TASK_CREATED'"
                " AND lower(trim(actor_role)) = 'head' LIMIT 1",
                (task_id,),
            ).fetchone()
            request_row = connection.execute(
                "SELECT 1 FROM approval_request WHERE task_id = ? LIMIT 1",
                (task_id,),
            ).fetchone()
            if (
                str(task["task_type"]) != "CROSS_VERTICAL"
                or task["source_vertical_id"] is None
                or int(task["source_vertical_id"]) == int(responsible)
                or str(task["approval_state"]) != "NOT_REQUIRED"
                or request_row is not None
                or creator_history is None
            ):
                raise TaskStateError("NOT_DECLINABLE")
            accepted = connection.execute(
                "SELECT 1 FROM task_assignee WHERE task_id = ?"
                " AND agreement = 'ACCEPTED' AND cancelled = 0 LIMIT 1",
                (task_id,),
            ).fetchone()
            if accepted is not None:
                raise TaskStateError("ALREADY_ACCEPTED")
            now = _now()
            _cancel_live_task(
                connection,
                task_id=task_id,
                task=task,
                actor=actor,
                reason=cleaned_reason,
                now=now,
            )
            _notify(
                connection,
                event_type=EVENT_TASK_DECLINED,
                task_id=task_id,
                recipient_person_id=int(task["creator_id"]),
                created_at=now,
            )
            return record_decline_on_escalation(
                connection, task_id=task_id, actor_person_id=actor_person_id,
                reason=cleaned_reason, now=now,
            )
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_TASK_DECLINE,
            subject_id=task_id,
            reason=error.reason,
        )

def _task_assignee_has_incomplete_downstream(
    connection: sqlite3.Connection, task_id: int, person_id: int
) -> bool:
    row = connection.execute(
        "SELECT 1 FROM task_delegation WHERE task_id = ?"
        " AND original_assignee_id = ? AND cancelled = 0"
        " AND agreement != 'DENIED' AND work_status != 'COMPLETED' LIMIT 1",
        (task_id, person_id),
    ).fetchone()
    return row is not None


def _delegation_has_incomplete_descendant(
    connection: sqlite3.Connection, delegation_id: int
) -> bool:
    row = connection.execute(
        "WITH RECURSIVE descendants(id) AS ("
        " SELECT id FROM task_delegation WHERE parent_delegation_id = ?"
        " UNION ALL"
        " SELECT c.id FROM task_delegation AS c"
        " JOIN descendants AS p ON c.parent_delegation_id = p.id)"
        " SELECT 1 FROM task_delegation AS d"
        " JOIN descendants AS x ON x.id = d.id"
        " WHERE d.cancelled = 0 AND d.agreement != 'DENIED'"
        " AND d.work_status != 'COMPLETED' LIMIT 1",
        (delegation_id,),
    ).fetchone()
    return row is not None


_DELEGATION_SELECT = (
    "SELECT d.*, byp.name AS delegated_by_name, byp.role AS delegated_by_role,"
    " top.name AS delegated_to_name, top.role AS delegated_to_role,"
    " (SELECT COUNT(*) FROM task_delegation AS c"
    "  WHERE c.parent_delegation_id = d.id AND c.cancelled = 0"
    "  AND c.agreement != 'DENIED' AND c.work_status != 'COMPLETED')"
    " AS active_child_count"
    " FROM task_delegation AS d"
    " JOIN person AS byp ON byp.id = d.delegated_by_person_id"
    " JOIN person AS top ON top.id = d.delegated_to_person_id"
)


def _delegation_summary(row: sqlite3.Row) -> DelegationSummary:
    return DelegationSummary(
        id=int(row["id"]),
        task_id=int(row["task_id"]),
        parent_delegation_id=_optional_int(row["parent_delegation_id"]),
        root_assignment_id=int(row["root_assignment_id"]),
        original_creator_id=int(row["original_creator_id"]),
        original_assignee_id=int(row["original_assignee_id"]),
        delegated_by_person_id=int(row["delegated_by_person_id"]),
        delegated_by_name=str(row["delegated_by_name"]),
        delegated_by_role=str(row["delegated_by_role"]),
        delegated_to_person_id=int(row["delegated_to_person_id"]),
        delegated_to_name=str(row["delegated_to_name"]),
        delegated_to_role=str(row["delegated_to_role"]),
        vertical_id=_optional_int(row["vertical_id"]),
        agreement=str(row["agreement"]),
        agreed_at=None if row["agreed_at"] is None else str(row["agreed_at"]),
        work_status=str(row["work_status"]),
        cancelled=bool(int(row["cancelled"])),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        client_request_id=(
            None if row["client_request_id"] is None else str(row["client_request_id"])
        ),
        reassigned_from_delegation_id=_optional_int(
            row["reassigned_from_delegation_id"]
        ),
        active_child_count=int(row["active_child_count"]),
    )


def _load_delegation(connection: sqlite3.Connection, delegation_id: int) -> sqlite3.Row:
    row = connection.execute(
        f"{_DELEGATION_SELECT} WHERE d.id = ?", (delegation_id,)
    ).fetchone()
    if row is None:
        raise DelegationNotFoundError(f"delegation {delegation_id} not found")
    return row


def _raw_delegation(
    connection: sqlite3.Connection, delegation_id: int
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM task_delegation WHERE id = ?", (delegation_id,)
    ).fetchone()


def _append_delegation_history(
    connection: sqlite3.Connection,
    *,
    delegation_id: int,
    task_id: int,
    field_name: str,
    old_value: object,
    new_value: object,
    actor: sqlite3.Row,
    task: sqlite3.Row | None,
    reason: str,
    changed_at: str,
) -> int:
    cursor = connection.execute(
        "INSERT INTO task_delegation_history (delegation_id, task_id, field_name,"
        " old_value, new_value, changed_at, actor_person_id, actor_role,"
        " actor_vertical_id, reason)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            delegation_id,
            task_id,
            field_name,
            None if old_value is None else str(old_value),
            None if new_value is None else str(new_value),
            changed_at,
            int(actor["id"]),
            str(actor["role"]),
            _actor_vertical_id(connection, int(actor["id"]), task),
            reason,
        ),
    )
    return int(cursor.lastrowid or 0)


def _notify_delegation(
    connection: sqlite3.Connection,
    *,
    event_type: str,
    task_id: int,
    delegation_id: int,
    recipient_person_id: int,
    history_id: int,
    created_at: str,
) -> bool:
    return stage_notification(
        connection,
        event_type=event_type,
        recipient_person_id=recipient_person_id,
        dedupe_key=delegation_event_key(
            event_type, task_id, delegation_id, recipient_person_id, history_id
        ),
        created_at=created_at,
        task_id=task_id,
    )


def _upstream_recipient_ids(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    delegation: sqlite3.Row,
) -> set[int]:
    recipients = {
        int(delegation["delegated_by_person_id"]),
        int(delegation["original_assignee_id"]),
        int(delegation["original_creator_id"]),
        int(task["creator_id"]),
    }
    current_id = delegation["parent_delegation_id"]
    seen: set[int] = set()
    while current_id is not None:
        parent_id = int(current_id)
        if parent_id in seen:
            break
        seen.add(parent_id)
        parent = _raw_delegation(connection, parent_id)
        if parent is None:
            break
        recipients.add(int(parent["delegated_by_person_id"]))
        recipients.add(int(parent["delegated_to_person_id"]))
        current_id = parent["parent_delegation_id"]
    return recipients


def _notify_upstream(
    connection: sqlite3.Connection,
    *,
    event_type: str,
    task: sqlite3.Row,
    delegation: sqlite3.Row,
    actor_person_id: int,
    history_id: int,
    created_at: str,
) -> None:
    for recipient_id in sorted(
        _upstream_recipient_ids(connection, task, delegation)
    ):
        if recipient_id == actor_person_id:
            continue
        _notify_delegation(
            connection,
            event_type=event_type,
            task_id=int(task["id"]),
            delegation_id=int(delegation["id"]),
            recipient_person_id=recipient_id,
            history_id=history_id,
            created_at=created_at,
        )


def _ancestor_person_ids(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    source_row: sqlite3.Row | None,
) -> set[int]:
    ids = {int(task["creator_id"])}
    if source_row is None:
        return ids
    ids.add(int(source_row["original_creator_id"]))
    ids.add(int(source_row["original_assignee_id"]))
    current: sqlite3.Row | None = source_row
    seen: set[int] = set()
    while current is not None:
        current_id = int(current["id"])
        if current_id in seen:
            break
        seen.add(current_id)
        ids.add(int(current["delegated_by_person_id"]))
        ids.add(int(current["delegated_to_person_id"]))
        parent_id = current["parent_delegation_id"]
        current = (
            _raw_delegation(connection, int(parent_id))
            if parent_id is not None
            else None
        )
    return ids


def _validate_delegation_recipient(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    delegator_person_id: int,
    delegator_role: str,
    recipient_person_id: int,
    source_row: sqlite3.Row | None,
) -> None:
    if recipient_person_id == delegator_person_id:
        raise DelegationStateError(REASON_SELF_DELEGATION)
    person = connection.execute(
        "SELECT id, role, active FROM person WHERE id = ?",
        (recipient_person_id,),
    ).fetchone()
    if person is None:
        raise DelegationStateError(REASON_RECIPIENT_NOT_FOUND)
    if int(person["active"]) != 1:
        raise DelegationStateError(REASON_RECIPIENT_INACTIVE)
    target_role = str(person["role"]).strip().casefold()
    vertical_ids = _delegation_scope(task, source_row)

    if delegator_role == "fc":
        if target_role not in ("head", "fco"):
            raise DelegationStateError(REASON_RECIPIENT_NOT_ALLOWED)
        return
    if delegator_role == "fco":
        if target_role not in ("head", "ah", "volunteer"):
            raise DelegationStateError(REASON_RECIPIENT_NOT_ALLOWED)
        if vertical_ids and not _member_of_any(
            connection, recipient_person_id, vertical_ids
        ):
            raise DelegationStateError(REASON_RECIPIENT_NOT_ALLOWED)
        return
    if delegator_role == "head":
        if target_role not in ("ah", "volunteer"):
            raise DelegationStateError(REASON_RECIPIENT_NOT_ALLOWED)
        delegator_verticals = _person_vertical_ids(connection, delegator_person_id)
        candidate = (
            [v for v in delegator_verticals if v in vertical_ids]
            if vertical_ids
            else list(delegator_verticals)
        )
        if not candidate or not _member_of_any(
            connection, recipient_person_id, candidate
        ):
            raise DelegationStateError(REASON_RECIPIENT_NOT_ALLOWED)
        return
    if delegator_role == "ah":
        if target_role != "volunteer":
            raise DelegationStateError(REASON_RECIPIENT_NOT_ALLOWED)
        if vertical_ids:
            placeholders = ",".join("?" for _ in vertical_ids)
            row = connection.execute(
                "SELECT 1 FROM person_vertical AS rpv"
                " JOIN person_vertical AS dpv ON dpv.vertical_id = rpv.vertical_id"
                " AND dpv.person_id = ?"
                " WHERE rpv.person_id = ? AND rpv.reports_to = ?"
                " AND rpv.vertical_id IN (" + placeholders + ") LIMIT 1",
                (delegator_person_id, recipient_person_id, delegator_person_id,
                 *vertical_ids),
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT 1 FROM person_vertical AS rpv"
                " JOIN person_vertical AS dpv ON dpv.vertical_id = rpv.vertical_id"
                " AND dpv.person_id = ?"
                " WHERE rpv.person_id = ? AND rpv.reports_to = ? LIMIT 1",
                (delegator_person_id, recipient_person_id, delegator_person_id),
            ).fetchone()
        if row is None:
            raise DelegationStateError(REASON_RECIPIENT_NOT_ALLOWED)
        return
    raise DelegationStateError(REASON_RECIPIENT_NOT_ALLOWED)


def _person_vertical_ids(
    connection: sqlite3.Connection, person_id: int
) -> list[int]:
    rows = connection.execute(
        "SELECT vertical_id FROM person_vertical WHERE person_id = ?"
        " ORDER BY vertical_id",
        (person_id,),
    ).fetchall()
    return [int(row["vertical_id"]) for row in rows]


def _delegation_vertical(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    delegator_person_id: int,
    recipient_person_id: int,
    delegator_role: str,
    source_row: sqlite3.Row | None,
) -> int | None:
    task_verticals = _delegation_scope(task, source_row)
    if task_verticals:
        return task_verticals[0]
    if delegator_role == "ah":
        row = connection.execute(
            "SELECT pv.vertical_id FROM person_vertical pv"
            " JOIN person_vertical manager ON manager.vertical_id = pv.vertical_id"
            " AND manager.person_id = pv.reports_to"
            " WHERE pv.person_id = ? AND pv.reports_to = ? ORDER BY pv.vertical_id LIMIT 1",
            (recipient_person_id, delegator_person_id),
        ).fetchone()
        return None if row is None else int(row["vertical_id"])
    if delegator_role == "head":
        shared = [
            v
            for v in _person_vertical_ids(connection, delegator_person_id)
            if _is_member(connection, recipient_person_id, v)
        ]
        if shared:
            return shared[0]
    recipient_verticals = _person_vertical_ids(connection, recipient_person_id)
    return recipient_verticals[0] if len(recipient_verticals) == 1 else None


def _delegation_scope(task: sqlite3.Row, source_row: sqlite3.Row | None) -> list[int]:
    """Constrain a new assignment to its parent's vertical or the responsible team."""
    vertical_id = task["responsible_vertical_id"]
    if source_row is not None and source_row["vertical_id"] is not None:
        vertical_id = source_row["vertical_id"]
    return [] if vertical_id is None else [int(vertical_id)]


def _is_active_delegate(connection: sqlite3.Connection, task_id: int, person_id: int) -> bool:
    return connection.execute(
        "SELECT 1 FROM task_delegation WHERE task_id = ? AND delegated_to_person_id = ?"
        " AND cancelled = 0 AND agreement != 'DENIED' AND work_status != 'COMPLETED'",
        (task_id, person_id),
    ).fetchone() is not None


def _check_delegation_target(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    actor: sqlite3.Row,
    recipient_id: int,
    source: sqlite3.Row | None,
    ancestors: set[int],
) -> None:
    actor_id = int(actor["id"])
    _validate_delegation_recipient(connection, task, actor_id, _role(actor), recipient_id, source)
    if recipient_id in ancestors:
        raise DelegationStateError(REASON_DELEGATION_CYCLE)
    task_id = int(task["id"])
    if _active_assignment(connection, task_id, recipient_id) is not None or _is_active_delegate(
        connection, task_id, recipient_id
    ):
        raise DelegationStateError("DUPLICATE_DELEGATION")


def delegation_candidates(
    connection: sqlite3.Connection,
    task_id: int,
    actor_person_id: int,
    source_delegation_id: int | None,
) -> list[dict[str, object]]:
    """The picker and mutation apply the same live assignment and roster rules."""
    actor = _require_actor(
        connection, actor_person_id, operation=OPERATION_TASK_DELEGATE, subject_id=task_id
    )
    get_task_summary(connection, task_id, viewer_person_id=actor_person_id)
    task = _raw_task_for_delegation(connection, task_id)
    source = _resolve_delegation_source(connection, task, actor_person_id, source_delegation_id)
    ancestors = _ancestor_person_ids(connection, task, source)
    candidates = []
    for row in connection.execute(
        "SELECT id, name, role FROM person WHERE active = 1 ORDER BY name, id"
    ):
        person_id = int(row["id"])
        try:
            _check_delegation_target(connection, task, actor, person_id, source, ancestors)
        except DelegationStateError:
            continue
        candidates.append({"person_id": person_id, "name": row["name"], "role": row["role"]})
    return candidates


def _raw_task_for_delegation(
    connection: sqlite3.Connection, task_id: int
) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM task WHERE id = ?", (task_id,)
    ).fetchone()
    if row is None:
        raise TaskNotFoundError(f"task {task_id} not found")
    if str(row["cancellation"]) == "CANCELLED":
        raise TaskStateError("TASK_CANCELLED")
    if str(row["approval_state"]) not in LIVE_APPROVAL_STATES:
        raise TaskStateError("TASK_NOT_LIVE")
    return row


def _resolve_delegation_source(
    connection: sqlite3.Connection,
    task: sqlite3.Row,
    actor_person_id: int,
    source_delegation_id: int | None,
) -> sqlite3.Row | None:
    task_id = int(task["id"])
    if source_delegation_id is not None:
        row = connection.execute(
            "SELECT * FROM task_delegation WHERE id = ? AND task_id = ?",
            (source_delegation_id, task_id),
        ).fetchone()
        if row is None:
            raise DelegationNotFoundError(
                f"delegation {source_delegation_id} not found"
            )
        if int(row["delegated_to_person_id"]) != actor_person_id:
            raise TaskAuthorizationError(REASON_NOT_RESPONSIBLE)
        if bool(int(row["cancelled"])):
            raise DelegationStateError("SOURCE_CANCELLED")
        if str(row["agreement"]) == "AWAITING":
            raise DelegationStateError("SOURCE_NOT_ACCEPTED")
        if str(row["agreement"]) == "DENIED":
            raise DelegationStateError("SOURCE_DENIED")
        if str(row["work_status"]) == "COMPLETED":
            raise DelegationStateError("SOURCE_COMPLETED")
        return row
    assignment = connection.execute(
        "SELECT * FROM task_assignee WHERE task_id = ? AND person_id = ?"
        " AND cancelled = 0 ORDER BY id DESC LIMIT 1",
        (task_id, actor_person_id),
    ).fetchone()
    delegations = connection.execute(
        "SELECT * FROM task_delegation WHERE task_id = ?"
        " AND delegated_to_person_id = ? AND cancelled = 0"
        " AND agreement = 'ACCEPTED' AND work_status != 'COMPLETED'"
        " ORDER BY id",
        (task_id, actor_person_id),
    ).fetchall()
    if assignment is not None and str(assignment["agreement"]) == "ACCEPTED":
        if str(assignment["work_status"]) != "COMPLETED":
            return None
    if len(delegations) == 1:
        return delegations[0]
    if len(delegations) > 1:
        raise DelegationStateError("AMBIGUOUS_SOURCE")
    if assignment is not None:
        if str(assignment["agreement"]) == "AWAITING":
            raise DelegationStateError("SOURCE_NOT_ACCEPTED")
        if str(assignment["agreement"]) == "DENIED":
            raise DelegationStateError("SOURCE_DENIED")
        if str(assignment["work_status"]) == "COMPLETED":
            raise DelegationStateError("SOURCE_COMPLETED")
    completed = connection.execute(
        "SELECT 1 FROM task_delegation WHERE task_id = ?"
        " AND delegated_to_person_id = ? AND cancelled = 0"
        " AND agreement = 'ACCEPTED' AND work_status = 'COMPLETED' LIMIT 1",
        (task_id, actor_person_id),
    ).fetchone()
    if completed is not None:
        raise DelegationStateError("SOURCE_COMPLETED")
    denied = connection.execute(
        "SELECT 1 FROM task_delegation WHERE task_id = ?"
        " AND delegated_to_person_id = ? AND cancelled = 0"
        " AND agreement = 'DENIED' LIMIT 1",
        (task_id, actor_person_id),
    ).fetchone()
    if denied is not None:
        raise DelegationStateError("SOURCE_DENIED")
    raise TaskAuthorizationError(REASON_NOT_RESPONSIBLE)


def delegate_task(
    connection: sqlite3.Connection,
    task_id: int,
    actor_person_id: int,
    recipient_person_ids: tuple[int, ...] | list[int],
    *,
    source_delegation_id: int | None = None,
    client_request_id: str | None = None,
    note: str | None = None,
) -> tuple[DelegationSummary, ...]:
    """Delegate one live accepted responsibility to one or more eligible people."""
    recipients = [int(person) for person in recipient_person_ids]
    if not recipients:
        raise DelegationStateError("RECIPIENTS_REQUIRED")
    if len(set(recipients)) != len(recipients):
        raise DelegationStateError(REASON_DUPLICATE_RECIPIENT)
    cleaned_note: str | None = None
    if note is not None:
        cleaned_note = note.strip()
        if not cleaned_note:
            cleaned_note = None
        elif len(cleaned_note) > 1000:
            raise DelegationStateError("NOTE_TOO_LONG")
    cleaned_client_id: str | None = None
    if client_request_id is not None:
        cleaned_client_id = client_request_id.strip()
        if not cleaned_client_id:
            cleaned_client_id = None
        elif len(cleaned_client_id) > 200:
            raise DelegationStateError("CLIENT_REQUEST_ID_TOO_LONG")
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_TASK_DELEGATE,
        subject_id=task_id,
    )
    role = _role(actor)
    try:
        with transaction(connection):
            if role not in DELEGATOR_ROLES:
                raise TaskAuthorizationError(REASON_NOT_DELEGATOR)
            task = _raw_task_for_delegation(connection, task_id)
            source_row = _resolve_delegation_source(
                connection, task, actor_person_id, source_delegation_id
            )
            source_id = None if source_row is None else int(source_row["id"])
            if source_row is None:
                root = _active_assignment(connection, task_id, actor_person_id)
                if root is None:
                    raise TaskAuthorizationError(REASON_NOT_RESPONSIBLE)
                root_assignment_id = int(root["id"])
            else:
                root_assignment_id = int(source_row["root_assignment_id"])
            if cleaned_client_id is not None:
                existing = connection.execute(
                    "SELECT * FROM task_delegation"
                    " WHERE delegated_by_person_id = ? AND client_request_id = ?"
                    " ORDER BY id",
                    (actor_person_id, cleaned_client_id),
                ).fetchall()
                if existing:
                    existing_recipients = {
                        int(row["delegated_to_person_id"]) for row in existing
                    }
                    matches = (
                        existing_recipients == set(recipients)
                        and all(int(row["task_id"]) == task_id for row in existing)
                        and all(
                            _optional_int(row["parent_delegation_id"]) == source_id
                            for row in existing
                        )
                    )
                    if not matches:
                        raise DelegationStateError("IDEMPOTENCY_CONFLICT")
                    return tuple(
                        _delegation_summary(
                            _load_delegation(connection, int(row["id"]))
                        )
                        for row in existing
                    )
            ancestors = _ancestor_person_ids(connection, task, source_row)
            for recipient_id in recipients:
                _check_delegation_target(
                    connection, task, actor, recipient_id, source_row, ancestors
                )
            now = _now()
            created_ids: list[int] = []
            for recipient_id in recipients:
                vertical_id = _delegation_vertical(
                    connection, task, actor_person_id, recipient_id, role, source_row
                )
                cursor = connection.execute(
                    "INSERT INTO task_delegation (task_id, parent_delegation_id,"
                    " root_assignment_id,"
                    " original_creator_id, original_assignee_id,"
                    " delegated_by_person_id, delegated_to_person_id, vertical_id,"
                    " agreement, agreed_at, work_status, cancelled, created_at,"
                    " updated_at, client_request_id, reassigned_from_delegation_id)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'AWAITING', NULL,"
                    " 'NOT_STARTED', 0, ?, ?, ?, NULL)",
                    (
                        task_id,
                        source_id,
                        root_assignment_id,
                        int(task["creator_id"]),
                        (
                            int(source_row["original_assignee_id"])
                            if source_row is not None
                            else actor_person_id
                        ),
                        actor_person_id,
                        recipient_id,
                        vertical_id,
                        now,
                        now,
                        cleaned_client_id,
                    ),
                )
                delegation_id = int(cursor.lastrowid or 0)
                created_ids.append(delegation_id)
                history_id = _append_delegation_history(
                    connection,
                    delegation_id=delegation_id,
                    task_id=task_id,
                    field_name="delegated",
                    old_value=None,
                    new_value=f"{delegator_label(role)}:{recipient_id}",
                    actor=actor,
                    task=task,
                    reason=cleaned_note or "DELEGATED",
                    changed_at=now,
                )
                _record_history(
                    connection,
                    task_id=task_id,
                    field_name="delegation",
                    old_value=source_id,
                    new_value=delegation_id,
                    actor=actor,
                    task=task,
                    reason=cleaned_note or "DELEGATED",
                    changed_at=now,
                )
                _notify_delegation(
                    connection,
                    event_type=EVENT_TASK_DELEGATED,
                    task_id=task_id,
                    delegation_id=delegation_id,
                    recipient_person_id=recipient_id,
                    history_id=history_id,
                    created_at=now,
                )
            connection.execute(
                "UPDATE task SET updated_at = ? WHERE id = ?", (now, task_id)
            )
            return tuple(
                _delegation_summary(_load_delegation(connection, delegation_id))
                for delegation_id in created_ids
            )
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_TASK_DELEGATE,
            subject_id=task_id,
            reason=error.reason,
        )


def delegator_label(role: str) -> str:
    return role.strip().casefold() or "user"


def set_delegation_agreement(
    connection: sqlite3.Connection,
    delegation_id: int,
    actor_person_id: int,
    agreement: str,
) -> DelegationSummary:
    if agreement not in ("ACCEPTED", "DENIED"):
        raise InvalidAgreementError(agreement)
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_DELEGATION_AGREEMENT,
        subject_id=delegation_id,
        subject_type=SUBJECT_TYPE_DELEGATION,
    )
    try:
        with transaction(connection):
            row = _raw_delegation(connection, delegation_id)
            if row is None:
                raise DelegationNotFoundError(
                    f"delegation {delegation_id} not found"
                )
            if int(row["delegated_to_person_id"]) != actor_person_id:
                raise DelegationAuthorizationError(REASON_NOT_DELEGATEE)
            if bool(int(row["cancelled"])):
                raise DelegationStateError("DELEGATION_CANCELLED")
            if str(row["work_status"]) == "COMPLETED":
                raise DelegationStateError("COMPLETED_FINAL")
            if str(row["agreement"]) != "AWAITING":
                if str(row["agreement"]) == agreement:
                    raise DelegationStateError("NO_CHANGE")
                raise DelegationStateError("ALREADY_DECIDED")
            task = _raw_task_for_delegation(connection, int(row["task_id"]))
            now = _now()
            connection.execute(
                "UPDATE task_delegation SET agreement = ?, agreed_at = ?,"
                " updated_at = ? WHERE id = ?",
                (agreement, now, now, delegation_id),
            )
            history_id = _append_delegation_history(
                connection,
                delegation_id=delegation_id,
                task_id=int(row["task_id"]),
                field_name="agreement",
                old_value="AWAITING",
                new_value=agreement,
                actor=actor,
                task=task,
                reason="SELF_ACTION",
                changed_at=now,
            )
            _record_history(
                connection,
                task_id=int(row["task_id"]),
                field_name="delegation_agreement",
                old_value="AWAITING",
                new_value=agreement,
                actor=actor,
                task=task,
                reason="SELF_ACTION",
                changed_at=now,
            )
            _notify_upstream(
                connection,
                event_type=(
                    EVENT_DELEGATION_ACCEPTED
                    if agreement == "ACCEPTED"
                    else EVENT_DELEGATION_DENIED
                ),
                task=task,
                delegation=row,
                actor_person_id=actor_person_id,
                history_id=history_id,
                created_at=now,
            )
            connection.execute(
                "UPDATE task SET updated_at = ? WHERE id = ?",
                (now, int(row["task_id"])),
            )
            return _delegation_summary(_load_delegation(connection, delegation_id))
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_DELEGATION_AGREEMENT,
            subject_id=delegation_id,
            reason=error.reason,
            subject_type=SUBJECT_TYPE_DELEGATION,
        )


def update_delegation_status(
    connection: sqlite3.Connection,
    delegation_id: int,
    actor_person_id: int,
    status: str,
) -> DelegationSummary:
    if status not in WORK_STATUSES:
        raise DelegationStateError("INVALID_STATUS")
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_DELEGATION_STATUS,
        subject_id=delegation_id,
        subject_type=SUBJECT_TYPE_DELEGATION,
    )
    try:
        with transaction(connection):
            row = _raw_delegation(connection, delegation_id)
            if row is None:
                raise DelegationNotFoundError(
                    f"delegation {delegation_id} not found"
                )
            if int(row["delegated_to_person_id"]) != actor_person_id:
                raise DelegationAuthorizationError(REASON_NOT_DELEGATEE)
            if bool(int(row["cancelled"])):
                raise DelegationStateError("DELEGATION_CANCELLED")
            if str(row["agreement"]) == "AWAITING":
                raise DelegationStateError("NOT_ACCEPTED")
            if str(row["agreement"]) == "DENIED":
                raise DelegationStateError("DELEGATION_DENIED")
            current = str(row["work_status"])
            if current == "COMPLETED":
                raise DelegationStateError("COMPLETED_FINAL")
            if status == current:
                raise DelegationStateError("NO_CHANGE")
            if (current, status) not in (
                ("NOT_STARTED", "IN_PROGRESS"),
                ("IN_PROGRESS", "COMPLETED"),
            ):
                raise DelegationStateError("INVALID_TRANSITION")
            if status == "COMPLETED" and _delegation_has_incomplete_descendant(
                connection, delegation_id
            ):
                raise DelegationStateError("DOWNSTREAM_INCOMPLETE")
            task = _raw_task_for_delegation(connection, int(row["task_id"]))
            now = _now()
            connection.execute(
                "UPDATE task_delegation SET work_status = ?, updated_at = ?"
                " WHERE id = ?",
                (status, now, delegation_id),
            )
            history_id = _append_delegation_history(
                connection,
                delegation_id=delegation_id,
                task_id=int(row["task_id"]),
                field_name="work_status",
                old_value=current,
                new_value=status,
                actor=actor,
                task=task,
                reason="STATUS_UPDATE",
                changed_at=now,
            )
            _record_history(
                connection,
                task_id=int(row["task_id"]),
                field_name="delegation_work_status",
                old_value=current,
                new_value=status,
                actor=actor,
                task=task,
                reason="STATUS_UPDATE",
                changed_at=now,
            )
            _notify_upstream(
                connection,
                event_type=(
                    EVENT_DELEGATION_COMPLETED
                    if status == "COMPLETED"
                    else EVENT_DELEGATION_PROGRESS
                ),
                task=task,
                delegation=row,
                actor_person_id=actor_person_id,
                history_id=history_id,
                created_at=now,
            )
            connection.execute(
                "UPDATE task SET updated_at = ? WHERE id = ?",
                (now, int(row["task_id"])),
            )
            return _delegation_summary(_load_delegation(connection, delegation_id))
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_DELEGATION_STATUS,
            subject_id=delegation_id,
            reason=error.reason,
            subject_type=SUBJECT_TYPE_DELEGATION,
        )


def _require_delegation_upstream(
    connection: sqlite3.Connection,
    delegation: sqlite3.Row,
    task: sqlite3.Row,
    actor: sqlite3.Row,
    actor_person_id: int,
) -> None:
    if _is_admin(actor):
        return
    if actor_person_id in (
        int(task["creator_id"]),
        int(delegation["original_creator_id"]),
        int(delegation["original_assignee_id"]),
        int(delegation["delegated_by_person_id"]),
    ):
        return
    current_id = delegation["parent_delegation_id"]
    seen: set[int] = set()
    while current_id is not None:
        parent_id = int(current_id)
        if parent_id in seen:
            break
        seen.add(parent_id)
        parent = _raw_delegation(connection, parent_id)
        if parent is None:
            break
        if int(parent["delegated_by_person_id"]) == actor_person_id:
            return
        current_id = parent["parent_delegation_id"]
    raise DelegationAuthorizationError(REASON_NOT_DELEGATION_UPSTREAM)


def _cancel_delegation_row(
    connection: sqlite3.Connection,
    *,
    row: sqlite3.Row,
    actor: sqlite3.Row,
    task: sqlite3.Row,
    reason: str,
    now: str,
    field_name: str = "cancellation",
    new_value: str = "CANCELLED",
) -> int | None:
    if bool(int(row["cancelled"])) or str(row["work_status"]) == "COMPLETED":
        return None
    delegation_id = int(row["id"])
    task_id = int(row["task_id"])
    connection.execute(
        "UPDATE task_delegation SET cancelled = 1, updated_at = ? WHERE id = ?",
        (now, delegation_id),
    )
    history_id = _append_delegation_history(
        connection,
        delegation_id=delegation_id,
        task_id=task_id,
        field_name=field_name,
        old_value="ACTIVE",
        new_value=new_value,
        actor=actor,
        task=task,
        reason=reason,
        changed_at=now,
    )
    _record_history(
        connection,
        task_id=task_id,
        field_name="delegation_cancellation",
        old_value="ACTIVE",
        new_value=new_value,
        actor=actor,
        task=task,
        reason=reason,
        changed_at=now,
    )
    _notify_delegation(
        connection,
        event_type=EVENT_DELEGATION_CANCELLED,
        task_id=task_id,
        delegation_id=delegation_id,
        recipient_person_id=int(row["delegated_to_person_id"]),
        history_id=history_id,
        created_at=now,
    )
    return history_id


def _descendant_delegation_rows(
    connection: sqlite3.Connection, root_ids: list[int]
) -> list[sqlite3.Row]:
    collected: list[sqlite3.Row] = []
    queue = list(root_ids)
    seen: set[int] = set()
    while queue:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        children = connection.execute(
            "SELECT * FROM task_delegation WHERE parent_delegation_id = ?"
            " ORDER BY id",
            (current,),
        ).fetchall()
        collected.extend(children)
        queue.extend(int(row["id"]) for row in children)
    return collected


def _cancel_all_task_delegations(
    connection: sqlite3.Connection,
    *,
    task_id: int,
    actor: sqlite3.Row,
    task: sqlite3.Row,
    reason: str,
    now: str,
) -> None:
    rows = connection.execute(
        "SELECT * FROM task_delegation WHERE task_id = ? AND cancelled = 0"
        " ORDER BY id",
        (task_id,),
    ).fetchall()
    for row in rows:
        _cancel_delegation_row(
            connection,
            row=row,
            actor=actor,
            task=task,
            reason=reason,
            now=now,
        )


def _cancel_delegations_for_removed_assignee(
    connection: sqlite3.Connection,
    *,
    assignment_id: int,
    actor: sqlite3.Row,
    task: sqlite3.Row,
    reason: str,
    now: str,
) -> None:
    rows = connection.execute(
        "SELECT * FROM task_delegation WHERE root_assignment_id = ? AND cancelled = 0"
        " ORDER BY id",
        (assignment_id,),
    ).fetchall()
    for row in rows:
        _cancel_delegation_row(
            connection,
            row=row,
            actor=actor,
            task=task,
            reason=reason,
            now=now,
        )


def cancel_removed_volunteer_delegations(
    connection: sqlite3.Connection, *, person_id: int, vertical_id: int,
    actor_person_id: int, now: str,
) -> tuple[int, ...]:
    """Mirror direct unassignment when a volunteer loses the relevant membership."""
    actor = _require_actor(
        connection, actor_person_id, operation=OPERATION_DELEGATION_CANCEL, subject_id=None
    )
    rows = connection.execute(
        "SELECT d.* FROM task_delegation d JOIN task t ON t.id = d.task_id"
        " WHERE d.delegated_to_person_id = ? AND d.cancelled = 0 AND d.agreement != 'DENIED'"
        " AND d.work_status != 'COMPLETED' AND t.cancellation = 'ACTIVE'"
        " AND COALESCE(d.vertical_id, t.responsible_vertical_id) = ? ORDER BY d.id",
        (person_id, vertical_id),
    ).fetchall()
    affected: list[int] = []
    for row in rows:
        task_id = int(row["task_id"])
        task = _live_task_row(connection, task_id)
        if task is not None:
            history_id = _cancel_delegation_row(
                connection, row=row, actor=actor, task=task,
                reason="VOLUNTEER_MEMBERSHIP_REMOVED", now=now,
            )
            if history_id is not None:
                _notify_upstream(
                    connection, event_type=EVENT_DELEGATION_CANCELLED, task=task,
                    delegation=row, actor_person_id=person_id, history_id=history_id,
                    created_at=now,
                )
                affected.append(task_id)
    return tuple(affected)


def cancel_delegation(
    connection: sqlite3.Connection,
    delegation_id: int,
    actor_person_id: int,
    reason: str,
) -> DelegationSummary:
    cleaned_reason = reason.strip()
    if not cleaned_reason:
        raise DelegationStateError("REASON_REQUIRED")
    if len(cleaned_reason) > 1000:
        raise DelegationStateError("REASON_TOO_LONG")
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_DELEGATION_CANCEL,
        subject_id=delegation_id,
        subject_type=SUBJECT_TYPE_DELEGATION,
    )
    try:
        with transaction(connection):
            row = _raw_delegation(connection, delegation_id)
            if row is None:
                raise DelegationNotFoundError(
                    f"delegation {delegation_id} not found"
                )
            task = connection.execute(
                "SELECT * FROM task WHERE id = ?", (int(row["task_id"]),)
            ).fetchone()
            if task is None:
                raise TaskNotFoundError(f"task {row['task_id']} not found")
            _require_delegation_upstream(
                connection, row, task, actor, actor_person_id
            )
            if bool(int(row["cancelled"])):
                raise DelegationStateError("ALREADY_CANCELLED")
            if str(row["work_status"]) == "COMPLETED":
                raise DelegationStateError("COMPLETED_FINAL")
            now = _now()
            descendants = _descendant_delegation_rows(connection, [delegation_id])
            _cancel_delegation_row(
                connection,
                row=row,
                actor=actor,
                task=task,
                reason=cleaned_reason,
                now=now,
            )
            for child in descendants:
                _cancel_delegation_row(
                    connection,
                    row=child,
                    actor=actor,
                    task=task,
                    reason=cleaned_reason,
                    now=now,
                )
            connection.execute(
                "UPDATE task SET updated_at = ? WHERE id = ?",
                (now, int(row["task_id"])),
            )
            return _delegation_summary(_load_delegation(connection, delegation_id))
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_DELEGATION_CANCEL,
            subject_id=delegation_id,
            reason=error.reason,
            subject_type=SUBJECT_TYPE_DELEGATION,
        )


def reassign_delegation(
    connection: sqlite3.Connection,
    delegation_id: int,
    actor_person_id: int,
    recipient_person_id: int,
    *,
    client_request_id: str | None = None,
    note: str | None = None,
) -> DelegationSummary:
    recipient_id = int(recipient_person_id)
    cleaned_note: str | None = None
    if note is not None:
        cleaned_note = note.strip() or None
        if cleaned_note is not None and len(cleaned_note) > 1000:
            raise DelegationStateError("NOTE_TOO_LONG")
    cleaned_client_id: str | None = None
    if client_request_id is not None:
        cleaned_client_id = client_request_id.strip() or None
        if cleaned_client_id is not None and len(cleaned_client_id) > 200:
            raise DelegationStateError("CLIENT_REQUEST_ID_TOO_LONG")
    actor = _require_actor(
        connection,
        actor_person_id,
        operation=OPERATION_DELEGATION_REASSIGN,
        subject_id=delegation_id,
        subject_type=SUBJECT_TYPE_DELEGATION,
    )
    try:
        with transaction(connection):
            old = _raw_delegation(connection, delegation_id)
            if old is None:
                raise DelegationNotFoundError(
                    f"delegation {delegation_id} not found"
                )
            task = connection.execute(
                "SELECT * FROM task WHERE id = ?", (int(old["task_id"]),)
            ).fetchone()
            if task is None:
                raise TaskNotFoundError(f"task {old['task_id']} not found")
            _require_delegation_upstream(connection, old, task, actor, actor_person_id)
            if bool(int(old["cancelled"])):
                raise DelegationStateError("DELEGATION_CANCELLED")
            if str(old["work_status"]) == "COMPLETED":
                raise DelegationStateError("COMPLETED_FINAL")
            if recipient_id == int(old["delegated_to_person_id"]):
                raise DelegationStateError("NO_CHANGE")
            if cleaned_client_id is not None:
                existing = connection.execute(
                    "SELECT * FROM task_delegation"
                    " WHERE delegated_by_person_id = ? AND client_request_id = ?"
                    " ORDER BY id",
                    (int(old["delegated_by_person_id"]), cleaned_client_id),
                ).fetchall()
                if existing:
                    match = (
                        len(existing) == 1
                        and int(existing[0]["reassigned_from_delegation_id"] or 0)
                        == delegation_id
                        and int(existing[0]["delegated_to_person_id"]) == recipient_id
                    )
                    if not match:
                        raise DelegationStateError("IDEMPOTENCY_CONFLICT")
                    return _delegation_summary(
                        _load_delegation(connection, int(existing[0]["id"]))
                    )
            _raw_task_for_delegation(connection, int(old["task_id"]))
            delegator_id = int(old["delegated_by_person_id"])
            delegator = connection.execute(
                "SELECT id, role, active FROM person WHERE id = ?",
                (delegator_id,),
            ).fetchone()
            if delegator is None or int(delegator["active"]) != 1:
                raise DelegationStateError(REASON_RECIPIENT_INACTIVE)
            delegator_role = str(delegator["role"]).strip().casefold()
            if delegator_role not in DELEGATOR_ROLES:
                raise DelegationStateError(REASON_RECIPIENT_NOT_ALLOWED)
            parent_row = (
                _raw_delegation(connection, int(old["parent_delegation_id"]))
                if old["parent_delegation_id"] is not None
                else None
            )
            source = parent_row if parent_row is not None else connection.execute(
                "SELECT * FROM task_assignee WHERE id = ?", (int(old["root_assignment_id"]),)
            ).fetchone()
            if source is None or source["cancelled"] or source["agreement"] != "ACCEPTED":
                raise DelegationStateError("SOURCE_NOT_ACCEPTED")
            if source["work_status"] == "COMPLETED":
                raise DelegationStateError("SOURCE_COMPLETED")
            ancestors = _ancestor_person_ids(connection, task, parent_row)
            ancestors.add(int(old["delegated_to_person_id"]))
            ancestors.add(int(old["delegated_by_person_id"]))
            if recipient_id in ancestors:
                raise DelegationStateError(REASON_DELEGATION_CYCLE)
            _check_delegation_target(
                connection, task, delegator, recipient_id, parent_row, ancestors
            )
            now = _now()
            _cancel_delegation_row(
                connection,
                row=old,
                actor=actor,
                task=task,
                reason=cleaned_note or "REASSIGNED",
                now=now,
                field_name="cancellation",
                new_value="REASSIGNED",
            )
            vertical_id = _delegation_vertical(
                connection,
                task,
                delegator_id,
                recipient_id,
                delegator_role,
                parent_row,
            )
            cursor = connection.execute(
                "INSERT INTO task_delegation (task_id, parent_delegation_id, root_assignment_id,"
                " original_creator_id, original_assignee_id,"
                " delegated_by_person_id, delegated_to_person_id, vertical_id,"
                " agreement, agreed_at, work_status, cancelled, created_at,"
                " updated_at, client_request_id, reassigned_from_delegation_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'AWAITING', NULL, 'NOT_STARTED', 0,"
                " ?, ?, ?, ?)",
                (
                    int(old["task_id"]),
                    old["parent_delegation_id"],
                    int(old["root_assignment_id"]),
                    int(old["original_creator_id"]),
                    int(old["original_assignee_id"]),
                    delegator_id,
                    recipient_id,
                    vertical_id,
                    now,
                    now,
                    cleaned_client_id,
                    delegation_id,
                ),
            )
            new_id = int(cursor.lastrowid or 0)
            history_id = _append_delegation_history(
                connection,
                delegation_id=new_id,
                task_id=int(old["task_id"]),
                field_name="reassigned",
                old_value=delegation_id,
                new_value=f"AWAITING:{recipient_id}",
                actor=actor,
                task=task,
                reason=cleaned_note or "REASSIGNED",
                changed_at=now,
            )
            _record_history(
                connection,
                task_id=int(old["task_id"]),
                field_name="delegation_reassignment",
                old_value=delegation_id,
                new_value=new_id,
                actor=actor,
                task=task,
                reason=cleaned_note or "REASSIGNED",
                changed_at=now,
            )
            _notify_delegation(
                connection,
                event_type=EVENT_DELEGATION_REASSIGNED,
                task_id=int(old["task_id"]),
                delegation_id=new_id,
                recipient_person_id=recipient_id,
                history_id=history_id,
                created_at=now,
            )
            connection.execute(
                "UPDATE task SET updated_at = ? WHERE id = ?",
                (now, int(old["task_id"])),
            )
            return _delegation_summary(_load_delegation(connection, new_id))
    except TaskAuthorizationError as error:
        _deny_and_raise(
            connection,
            actor_person_id,
            operation=OPERATION_DELEGATION_REASSIGN,
            subject_id=delegation_id,
            reason=error.reason,
            subject_type=SUBJECT_TYPE_DELEGATION,
        )


def get_delegation(
    connection: sqlite3.Connection,
    delegation_id: int,
    *,
    viewer_person_id: int,
) -> DelegationSummary:
    row = _raw_delegation(connection, delegation_id)
    if row is not None:
        for item in list_task_delegations(
            connection, int(row["task_id"]), viewer_person_id=viewer_person_id
        ):
            if item.id == delegation_id:
                return item
    raise DelegationNotFoundError(f"delegation {delegation_id} not found")


def list_task_delegations(
    connection: sqlite3.Connection,
    task_id: int,
    *,
    viewer_person_id: int,
) -> tuple[DelegationSummary, ...]:
    actor = _require_actor(
        connection,
        viewer_person_id,
        operation=OPERATION_DELEGATION_READ,
        subject_id=task_id,
    )
    task = get_task_summary(
        connection,
        task_id,
        viewer_person_id=viewer_person_id,
        include_cancelled=True,
    )
    if task.creator_id == viewer_person_id or _is_admin(actor):
        rows = connection.execute(
            f"{_DELEGATION_SELECT} WHERE d.task_id = ? ORDER BY d.id", (task_id,)
        ).fetchall()
    else:
        rows = connection.execute(
            "WITH RECURSIVE visible(id) AS ("
            " SELECT id FROM task_delegation WHERE task_id = ?"
            " AND (delegated_to_person_id = ? OR delegated_by_person_id = ?)"
            " UNION SELECT d.id FROM task_delegation AS d"
            " JOIN visible AS p ON d.parent_delegation_id = p.id)"
            f" {_DELEGATION_SELECT} WHERE d.id IN (SELECT id FROM visible) ORDER BY d.id",
            (task_id, viewer_person_id, viewer_person_id),
        ).fetchall()
    return tuple(_delegation_summary(row) for row in rows)


def list_my_delegations(
    connection: sqlite3.Connection,
    *,
    viewer_person_id: int,
    include_resolved: bool = True,
) -> tuple[DelegationSummary, ...]:
    actor = _require_actor(
        connection,
        viewer_person_id,
        operation=OPERATION_DELEGATION_READ,
        subject_id=None,
    )
    clauses, parameters = _visibility_clauses(
        connection,
        actor,
        viewer_person_id=viewer_person_id,
        include_cancelled=True,
        include_hidden=False,
    )
    sql = (
        f"{_DELEGATION_SELECT} WHERE {' AND '.join(clauses)}"
        " AND (d.original_creator_id = ? OR d.original_assignee_id = ?"
        " OR d.delegated_by_person_id = ? OR d.delegated_to_person_id = ?)"
    )
    params: list[object] = [
        *parameters,
        viewer_person_id,
        viewer_person_id,
        viewer_person_id,
        viewer_person_id,
    ]
    if not include_resolved:
        sql += (
            " AND d.cancelled = 0 AND d.agreement != 'DENIED'"
            " AND d.work_status != 'COMPLETED'"
        )
    sql += " ORDER BY d.task_id, d.id"
    rows = connection.execute(sql, params).fetchall()
    return tuple(_delegation_summary(row) for row in rows)


__all__ = [
    "AssignedBy",
    "DelegationAuthorizationError",
    "DelegationNotFoundError",
    "DelegationStateError",
    "DelegationSummary",
    "InvalidAgreementError",
    "MyAssignment",
    "StaleTaskVersionError",
    "TaskAssigneeProgress",
    "TaskAuthorizationError",
    "TaskCapacityError",
    "TaskEdit",
    "TaskError",
    "TaskHistoryEntry",
    "TaskNotFoundError",
    "TaskProgress",
    "TaskStateError",
    "TaskSummary",
    "cancel_delegation",
    "cancel_task",
    "claim_open_task",
    "decline_head_task",
    "delegate_task",
    "edit_task",
    "get_created_task_summary",
    "get_delegation",
    "get_task_summary",
    "list_my_delegations",
    "list_task_delegations",
    "reassign_delegation",
    "reassign_task",
    "set_agreement",
    "set_delegation_agreement",
    "task_history",
    "task_progress",
    "update_delegation_status",
    "update_work_status",
    "visible_tasks",
]
