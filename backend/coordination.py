"""FCO cross-vertical tracking read model and explicit in-app nudges (S2b).

Feature scope: SPEC §5.2 items 8-10 and §5.3 item 7; SRS FR-XV-06,
FR-AUT-01/02/06 and FR-NOT-01/04/05/07.

The read model reports *unresolved approval work* and *age*, never an invented
deadline: the audited task schema has no task-to-task dependency edge and no due
date (PLAN "Known limitations"). Outstanding work is therefore a live,
not-completed cross-vertical task whose accepted assignments are incomplete, or
whose finite OPEN capacity is not fully accepted. Approval requests are
reported separately as pending versus decided.

A nudge is an explicit, human-triggered in-app notification. It is not a
scheduled reminder, and it never changes task or approval state. Each nudge
appends one ``task_history`` audit row per recipient and stages one notification
through the shared Phase 11 pipeline, so dedupe, retry and preference behaviour
stay identical to every other notification.

Only an active FCO may read the tracking view or send a nudge. The route matrix
enforces the same rule; this module re-checks the current roster because the
service boundary stays authoritative (FR-AUT-05).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from backend.authorization import (
    AuthorizationError,
    require_active_actor,
)
from backend.config import DEFAULT_FCO_PENDING_STALE_SECONDS
from backend.db.connection import transaction
from backend.notification_events import (
    EVENT_FCO_COORDINATION_NUDGE,
    fco_coordination_nudge_key,
    stage_notification,
)

OPERATION_COORDINATION_TRACKING = "COORDINATION_TRACKING"
OPERATION_COORDINATION_NUDGE = "COORDINATION_NUDGE"
SUBJECT_TYPE_COORDINATION = "NONE"

ITEM_TYPE_APPROVAL_REQUEST = "APPROVAL_REQUEST"
ITEM_TYPE_TASK = "TASK"
ITEM_TYPES = (ITEM_TYPE_APPROVAL_REQUEST, ITEM_TYPE_TASK)

REASON_NOT_FCO = "NOT_FCO"
REASON_ITEM_NOT_FOUND = "COORDINATION_ITEM_NOT_FOUND"
REASON_ITEM_NOT_ELIGIBLE = "COORDINATION_ITEM_NOT_ELIGIBLE"
REASON_NUDGE_COOLING_DOWN = "NUDGE_COOLDOWN_ACTIVE"

#: ``task_history`` label for the append-only nudge audit row (S2b decision).
NUDGE_FIELD_NAME = "FCO_COORDINATION_NUDGE"
NUDGE_REASON_PREFIX = "NUDGE_RECIPIENT:"

LIVE_APPROVAL_STATES = ("NOT_REQUIRED", "APPROVED")


class CoordinationError(Exception):
    """Base class for coordination-service failures."""


class CoordinationNotFoundError(CoordinationError):
    """The nudged approval request or task does not exist."""


class CoordinationAuthorizationError(AuthorizationError, CoordinationError):
    """The caller is not an active FCO."""


class CoordinationIneligibleError(CoordinationError):
    """The item is not eligible for an FCO nudge in its current state."""


class CoordinationCooldownError(CoordinationError):
    """Every eligible recipient is still inside the nudge cooldown window."""


@dataclass(frozen=True)
class PendingRequestView:
    """One pending cross-vertical approval request (no volunteer details)."""

    request_id: int
    task_id: int
    requester_person_id: int
    requester_name: str
    request_message: str | None
    source_vertical_id: int
    source_vertical_name: str
    responsible_vertical_id: int
    responsible_vertical_name: str
    task_description: str
    created_at: str
    elapsed_seconds: int
    #: True when the request has waited longer than the configured threshold.
    stale: bool


@dataclass(frozen=True)
class DecidedRequestView:
    """One decided cross-vertical approval request with its decision actor."""

    request_id: int
    task_id: int
    decision: str
    decision_message: str | None
    decider_person_id: int
    decider_name: str
    decider_role: str
    decided_at: str


@dataclass(frozen=True)
class OutstandingTaskView:
    """One live cross-vertical task with aggregate accepted/completed work."""

    task_id: int
    description: str
    source_vertical_id: int
    source_vertical_name: str
    responsible_vertical_id: int
    responsible_vertical_name: str
    approval_state: str
    assignment_mode: str
    people_needed: int | None
    people_needed_unlimited: bool
    accepted_count: int
    completed_count: int
    created_at: str
    elapsed_seconds: int


@dataclass(frozen=True)
class CoordinationTracking:
    """The FCO tracking read model (SPEC §5.2 items 8-10)."""

    pending_requests: tuple[PendingRequestView, ...]
    decided_requests: tuple[DecidedRequestView, ...]
    outstanding_tasks: tuple[OutstandingTaskView, ...]


@dataclass(frozen=True)
class NudgeResult:
    """The observed outcome of one explicit in-app nudge (S2b)."""

    item_type: str
    item_id: int
    nudged_person_ids: tuple[int, ...]
    skipped_person_ids: tuple[int, ...]
    notified: int


def _parse_instant(value: str) -> datetime:
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant.astimezone(UTC)


def _elapsed_seconds(now: str, created_at: str) -> int:
    seconds = (_parse_instant(now) - _parse_instant(created_at)).total_seconds()
    return max(0, int(seconds))


def _require_fco(
    connection: sqlite3.Connection,
    actor_person_id: int,
    *,
    operation: str,
    subject_id: int | None,
) -> sqlite3.Row:
    """Authenticate the caller and require the current FCO roster role."""
    try:
        actor = require_active_actor(
            connection,
            actor_person_id,
            operation=operation,
            subject_type=SUBJECT_TYPE_COORDINATION,
            subject_id=subject_id,
        )
    except AuthorizationError as exc:
        raise CoordinationAuthorizationError(exc.reason) from exc
    if str(actor["role"]).strip().casefold() != "fco":
        raise CoordinationAuthorizationError(REASON_NOT_FCO)
    return actor


def _pending_requests(
    connection: sqlite3.Connection,
    now: str,
    stale_after_seconds: int,
) -> tuple[PendingRequestView, ...]:
    rows = connection.execute(
        "SELECT r.id AS request_id, r.task_id, r.requested_by,"
        " r.request_message, r.created_at, requester.name AS requester_name,"
        " t.description, t.source_vertical_id, t.responsible_vertical_id,"
        " source.name AS source_vertical_name,"
        " responsible.name AS responsible_vertical_name"
        " FROM approval_request AS r"
        " JOIN task AS t ON t.id = r.task_id"
        " JOIN person AS requester ON requester.id = r.requested_by"
        " JOIN vertical AS source ON source.id = t.source_vertical_id"
        " JOIN vertical AS responsible ON responsible.id = t.responsible_vertical_id"
        " WHERE t.task_type = 'CROSS_VERTICAL'"
        " AND t.approval_state = 'PENDING'"
        " AND NOT EXISTS (SELECT 1 FROM approval_decision AS d"
        "   WHERE d.request_id = r.id)"
        " ORDER BY r.created_at, r.id"
    ).fetchall()
    views: list[PendingRequestView] = []
    for row in rows:
        elapsed = _elapsed_seconds(now, str(row["created_at"]))
        views.append(
            PendingRequestView(
                request_id=int(row["request_id"]),
                task_id=int(row["task_id"]),
                requester_person_id=int(row["requested_by"]),
                requester_name=str(row["requester_name"]),
                request_message=row["request_message"],
                source_vertical_id=int(row["source_vertical_id"]),
                source_vertical_name=str(row["source_vertical_name"]),
                responsible_vertical_id=int(row["responsible_vertical_id"]),
                responsible_vertical_name=str(row["responsible_vertical_name"]),
                task_description=str(row["description"]),
                created_at=str(row["created_at"]),
                elapsed_seconds=elapsed,
                # Strictly older than the threshold: exactly at it is not stale.
                stale=elapsed > stale_after_seconds,
            )
        )
    return tuple(views)


def _decided_requests(
    connection: sqlite3.Connection,
) -> tuple[DecidedRequestView, ...]:
    rows = connection.execute(
        "SELECT r.id AS request_id, r.task_id, d.decision, d.decision_message,"
        " d.decided_by, d.decided_at, decider.name AS decider_name,"
        " decider.role AS decider_role"
        " FROM approval_request AS r"
        " JOIN task AS t ON t.id = r.task_id"
        " JOIN approval_decision AS d ON d.request_id = r.id"
        " JOIN person AS decider ON decider.id = d.decided_by"
        " WHERE t.task_type = 'CROSS_VERTICAL'"
        " ORDER BY d.decided_at, r.id"
    ).fetchall()
    return tuple(
        DecidedRequestView(
            request_id=int(row["request_id"]),
            task_id=int(row["task_id"]),
            decision=str(row["decision"]),
            decision_message=row["decision_message"],
            decider_person_id=int(row["decided_by"]),
            decider_name=str(row["decider_name"]),
            decider_role=str(row["decider_role"]),
            decided_at=str(row["decided_at"]),
        )
        for row in rows
    )


def _is_outstanding(
    *,
    accepted_count: int,
    completed_count: int,
    assignment_mode: str,
    people_needed: int | None,
    people_needed_unlimited: bool,
) -> bool:
    """S2b outstanding-work rule; never invents a dependency or deadline."""
    if accepted_count == 0:
        return True
    if completed_count < accepted_count:
        return True
    if (
        assignment_mode == "OPEN"
        and not people_needed_unlimited
        and people_needed is not None
        and accepted_count < people_needed
    ):
        return True
    return False


def _outstanding_tasks(
    connection: sqlite3.Connection, now: str
) -> tuple[OutstandingTaskView, ...]:
    rows = connection.execute(
        "SELECT t.id AS task_id, t.description, t.source_vertical_id,"
        " t.responsible_vertical_id, t.approval_state, t.assignment_mode,"
        " t.people_needed, t.people_needed_unlimited, t.created_at,"
        " source.name AS source_vertical_name,"
        " responsible.name AS responsible_vertical_name"
        " FROM task AS t"
        " JOIN vertical AS source ON source.id = t.source_vertical_id"
        " JOIN vertical AS responsible ON responsible.id = t.responsible_vertical_id"
        " WHERE t.task_type = 'CROSS_VERTICAL'"
        " AND t.cancellation = 'ACTIVE'"
        " AND t.approval_state IN ('NOT_REQUIRED', 'APPROVED')"
        " ORDER BY t.created_at, t.id"
    ).fetchall()
    if not rows:
        return ()
    counts = connection.execute(
        "SELECT a.task_id,"
        " SUM(CASE WHEN a.agreement = 'ACCEPTED' AND a.cancelled = 0"
        "          THEN 1 ELSE 0 END) AS accepted_count,"
        " SUM(CASE WHEN a.agreement = 'ACCEPTED' AND a.cancelled = 0"
        "          AND a.work_status = 'COMPLETED' THEN 1 ELSE 0 END)"
        "          AS completed_count"
        " FROM task_assignee AS a"
        " JOIN task AS t ON t.id = a.task_id"
        " WHERE t.task_type = 'CROSS_VERTICAL'"
        " GROUP BY a.task_id"
    ).fetchall()
    aggregate = {
        int(row["task_id"]): (
            int(row["accepted_count"] or 0),
            int(row["completed_count"] or 0),
        )
        for row in counts
    }
    views: list[OutstandingTaskView] = []
    for row in rows:
        accepted, completed = aggregate.get(int(row["task_id"]), (0, 0))
        people_needed = (
            None if row["people_needed"] is None else int(row["people_needed"])
        )
        unlimited = bool(int(row["people_needed_unlimited"]))
        if not _is_outstanding(
            accepted_count=accepted,
            completed_count=completed,
            assignment_mode=str(row["assignment_mode"]),
            people_needed=people_needed,
            people_needed_unlimited=unlimited,
        ):
            continue
        views.append(
            OutstandingTaskView(
                task_id=int(row["task_id"]),
                description=str(row["description"]),
                source_vertical_id=int(row["source_vertical_id"]),
                source_vertical_name=str(row["source_vertical_name"]),
                responsible_vertical_id=int(row["responsible_vertical_id"]),
                responsible_vertical_name=str(row["responsible_vertical_name"]),
                approval_state=str(row["approval_state"]),
                assignment_mode=str(row["assignment_mode"]),
                people_needed=people_needed,
                people_needed_unlimited=unlimited,
                accepted_count=accepted,
                completed_count=completed,
                created_at=str(row["created_at"]),
                elapsed_seconds=_elapsed_seconds(now, str(row["created_at"])),
            )
        )
    return tuple(views)


def get_tracking(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    now: str,
    stale_after_seconds: int = DEFAULT_FCO_PENDING_STALE_SECONDS,
) -> CoordinationTracking:
    """Return the FCO-only pending/decided/outstanding read model."""
    _require_fco(
        connection,
        actor_person_id,
        operation=OPERATION_COORDINATION_TRACKING,
        subject_id=None,
    )
    return CoordinationTracking(
        pending_requests=_pending_requests(
            connection, now, stale_after_seconds
        ),
        decided_requests=_decided_requests(connection),
        outstanding_tasks=_outstanding_tasks(connection, now),
    )


def _approval_request_item(
    connection: sqlite3.Connection, item_id: int
) -> tuple[int, tuple[int, ...]]:
    """Return the request's task id and its active recipient snapshot."""
    row = connection.execute(
        "SELECT r.task_id, t.task_type, t.approval_state,"
        " EXISTS (SELECT 1 FROM approval_decision AS d"
        "   WHERE d.request_id = r.id) AS decided"
        " FROM approval_request AS r"
        " JOIN task AS t ON t.id = r.task_id"
        " WHERE r.id = ?",
        (item_id,),
    ).fetchone()
    if row is None:
        raise CoordinationNotFoundError(
            f"approval request {item_id} not found"
        )
    if (
        str(row["task_type"]) != "CROSS_VERTICAL"
        or str(row["approval_state"]) != "PENDING"
        or int(row["decided"]) != 0
    ):
        raise CoordinationIneligibleError(REASON_ITEM_NOT_ELIGIBLE)
    recipients = connection.execute(
        "SELECT p.id FROM approval_recipient AS ar"
        " JOIN person AS p ON p.id = ar.person_id"
        " WHERE ar.request_id = ? AND p.active = 1"
        " ORDER BY p.id",
        (item_id,),
    ).fetchall()
    return int(row["task_id"]), tuple(int(item["id"]) for item in recipients)


def _live_task_row(
    connection: sqlite3.Connection, task_id: int
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT id, task_type, cancellation, approval_state, assignment_mode,"
        " people_needed, people_needed_unlimited"
        " FROM task WHERE id = ?",
        (task_id,),
    ).fetchone()


def _task_aggregate(
    connection: sqlite3.Connection, task_id: int
) -> tuple[int, int]:
    row = connection.execute(
        "SELECT SUM(CASE WHEN agreement = 'ACCEPTED' AND cancelled = 0"
        "          THEN 1 ELSE 0 END) AS accepted_count,"
        " SUM(CASE WHEN agreement = 'ACCEPTED' AND cancelled = 0"
        "          AND work_status = 'COMPLETED' THEN 1 ELSE 0 END)"
        "          AS completed_count"
        " FROM task_assignee WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    return int(row["accepted_count"] or 0), int(row["completed_count"] or 0)


def _task_item(
    connection: sqlite3.Connection, item_id: int
) -> tuple[int, tuple[int, ...]]:
    """Return the task id and its active responsible-vertical Head/AH targets."""
    row = _live_task_row(connection, item_id)
    if row is None:
        raise CoordinationNotFoundError(f"task {item_id} not found")
    if (
        str(row["task_type"]) != "CROSS_VERTICAL"
        or str(row["cancellation"]) != "ACTIVE"
        or str(row["approval_state"]) not in LIVE_APPROVAL_STATES
    ):
        raise CoordinationIneligibleError(REASON_ITEM_NOT_ELIGIBLE)
    accepted, completed = _task_aggregate(connection, item_id)
    people_needed = (
        None if row["people_needed"] is None else int(row["people_needed"])
    )
    if not _is_outstanding(
        accepted_count=accepted,
        completed_count=completed,
        assignment_mode=str(row["assignment_mode"]),
        people_needed=people_needed,
        people_needed_unlimited=bool(int(row["people_needed_unlimited"])),
    ):
        raise CoordinationIneligibleError(REASON_ITEM_NOT_ELIGIBLE)
    recipients = connection.execute(
        "SELECT DISTINCT p.id FROM person AS p"
        " JOIN person_vertical AS pv ON pv.person_id = p.id"
        " JOIN task AS t ON t.responsible_vertical_id = pv.vertical_id"
        " WHERE t.id = ? AND p.active = 1"
        " AND lower(trim(p.role)) IN ('head', 'ah')"
        " ORDER BY p.id",
        (item_id,),
    ).fetchall()
    return item_id, tuple(int(item["id"]) for item in recipients)


def _cooldown_active(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    task_id: int,
    item_type: str,
    item_id: int,
    recipient_person_id: int,
    now: str,
    cooldown_seconds: int,
) -> bool:
    row = connection.execute(
        "SELECT changed_at FROM task_history"
        " WHERE task_id = ? AND field_name = ? AND new_value = ?"
        " AND actor_person_id = ? AND reason = ?"
        " ORDER BY id DESC LIMIT 1",
        (
            task_id,
            NUDGE_FIELD_NAME,
            f"{item_type}:{item_id}",
            actor_person_id,
            f"{NUDGE_REASON_PREFIX}{recipient_person_id}",
        ),
    ).fetchone()
    if row is None:
        return False
    last = _parse_instant(str(row["changed_at"]))
    return (_parse_instant(now) - last).total_seconds() < cooldown_seconds


def _eligible_item(
    connection: sqlite3.Connection, item_type: str, item_id: int
) -> tuple[int, tuple[int, ...]]:
    if item_type == ITEM_TYPE_APPROVAL_REQUEST:
        return _approval_request_item(connection, item_id)
    if item_type == ITEM_TYPE_TASK:
        return _task_item(connection, item_id)
    raise CoordinationIneligibleError(REASON_ITEM_NOT_ELIGIBLE)


def send_nudge(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    item_type: str,
    item_id: int,
    now: str,
    cooldown_seconds: int,
) -> NudgeResult:
    """Nudge the current Head/AH targets of one eligible item (explicit only).

    One ``BEGIN IMMEDIATE`` transaction checks eligibility, the per-FCO/item/
    recipient cooldown, appends one audit row per newly nudged recipient and
    stages one notification per new audit row. If every eligible recipient is
    inside the cooldown window the transaction writes nothing and raises
    :class:`CoordinationCooldownError` (the route maps it to 409).
    """
    actor = _require_fco(
        connection,
        actor_person_id,
        operation=OPERATION_COORDINATION_NUDGE,
        subject_id=item_id,
    )
    with transaction(connection):
        task_id, recipients = _eligible_item(connection, item_type, item_id)
        if not recipients:
            raise CoordinationIneligibleError(REASON_ITEM_NOT_ELIGIBLE)
        nudged: list[int] = []
        skipped: list[int] = []
        notified = 0
        for recipient_person_id in recipients:
            if _cooldown_active(
                connection,
                actor_person_id=actor_person_id,
                task_id=task_id,
                item_type=item_type,
                item_id=item_id,
                recipient_person_id=recipient_person_id,
                now=now,
                cooldown_seconds=cooldown_seconds,
            ):
                skipped.append(recipient_person_id)
                continue
            cursor = connection.execute(
                "INSERT INTO task_history (task_id, field_name, old_value,"
                " new_value, changed_at, actor_person_id, actor_role,"
                " actor_vertical_id, reason)"
                " VALUES (?, ?, NULL, ?, ?, ?, ?, NULL, ?)",
                (
                    task_id,
                    NUDGE_FIELD_NAME,
                    f"{item_type}:{item_id}",
                    now,
                    actor_person_id,
                    str(actor["role"]),
                    f"{NUDGE_REASON_PREFIX}{recipient_person_id}",
                ),
            )
            history_id = int(cursor.lastrowid or 0)
            inserted = stage_notification(
                connection,
                event_type=EVENT_FCO_COORDINATION_NUDGE,
                recipient_person_id=recipient_person_id,
                dedupe_key=fco_coordination_nudge_key(
                    item_type, item_id, recipient_person_id, history_id
                ),
                created_at=now,
                task_id=(
                    None if item_type == ITEM_TYPE_APPROVAL_REQUEST else task_id
                ),
                approval_request_id=(
                    item_id if item_type == ITEM_TYPE_APPROVAL_REQUEST else None
                ),
            )
            notified += int(inserted)
            nudged.append(recipient_person_id)
        if not nudged:
            raise CoordinationCooldownError(REASON_NUDGE_COOLING_DOWN)
        return NudgeResult(
            item_type=item_type,
            item_id=item_id,
            nudged_person_ids=tuple(nudged),
            skipped_person_ids=tuple(skipped),
            notified=notified,
        )
