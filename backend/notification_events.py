"""Shared notification staging (Phase 7 S4; FR-NOT-02/FR-NOT-04/FR-NOT-05).

Rows only: this module never delivers anything (Phase 11 owns transport) and
never raises on a duplicate. ``stage_notification`` is the moved
``review._insert_notification`` (plan §4.4, no new semantics): one row per
``dedupe_key``, ``ON CONFLICT DO NOTHING``, returning whether a row was
inserted so a retry can be distinguished from a first attempt (FR-NOT-05,
NFR-REL-01).

The event labels follow ``0008``'s deliberate free-text storage; the six task
lifecycle labels are the vocabulary the Phase 7 task service stages. Their
dedupe keys are ``<event>:<task_id>:<person_id>`` so one recipient receives at
most one notification per task event.
"""

from __future__ import annotations

import sqlite3

# Phase 2/6 event labels (moved from ``review.py``; the values are unchanged).
EVENT_PROPOSAL_READY = "PROPOSAL_READY"
EVENT_TASK_ASSIGNED = "TASK_ASSIGNED"
EVENT_OPEN_TASK_AVAILABLE = "OPEN_TASK_AVAILABLE"
EVENT_CROSS_VERTICAL_REQUEST = "CROSS_VERTICAL_REQUEST"
EVENT_HEAD_CROSS_VERTICAL_TASK = "HEAD_CROSS_VERTICAL_TASK"

# Phase 8 decision label (plan §4.4): the requester hears the decision.
EVENT_CROSS_VERTICAL_DECISION = "CROSS_VERTICAL_DECISION"

# Phase 11 announcement fan-out label (plan §4.5). One row per recipient.
EVENT_ANNOUNCEMENT = "ANNOUNCEMENT"

# S2b explicit FCO coordination nudge (SPEC §5.2 item 10). One row per nudge
# recipient; never a scheduled reminder.
EVENT_FCO_COORDINATION_NUDGE = "FCO_COORDINATION_NUDGE"

# S4a formal escalation receipt to active FCOs.
EVENT_FCO_ESCALATION_RECEIVED = "FCO_ESCALATION_RECEIVED"
EVENT_FCO_ESCALATION_STATUS_CHANGED = "FCO_ESCALATION_STATUS_CHANGED"

# S2c festival-level task assignment (SPEC §4.6). Assignment and every
# meaningful status change/cancellation reuse these two labels.
EVENT_FESTIVAL_TASK_ASSIGNED = "FESTIVAL_TASK_ASSIGNED"
EVENT_FESTIVAL_TASK_STATUS_CHANGED = "FESTIVAL_TASK_STATUS_CHANGED"

# Phase 7 task lifecycle labels (plan §4.4). No other vocabulary is invented.
EVENT_ASSIGNEE_ACCEPTED = "ASSIGNEE_ACCEPTED"
EVENT_ASSIGNEE_DENIED = "ASSIGNEE_DENIED"
EVENT_WORK_COMPLETED = "WORK_COMPLETED"
EVENT_TASK_EDITED = "TASK_EDITED"
EVENT_TASK_REASSIGNED = "TASK_REASSIGNED"
EVENT_TASK_CANCELLED = "TASK_CANCELLED"

# Hybrid cross-vertical model: the receiving Head declines a Head-created task.
# This is a separate event, not a seventh task-lifecycle label.
EVENT_TASK_DECLINED = "TASK_DECLINED"

# FCO-created task coordination notice to the relevant Head(s).
EVENT_FCO_VERTICAL_TASK_CREATED = "FCO_VERTICAL_TASK_CREATED"

# Hierarchical delegation lifecycle labels (owner decision 2026-12-26).
EVENT_TASK_DELEGATED = "TASK_DELEGATED"
EVENT_DELEGATION_ACCEPTED = "DELEGATION_ACCEPTED"
EVENT_DELEGATION_DENIED = "DELEGATION_DENIED"
EVENT_DELEGATION_PROGRESS = "DELEGATION_PROGRESS"
EVENT_DELEGATION_COMPLETED = "DELEGATION_COMPLETED"
EVENT_DELEGATION_CANCELLED = "DELEGATION_CANCELLED"
EVENT_DELEGATION_REASSIGNED = "DELEGATION_REASSIGNED"

# Dynamic volunteer roster & leave request events (Slices 3 & 4).
EVENT_VOLUNTEER_SHARED_VERTICAL = "VOLUNTEER_SHARED_VERTICAL"
EVENT_ASSIGNEE_REMOVED_FROM_VERTICAL = "ASSIGNEE_REMOVED_FROM_VERTICAL"
EVENT_LEAVE_REQUEST_CREATED = "LEAVE_REQUEST_CREATED"
EVENT_LEAVE_REQUEST_DECIDED = "LEAVE_REQUEST_DECIDED"

TASK_LIFECYCLE_EVENTS = frozenset(
    {
        EVENT_ASSIGNEE_ACCEPTED,
        EVENT_ASSIGNEE_DENIED,
        EVENT_WORK_COMPLETED,
        EVENT_TASK_EDITED,
        EVENT_TASK_REASSIGNED,
        EVENT_TASK_CANCELLED,
    }
)


def stage_notification(
    connection: sqlite3.Connection,
    *,
    event_type: str,
    recipient_person_id: int,
    dedupe_key: str,
    created_at: str,
    proposal_id: int | None = None,
    task_id: int | None = None,
    approval_request_id: int | None = None,
    announcement_id: int | None = None,
    leave_request_id: int | None = None,
    subject_person_id: int | None = None,
    task_history_id: int | None = None,
) -> bool:
    """Stage one notification row, returning whether it was newly inserted."""
    cursor = connection.execute(
        "INSERT INTO notification (event_type, recipient_person_id, dedupe_key,"
        " proposal_id, task_id, approval_request_id, announcement_id,"
        " leave_request_id, subject_person_id, task_history_id, delivery_state, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)"
        " ON CONFLICT (dedupe_key) DO NOTHING",
        (
            event_type,
            recipient_person_id,
            dedupe_key,
            proposal_id,
            task_id,
            approval_request_id,
            announcement_id,
            leave_request_id,
            subject_person_id,
            task_history_id,
            created_at,
        ),
    )
    return cursor.rowcount == 1


def proposal_ready_key(proposal_id: int) -> str:
    """Dedupe key for the reviewer notification of one proposal (FR-PRP-17)."""
    return f"{EVENT_PROPOSAL_READY}:{proposal_id}"


def task_assignee_key(event_type: str, task_id: int, person_id: int) -> str:
    """Dedupe key for one task event delivered to one person."""
    return f"{event_type}:{task_id}:{person_id}"


def approval_request_key(request_id: int, person_id: int) -> str:
    """Dedupe key for one cross-vertical approval request and recipient."""
    return f"{EVENT_CROSS_VERTICAL_REQUEST}:{request_id}:{person_id}"


def cross_vertical_decision_key(request_id: int, person_id: int) -> str:
    """Dedupe key for one approval decision delivered to one person."""
    return f"{EVENT_CROSS_VERTICAL_DECISION}:{request_id}:{person_id}"


def cross_vertical_override_decision_key(request_id: int, person_id: int) -> str:
    """Dedupe key for an FCO override decision delivered to one person.

    Distinct from the original decision key so an override after an earlier
    denial stages a fresh notice while retries remain deduplicated.
    """
    return f"{EVENT_CROSS_VERTICAL_DECISION}:override:{request_id}:{person_id}"


def announcement_key(announcement_id: int, person_id: int) -> str:
    """Dedupe key for one announcement delivered to one recipient (plan §4.5)."""
    return f"{EVENT_ANNOUNCEMENT}:{announcement_id}:{person_id}"


def fco_coordination_nudge_key(
    item_type: str, item_id: int, person_id: int, history_id: int
) -> str:
    """Dedupe key for one explicit nudge of one item to one recipient.

    The audit row id keeps a later, legitimate nudge (after the cooldown) from
    colliding with the earlier one while a retry of the same write is still
    deduplicated by the notification row it already staged.
    """
    return (
        f"{EVENT_FCO_COORDINATION_NUDGE}:{item_type}:{item_id}:"
        f"{person_id}:{history_id}"
    )


def fco_escalation_received_key(escalation_id: int, person_id: int) -> str:
    """Dedupe key for one received-escalation notification per FCO."""
    return f"{EVENT_FCO_ESCALATION_RECEIVED}:{escalation_id}:{person_id}"


def fco_escalation_status_changed_key(
    escalation_id: int, action_id: int, person_id: int
) -> str:
    """Dedupe one status-change notice per escalation action and recipient."""
    return f"{EVENT_FCO_ESCALATION_STATUS_CHANGED}:{escalation_id}:{action_id}:{person_id}"


def delegation_event_key(
    event_type: str,
    task_id: int,
    delegation_id: int,
    person_id: int,
    history_id: int,
) -> str:
    """Dedupe key for one delegation event delivered to one person.

    The history row id distinguishes legitimate repeated milestones while a
    retry of the same write keeps the same key and inserts nothing.
    """
    return (
        f"{event_type}:{task_id}:{delegation_id}:{person_id}:{history_id}"
    )


def festival_task_event_key(
    event_type: str, task_id: int, person_id: int, history_id: int
) -> str:
    """Dedupe key for one migrated festival-task event delivered to one person.

    Kept so a migrated notification keeps its original dedupe key (FR-NOT-05).
    """
    return f"{event_type}:{task_id}:{person_id}:{history_id}"
