"""Formal escalation records for eligible cross-vertical work (S4a)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from backend.authorization import record_denial
from backend.db.connection import transaction
from backend.notification_events import (
    EVENT_FCO_ESCALATION_RECEIVED,
    EVENT_FCO_ESCALATION_STATUS_CHANGED,
    fco_escalation_received_key,
    fco_escalation_status_changed_key,
    stage_notification,
)

ITEM_TYPES = frozenset({"APPROVAL_REQUEST", "TASK"})
INITIAL_STATUS = "ESCALATED_TO_FCO"
ACTIVE_APPROVAL_STATES = frozenset({"NOT_REQUIRED", "APPROVED"})
NEXT_STATUS = {
    INITIAL_STATUS: "RECEIVED",
    "RECEIVED": "UNDER_REVIEW",
    "UNDER_REVIEW": "COORDINATION_IN_PROGRESS",
    "COORDINATION_IN_PROGRESS": "RESOLVED",
}


class FestivalEscalationError(Exception):
    """Base class for escalation domain failures."""


class FestivalEscalationNotFoundError(FestivalEscalationError):
    """The request, task or escalation does not exist."""


class FestivalEscalationAuthorizationError(FestivalEscalationError):
    """The actor is inactive, has the wrong role or is outside the read scope."""


class FestivalEscalationIneligibleError(FestivalEscalationError):
    """The task/request state or actor is outside the S4a eligibility rule."""


class FestivalEscalationConflictError(FestivalEscalationError):
    """The task already has an escalation record."""


class InvalidFestivalEscalationError(FestivalEscalationError):
    """The escalation item type, title or description is invalid."""


MAX_TITLE_LENGTH = 120
MAX_DESCRIPTION_LENGTH = 1000


@dataclass(frozen=True)
class Actor:
    person_id: int
    role: str
    name: str
    vertical_id: int | None


@dataclass(frozen=True)
class EscalationSummary:
    """Escalation metadata attached to task/approval reads."""

    id: int
    title: str
    description: str | None
    status: str
    raised_at: str
    updated_at: str


def _clean_title(title: str | None) -> str:
    cleaned = "" if title is None else title.strip()
    if not cleaned or len(cleaned) > MAX_TITLE_LENGTH:
        raise InvalidFestivalEscalationError(
            "title must be nonblank and at most 120 characters"
        )
    return cleaned


def _clean_description(description: str | None) -> str | None:
    if description is None:
        return None
    cleaned = description.strip()
    if not cleaned or len(cleaned) > MAX_DESCRIPTION_LENGTH:
        raise InvalidFestivalEscalationError(
            "description must be nonblank and at most 1000 characters"
        )
    return cleaned


def _actor(
    connection: sqlite3.Connection,
    person_id: int,
    *,
    operation: str = "COORDINATION_ESCALATION_ACCESS",
    subject_id: int | None = None,
) -> Actor:
    row = connection.execute(
        "SELECT p.id, p.name, p.role, p.active,"
        " (SELECT pv.vertical_id FROM person_vertical AS pv"
        "   WHERE pv.person_id = p.id ORDER BY pv.vertical_id LIMIT 1) AS vertical_id"
        " FROM person AS p WHERE p.id = ?",
        (person_id,),
    ).fetchone()
    if row is None or int(row["active"]) != 1:
        record_denial(
            connection,
            actor_person_id=person_id,
            operation=operation,
            subject_type="TASK_ESCALATION",
            subject_id=subject_id,
            reason="INACTIVE",
        )
        raise FestivalEscalationAuthorizationError("INACTIVE")
    return Actor(
        person_id=int(row["id"]),
        role=str(row["role"]),
        name=str(row["name"]),
        vertical_id=None if row["vertical_id"] is None else int(row["vertical_id"]),
    )


def _is_involved(
    connection: sqlite3.Connection,
    *,
    actor: Actor,
    task_id: int,
    requester_id: int,
    request_id: int | None,
    responsible_vertical_id: int,
    source_vertical_id: int,
) -> bool:
    if actor.person_id == requester_id:
        return True
    if request_id is not None:
        recipient = connection.execute(
            "SELECT 1 FROM approval_recipient"
            " WHERE request_id = ? AND person_id = ?",
            (request_id, actor.person_id),
        ).fetchone()
        if recipient is not None:
            return True
    assigned = connection.execute(
        "SELECT 1 FROM task_assignee AS a"
        " JOIN person_vertical AS pv ON pv.person_id = a.person_id"
        " WHERE a.task_id = ? AND a.person_id = ?"
        " AND pv.vertical_id = ? AND a.cancelled = 0",
        (task_id, actor.person_id, responsible_vertical_id),
    ).fetchone()
    if assigned is not None:
        return True
    if actor.role.strip().casefold() != "head":
        return False
    return connection.execute(
        "SELECT 1 FROM person_vertical WHERE person_id = ?"
        " AND vertical_id IN (?, ?) LIMIT 1",
        (actor.person_id, source_vertical_id, responsible_vertical_id),
    ).fetchone() is not None


def _request_task(
    connection: sqlite3.Connection, request_id: int
) -> tuple[sqlite3.Row, int]:
    row = connection.execute(
        "SELECT r.id AS request_id, r.task_id, r.requested_by,"
        " t.task_type, t.approval_state, t.cancellation,"
        " t.source_vertical_id, t.responsible_vertical_id"
        " FROM approval_request AS r JOIN task AS t ON t.id = r.task_id"
        " WHERE r.id = ?",
        (request_id,),
    ).fetchone()
    if row is None:
        raise FestivalEscalationNotFoundError("approval request not found")
    decided = connection.execute(
        "SELECT decision FROM approval_decision WHERE request_id = ?", (request_id,)
    ).fetchone()
    approval_state = str(row["approval_state"])
    pending = approval_state == "PENDING" and decided is None
    denied = (
        approval_state == "DENIED"
        and decided is not None
        and str(decided["decision"]) == "DENIED"
    )
    if (
        str(row["task_type"]) != "CROSS_VERTICAL"
        or str(row["cancellation"]) != "ACTIVE"
        or not (pending or denied)
    ):
        raise FestivalEscalationIneligibleError(
            "request is not pending or denied cross-vertical work"
        )
    return row, int(row["requested_by"])


def _live_task(connection: sqlite3.Connection, task_id: int) -> sqlite3.Row:
    row = connection.execute(
        "SELECT id, creator_id, task_type, approval_state, cancellation,"
        " source_vertical_id, responsible_vertical_id"
        " FROM task WHERE id = ?",
        (task_id,),
    ).fetchone()
    if row is None:
        raise FestivalEscalationNotFoundError("task not found")
    declined = connection.execute(
        "SELECT 1 FROM notification WHERE task_id = ? AND event_type = 'TASK_DECLINED'",
        (task_id,),
    ).fetchone() is not None
    if (
        str(row["task_type"]) != "CROSS_VERTICAL"
        or (str(row["cancellation"]) != "ACTIVE" and not declined)
        or str(row["approval_state"]) not in ACTIVE_APPROVAL_STATES
    ):
        raise FestivalEscalationIneligibleError("task is not live cross-vertical work")
    work = connection.execute(
        "SELECT SUM(CASE WHEN agreement = 'ACCEPTED' AND cancelled = 0"
        " THEN 1 ELSE 0 END) AS accepted_count,"
        " SUM(CASE WHEN agreement = 'ACCEPTED' AND cancelled = 0"
        " AND work_status = 'COMPLETED' THEN 1 ELSE 0 END) AS completed_count"
        " FROM task_assignee WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    accepted = int(work["accepted_count"] or 0)
    completed = int(work["completed_count"] or 0)
    if accepted > 0 and completed >= accepted:
        raise FestivalEscalationIneligibleError("task is completed")
    return row


def _append_action(
    connection: sqlite3.Connection,
    *,
    escalation_id: int,
    action_type: str,
    old_status: str | None,
    new_status: str | None,
    details: str | None,
    actor: Actor,
    acted_at: str,
) -> None:
    connection.execute(
        "INSERT INTO task_escalation_action"
        " (escalation_id, action_type, old_status, new_status, details,"
        " actor_person_id, actor_role, actor_vertical_id, acted_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            escalation_id, action_type, old_status, new_status, details,
            actor.person_id, actor.role, actor.vertical_id, acted_at,
        ),
    )


def record_approval_decision_action(
    connection: sqlite3.Connection,
    *,
    escalation_id: int,
    status: str,
    details: str | None,
    actor_person_id: int,
    actor_role: str,
    actor_vertical_id: int | None,
    acted_at: str,
) -> int:
    """Append an ``APPROVAL_DECISION`` action inside the caller's transaction.

    The escalation status is recorded unchanged in both status columns: the
    override resolves the underlying approval request without advancing the
    coordination lifecycle.
    """
    cursor = connection.execute(
        "INSERT INTO task_escalation_action"
        " (escalation_id, action_type, old_status, new_status, details,"
        " actor_person_id, actor_role, actor_vertical_id, acted_at)"
        " VALUES (?, 'APPROVAL_DECISION', ?, ?, ?, ?, ?, ?, ?)",
        (
            escalation_id, status, status, details,
            actor_person_id, actor_role, actor_vertical_id, acted_at,
        ),
    )
    action_id = cursor.lastrowid
    if action_id is None:
        raise FestivalEscalationError(
            "approval decision action insert returned no id"
        )
    return int(action_id)


def _insert_escalation(
    connection: sqlite3.Connection,
    *,
    task_id: int,
    approval_request_id: int | None,
    title: str,
    description: str | None,
    actor: Actor,
    now: str,
) -> tuple[int, int]:
    """Insert the escalation row, its RAISED action and FCO receipts.

    Runs inside the caller's transaction so the task decline path can cancel,
    notify and escalate atomically.
    """
    cursor = connection.execute(
        "INSERT INTO task_escalation"
        " (task_id, approval_request_id, title, reason, raised_by_person_id,"
        " status, raised_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            task_id,
            approval_request_id,
            title,
            description,
            actor.person_id,
            INITIAL_STATUS,
            now,
            now,
        ),
    )
    escalation_id = cursor.lastrowid
    if escalation_id is None:
        raise FestivalEscalationError("escalation insert returned no id")
    escalation_id = int(escalation_id)
    _append_action(
        connection,
        escalation_id=escalation_id,
        action_type="RAISED",
        old_status=None,
        new_status=INITIAL_STATUS,
        details=description,
        actor=actor,
        acted_at=now,
    )
    fcos = connection.execute(
        "SELECT id FROM person WHERE active = 1"
        " AND lower(trim(role)) = 'fco' ORDER BY id"
    ).fetchall()
    notified = 0
    for fco in fcos:
        recipient_id = int(fco["id"])
        if stage_notification(
            connection,
            event_type=EVENT_FCO_ESCALATION_RECEIVED,
            recipient_person_id=recipient_id,
            dedupe_key=fco_escalation_received_key(escalation_id, recipient_id),
            created_at=now,
            task_id=task_id,
        ):
            notified += 1
    return escalation_id, notified


def record_decline_on_escalation(
    connection: sqlite3.Connection,
    *,
    task_id: int,
    actor_person_id: int,
    reason: str,
    now: str,
) -> int | None:
    """Record the decline only when someone already escalated the task."""
    existing = connection.execute(
        "SELECT id, status FROM task_escalation WHERE task_id = ?", (task_id,)
    ).fetchone()
    if existing is None:
        return None
    actor = _actor(
        connection,
        actor_person_id,
        operation="COORDINATION_ESCALATION_RAISE",
        subject_id=task_id,
    )
    escalation_id = int(existing["id"])
    status = str(existing["status"])
    _append_action(
        connection,
        escalation_id=escalation_id,
        action_type="COORDINATION_NOTE",
        old_status=status,
        new_status=status,
        details=reason,
        actor=actor,
        acted_at=now,
    )
    connection.execute(
        "UPDATE task_escalation SET updated_at = ? WHERE id = ?",
        (now, escalation_id),
    )
    return escalation_id


def raise_escalation(
    connection: sqlite3.Connection,
    *,
    actor_person_id: int,
    item_type: str,
    item_id: int,
    title: str | None,
    description: str | None,
    now: str,
) -> tuple[dict[str, object], int]:
    """Create an escalation without changing the original task/request state."""
    actor = _actor(
        connection,
        actor_person_id,
        operation="COORDINATION_ESCALATION_RAISE",
        subject_id=item_id,
    )
    if actor.role.strip().casefold() not in {"head", "ah"}:
        record_denial(
            connection,
            actor_person_id=actor.person_id,
            operation="COORDINATION_ESCALATION_RAISE",
            subject_type="TASK_ESCALATION",
            subject_id=item_id,
            reason="NOT_HEAD_OR_AH",
        )
        raise FestivalEscalationAuthorizationError("NOT_HEAD_OR_AH")
    if item_type not in ITEM_TYPES:
        raise InvalidFestivalEscalationError("unknown escalation item type")
    cleaned_title = _clean_title(title)
    cleaned_description = _clean_description(description)

    try:
        with transaction(connection):
            if item_type == "APPROVAL_REQUEST":
                item, requester_id = _request_task(connection, item_id)
                task_id = int(item["task_id"])
                request_id: int | None = item_id
            else:
                item = _live_task(connection, item_id)
                task_id = item_id
                requester_id = int(item["creator_id"])
                linked = connection.execute(
                    "SELECT id FROM approval_request WHERE task_id = ?"
                    " ORDER BY id LIMIT 1",
                    (task_id,),
                ).fetchone()
                request_id = None if linked is None else int(linked["id"])
            source_vertical_id = item["source_vertical_id"]
            responsible_vertical_id = item["responsible_vertical_id"]
            if source_vertical_id is None or responsible_vertical_id is None:
                raise FestivalEscalationIneligibleError(
                    "only cross-vertical work can be escalated"
                )
            if not _is_involved(
                connection,
                actor=actor,
                task_id=task_id,
                requester_id=requester_id,
                request_id=request_id,
                responsible_vertical_id=int(responsible_vertical_id),
                source_vertical_id=int(source_vertical_id),
            ):
                raise FestivalEscalationAuthorizationError("NOT_INVOLVED")
            existing = connection.execute(
                "SELECT id, approval_request_id, status, title, reason,"
                " raised_by_person_id, raised_at FROM task_escalation"
                " WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            if existing is not None:
                # Reuse the task's existing escalation, preserving its link to
                # the task/request and appending the new explicit raise note.
                escalation_id = int(existing["id"])
                status = str(existing["status"])
                note = cleaned_description or cleaned_title
                _append_action(
                    connection,
                    escalation_id=escalation_id,
                    action_type="COORDINATION_NOTE",
                    old_status=status,
                    new_status=status,
                    details=note,
                    actor=actor,
                    acted_at=now,
                )
                linked_request = existing["approval_request_id"]
                if linked_request is None and request_id is not None:
                    connection.execute(
                        "UPDATE task_escalation SET approval_request_id = ?"
                        " WHERE id = ?",
                        (request_id, escalation_id),
                    )
                    linked_request = request_id
                connection.execute(
                    "UPDATE task_escalation SET updated_at = ? WHERE id = ?",
                    (now, escalation_id),
                )
                return {
                    "id": escalation_id,
                    "task_id": task_id,
                    "approval_request_id": (
                        None if linked_request is None else int(linked_request)
                    ),
                    "title": str(existing["title"]),
                    "description": existing["reason"],
                    "raised_by_person_id": int(existing["raised_by_person_id"]),
                    "status": status,
                    "raised_at": str(existing["raised_at"]),
                    "updated_at": now,
                }, 0
            escalation_id, notified = _insert_escalation(
                connection,
                task_id=task_id,
                approval_request_id=request_id,
                title=cleaned_title,
                description=cleaned_description,
                actor=actor,
                now=now,
            )
            return {
                "id": escalation_id,
                "task_id": task_id,
                "approval_request_id": request_id,
                "title": cleaned_title,
                "description": cleaned_description,
                "raised_by_person_id": actor.person_id,
                "status": INITIAL_STATUS,
                "raised_at": now,
                "updated_at": now,
            }, notified
    except FestivalEscalationAuthorizationError as error:
        if str(error) == "NOT_INVOLVED":
            record_denial(
                connection,
                actor_person_id=actor.person_id,
                operation="COORDINATION_ESCALATION_RAISE",
                subject_type="TASK_ESCALATION",
                subject_id=item_id,
                reason="NOT_INVOLVED",
            )
        raise


def _detail(connection: sqlite3.Connection, escalation_id: int) -> dict[str, object]:
    row = connection.execute(
        "SELECT e.id, e.task_id, e.approval_request_id, e.title, e.reason,"
        " e.raised_by_person_id, e.status, e.raised_at, e.updated_at,"
        " e.handler_person_id, raiser.name AS raiser_name, raiser.role AS raiser_role,"
        " t.description, t.task_type, t.approval_state, t.cancellation, t.created_at,"
        " t.source_vertical_id, source.name AS source_vertical_name,"
        " t.responsible_vertical_id, responsible.name AS responsible_vertical_name,"
        " r.request_message"
        " FROM task_escalation AS e"
        " JOIN task AS t ON t.id = e.task_id"
        " JOIN person AS raiser ON raiser.id = e.raised_by_person_id"
        " LEFT JOIN vertical AS source ON source.id = t.source_vertical_id"
        " LEFT JOIN vertical AS responsible"
        "   ON responsible.id = t.responsible_vertical_id"
        " LEFT JOIN approval_request AS r ON r.id = e.approval_request_id"
        " WHERE e.id = ?",
        (escalation_id,),
    ).fetchone()
    if row is None:
        raise FestivalEscalationNotFoundError("escalation not found")
    actions = connection.execute(
        "SELECT a.id, a.action_type, a.old_status, a.new_status, a.details,"
        " a.actor_person_id, p.name AS actor_name, a.actor_role, a.acted_at"
        " FROM task_escalation_action AS a"
        " JOIN person AS p ON p.id = a.actor_person_id"
        " WHERE a.escalation_id = ? ORDER BY a.acted_at, a.id",
        (escalation_id,),
    ).fetchall()
    task_history = connection.execute(
        "SELECT id, field_name, old_value, new_value, changed_at, actor_role"
        " FROM task_history WHERE task_id = ?"
        " AND field_name IN ('approval_state', 'work_status', 'cancellation')"
        " ORDER BY changed_at, id",
        (int(row["task_id"]),),
    ).fetchall()
    return {
        "id": int(row["id"]),
        "task_id": int(row["task_id"]),
        "approval_request_id": (
            None if row["approval_request_id"] is None else int(row["approval_request_id"])
        ),
        "title": str(row["title"]),
        "description": row["reason"],
        "status": str(row["status"]),
        "raised_at": str(row["raised_at"]),
        "updated_at": str(row["updated_at"]),
        "raised_by": {
            "person_id": int(row["raised_by_person_id"]),
            "name": str(row["raiser_name"]),
            "role": str(row["raiser_role"]),
        },
        "handler_person_id": (
            None if row["handler_person_id"] is None else int(row["handler_person_id"])
        ),
        "task": {
            "id": int(row["task_id"]),
            "description": str(row["description"]),
            "task_type": str(row["task_type"]),
            "approval_state": str(row["approval_state"]),
            "cancellation": str(row["cancellation"]),
            "created_at": str(row["created_at"]),
            "source_vertical_id": (
                None
                if row["source_vertical_id"] is None
                else int(row["source_vertical_id"])
            ),
            "source_vertical_name": (
                None
                if row["source_vertical_name"] is None
                else str(row["source_vertical_name"])
            ),
            "responsible_vertical_id": (
                None
                if row["responsible_vertical_id"] is None
                else int(row["responsible_vertical_id"])
            ),
            "responsible_vertical_name": (
                None
                if row["responsible_vertical_name"] is None
                else str(row["responsible_vertical_name"])
            ),
            "request_message": row["request_message"],
        },
        "history": [
            {
                "id": int(item["id"]),
                "action_type": str(item["action_type"]),
                "old_status": item["old_status"],
                "new_status": item["new_status"],
                "details": item["details"],
                "actor_person_id": int(item["actor_person_id"]),
                "actor_name": str(item["actor_name"]),
                "actor_role": str(item["actor_role"]),
                "acted_at": str(item["acted_at"]),
            }
            for item in actions
        ],
        "task_history": [
            {
                "id": int(item["id"]),
                "field_name": str(item["field_name"]),
                "old_value": item["old_value"],
                "new_value": item["new_value"],
                "changed_at": str(item["changed_at"]),
                "actor_role": str(item["actor_role"]),
            }
            for item in task_history
        ],
    }


def fco_inbox(
    connection: sqlite3.Connection, *, actor_person_id: int
) -> tuple[dict[str, object], ...]:
    actor = _actor(
        connection, actor_person_id, operation="COORDINATION_ESCALATION_LIST"
    )
    if actor.role.strip().casefold() != "fco":
        record_denial(
            connection,
            actor_person_id=actor.person_id,
            operation="COORDINATION_ESCALATION_LIST",
            subject_type="TASK_ESCALATION",
            subject_id=None,
            reason="NOT_FCO",
        )
        raise FestivalEscalationAuthorizationError("NOT_FCO")
    rows = connection.execute(
        "SELECT id FROM task_escalation ORDER BY raised_at, id"
    ).fetchall()
    return tuple(_detail(connection, int(row["id"])) for row in rows)


def read_escalation(
    connection: sqlite3.Connection,
    escalation_id: int,
    *,
    actor_person_id: int,
) -> dict[str, object]:
    actor = _actor(
        connection,
        actor_person_id,
        operation="COORDINATION_ESCALATION_READ",
        subject_id=escalation_id,
    )
    row = connection.execute(
        "SELECT id, raised_by_person_id, status, title, reason, raised_at,"
        " updated_at FROM task_escalation WHERE id = ?",
        (escalation_id,),
    ).fetchone()
    if row is None:
        raise FestivalEscalationNotFoundError("escalation not found")
    if actor.role.strip().casefold() == "fco":
        return _detail(connection, escalation_id)
    if (
        actor.role.strip().casefold() not in {"head", "ah"}
        or int(row["raised_by_person_id"]) != actor.person_id
    ):
        record_denial(
            connection,
            actor_person_id=actor.person_id,
            operation="COORDINATION_ESCALATION_READ",
            subject_type="TASK_ESCALATION",
            subject_id=escalation_id,
            reason="NOT_OWNER",
        )
        raise FestivalEscalationAuthorizationError("NOT_OWNER")
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "description": row["reason"],
        "status": str(row["status"]),
        "raised_at": str(row["raised_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _require_fco(
    connection: sqlite3.Connection,
    actor: Actor,
    *,
    operation: str,
    subject_id: int,
) -> None:
    if actor.role.strip().casefold() != "fco":
        record_denial(
            connection,
            actor_person_id=actor.person_id,
            operation=operation,
            subject_type="TASK_ESCALATION",
            subject_id=subject_id,
            reason="NOT_FCO",
        )
        raise FestivalEscalationAuthorizationError("NOT_FCO")


def _status_recipients(
    connection: sqlite3.Connection, escalation_id: int
) -> tuple[tuple[int, ...], int]:
    row = connection.execute(
        "SELECT e.task_id, e.raised_by_person_id, e.approval_request_id,"
        " t.source_vertical_id, t.responsible_vertical_id"
        " FROM task_escalation AS e JOIN task AS t ON t.id = e.task_id"
        " WHERE e.id = ?",
        (escalation_id,),
    ).fetchone()
    if row is None:
        raise FestivalEscalationNotFoundError("escalation not found")
    recipients = {int(row["raised_by_person_id"])}
    request_id = row["approval_request_id"]
    if request_id is not None:
        recipients.update(
            int(item["person_id"])
            for item in connection.execute(
                "SELECT person_id FROM approval_recipient WHERE request_id = ?",
                (int(request_id),),
            ).fetchall()
        )
    vertical_ids = [
        int(value)
        for value in (row["source_vertical_id"], row["responsible_vertical_id"])
        if value is not None
    ]
    if vertical_ids:
        placeholders = ",".join("?" for _ in vertical_ids)
        recipients.update(
            int(item["person_id"])
            for item in connection.execute(
                "SELECT DISTINCT pv.person_id FROM person_vertical AS pv"
                " JOIN person AS p ON p.id = pv.person_id"
                " WHERE p.active = 1 AND lower(trim(p.role)) = 'head'"
                f" AND pv.vertical_id IN ({placeholders})",
                tuple(vertical_ids),
            ).fetchall()
        )
    active = connection.execute(
        "SELECT id FROM person WHERE active = 1 AND id IN ("
        + ",".join("?" for _ in recipients)
        + ")",
        tuple(sorted(recipients)),
    ).fetchall()
    return tuple(int(item["id"]) for item in active), int(row["task_id"])


def _stage_status_notifications(
    connection: sqlite3.Connection,
    *,
    escalation_id: int,
    history_id: int,
    task_id: int,
    recipients: tuple[int, ...],
    now: str,
) -> int:
    staged = 0
    for recipient_id in recipients:
        if stage_notification(
            connection,
            event_type=EVENT_FCO_ESCALATION_STATUS_CHANGED,
            recipient_person_id=recipient_id,
            dedupe_key=fco_escalation_status_changed_key(
                escalation_id, history_id, recipient_id
            ),
            created_at=now,
            task_id=task_id,
        ):
            staged += 1
    return staged


def advance_escalation(
    connection: sqlite3.Connection,
    escalation_id: int,
    *,
    actor_person_id: int,
    new_status: str,
    now: str,
    note: str | None = None,
) -> dict[str, object]:
    """Advance one escalation exactly one step and audit its FCO actor."""
    actor = _actor(
        connection,
        actor_person_id,
        operation="COORDINATION_ESCALATION_STATUS",
        subject_id=escalation_id,
    )
    _require_fco(
        connection,
        actor,
        operation="COORDINATION_ESCALATION_STATUS",
        subject_id=escalation_id,
    )
    cleaned_note: str | None = None
    if note is not None:
        cleaned_note = note.strip()
        if not cleaned_note or len(cleaned_note) > 1000:
            raise InvalidFestivalEscalationError(
                "action details must be nonblank and at most 1000 characters"
            )
    with transaction(connection):
        row = connection.execute(
            "SELECT status, handler_person_id FROM task_escalation WHERE id = ?",
            (escalation_id,),
        ).fetchone()
        if row is None:
            raise FestivalEscalationNotFoundError("escalation not found")
        old_status = str(row["status"])
        if old_status not in NEXT_STATUS or NEXT_STATUS[old_status] != new_status:
            raise FestivalEscalationIneligibleError("status is not the next forward state")
        if cleaned_note is not None:
            _append_action(
                connection,
                escalation_id=escalation_id,
                action_type="COORDINATION_NOTE",
                old_status=old_status,
                new_status=old_status,
                details=cleaned_note,
                actor=actor,
                acted_at=now,
            )
        _append_action(
            connection,
            escalation_id=escalation_id,
            action_type="STATUS_CHANGED",
            old_status=old_status,
            new_status=new_status,
            details=None,
            actor=actor,
            acted_at=now,
        )
        history_id = int(connection.execute("SELECT last_insert_rowid()").fetchone()[0])
        handler_id = row["handler_person_id"]
        if new_status == "RECEIVED" and handler_id is None:
            handler_id = actor.person_id
        cursor = connection.execute(
            "UPDATE task_escalation SET status = ?, updated_at = ?,"
            " handler_person_id = ? WHERE id = ? AND status = ?",
            (new_status, now, handler_id, escalation_id, old_status),
        )
        if cursor.rowcount != 1:
            raise FestivalEscalationConflictError(
                "escalation changed during the transition"
            )
        recipients, task_id = _status_recipients(connection, escalation_id)
        _stage_status_notifications(
            connection,
            escalation_id=escalation_id,
            history_id=history_id,
            task_id=task_id,
            recipients=recipients,
            now=now,
        )
        return {
            "id": escalation_id,
            "status": new_status,
            "handler_person_id": handler_id,
            "updated_at": now,
        }


def record_coordination_action(
    connection: sqlite3.Connection,
    escalation_id: int,
    *,
    actor_person_id: int,
    details: str,
    now: str,
) -> dict[str, object]:
    """Append an FCO coordination action without changing escalation state."""
    actor = _actor(
        connection,
        actor_person_id,
        operation="COORDINATION_ESCALATION_ACTION",
        subject_id=escalation_id,
    )
    _require_fco(
        connection,
        actor,
        operation="COORDINATION_ESCALATION_ACTION",
        subject_id=escalation_id,
    )
    cleaned = details.strip()
    if not cleaned or len(cleaned) > 1000:
        raise InvalidFestivalEscalationError(
            "action details must be nonblank and at most 1000 characters"
        )
    with transaction(connection):
        row = connection.execute(
            "SELECT status FROM task_escalation WHERE id = ?", (escalation_id,)
        ).fetchone()
        if row is None:
            raise FestivalEscalationNotFoundError("escalation not found")
        cursor = connection.execute(
            "INSERT INTO task_escalation_action"
            " (escalation_id, action_type, old_status, new_status, details,"
            " actor_person_id, actor_role, actor_vertical_id, acted_at)"
            " VALUES (?, 'COORDINATION_NOTE', ?, ?, ?, ?, ?, ?, ?)",
            (
                escalation_id, str(row["status"]), str(row["status"]), cleaned,
                actor.person_id, actor.role, actor.vertical_id, now,
            ),
        )
        action_id = cursor.lastrowid
        if action_id is None:
            raise FestivalEscalationError("coordination action insert returned no id")
        return {"id": int(action_id), "details": cleaned, "acted_at": now}
