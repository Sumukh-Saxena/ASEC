"""Structured alerts (plan §4.6.5).

The Phase 9 alert surface is intentionally small: one immutable :class:`Alert`,
one per-process :class:`AlertMemo`, and one log-backed sender behind a
protocol. A push or Discord sender is a Phase 11 concern and plugs into the
same protocol.

Alerts never carry message content, Discord user identifiers or credentials;
they carry the rule, severity, the observed value, the threshold and a short
operator-facing description (NFR-SEC-01, plan §4.9).
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from backend.config import AlertSettings
    from backend.health import HealthSnapshot

logger = logging.getLogger("asec.alerts")

#: Rule name for a message that arrived with no content, no attachment and no
#: embed (owner addition to W5; Discord's Message Content intent is the likely
#: cause when this happens for a whole page).
EMPTY_CONTENT_RULE = "EMPTY_CONTENT"

#: Rule name for a group whose live poll or ingestion keeps failing; the clock
#: for that group is held until a poll succeeds again (W8a).
POLL_FAILURE_RULE = "POLL_FAILURE"

#: A bucket that has not reached PROCESSED for longer than the limit; the
#: worker is behind or stalled (plan §4.6.5).
OLDEST_BUCKET_RULE = "OLDEST_BUCKET"

#: Unknown senders in the health window above the limit (FR-ING-10).
UNKNOWN_SENDER_RULE = "UNKNOWN_SENDER"

#: Messages from an unmapped channel in the health window above the limit
#: (FR-ING-09).
UNMAPPED_RULE = "UNMAPPED"

#: A mapped group with no message inside the local event hours (wrong channel,
#: missing permission or a disabled intent).
SILENT_GROUP_RULE = "SILENT_GROUP"

#: Failed notification attempts in the health window above the limit.
DELIVERY_FAILURE_RULE = "DELIVERY_FAILURE"


@dataclass(frozen=True)
class Alert:
    """One alert occurrence; ``rule`` is free text drawn from the rule set."""

    rule: str
    severity: str
    observed: float | int
    threshold: float | int
    message: str
    at: str


class AlertSender(Protocol):
    """The only thing an alert producer needs from a delivery channel."""

    def send(self, alert: Alert) -> None: ...


class AlertMemo:
    """Per-process suppression of a repeated alert until its condition clears.

    The key is ``(rule, message)``. Rule messages are written to be stable for
    one condition (the observed value travels in ``observed``, not in the
    text), so a still-firing condition is sent once, and a condition that
    clears and later returns is sent again. No table and no migration.
    """

    def __init__(self) -> None:
        self._active: set[tuple[str, str]] = set()

    def filter_repeats(self, alerts: Sequence[Alert]) -> tuple[Alert, ...]:
        """Return only alerts not already active, then remember the new set."""
        keys = {(alert.rule, alert.message) for alert in alerts}
        fresh = tuple(
            alert
            for alert in alerts
            if (alert.rule, alert.message) not in self._active
        )
        self._active = keys
        return fresh


class LogAlertSender:
    """Phase 9's only sender: write the alert fields through the logger.

    The log call passes the fields as arguments, so nothing is rendered until
    the record is emitted and no untrusted content is interpolated into the
    message (plan §4.6.5, §4.9).
    """

    def __init__(self, target: logging.Logger | None = None) -> None:
        self._logger = logger if target is None else target

    def send(self, alert: Alert) -> None:
        self._logger.warning(
            "alert rule=%s severity=%s observed=%s threshold=%s at=%s message=%s",
            alert.rule,
            alert.severity,
            alert.observed,
            alert.threshold,
            alert.at,
            alert.message,
        )


def run_alert_pass(
    connection: sqlite3.Connection,
    settings: AlertSettings,
    *,
    now: str,
    sender: AlertSender,
    memo: AlertMemo | None = None,
    exclude_rules: frozenset[str] = frozenset(),
) -> tuple[Alert, ...]:
    """Read the health snapshot, evaluate the rules and send fresh alerts.

    Returns the alerts actually sent. With ``memo``, a condition already
    reported is suppressed until it clears; without one, every firing rule is
    sent (the per-call behaviour tests want). ``exclude_rules`` lets a caller
    omit rules owned by another process (for example ``DELIVERY_FAILURE`` in
    ``deliver``). The import is local because :mod:`backend.health` imports
    the alert types from this module.
    """
    from backend.health import evaluate_alerts, health_snapshot

    snapshot: HealthSnapshot = health_snapshot(connection, settings, now=now)
    alerts = evaluate_alerts(snapshot, settings)
    if exclude_rules:
        alerts = tuple(alert for alert in alerts if alert.rule not in exclude_rules)
    emitted = alerts if memo is None else memo.filter_repeats(alerts)
    for alert in emitted:
        sender.send(alert)
    return emitted


def run_delivery_failure_alert_pass(
    connection: sqlite3.Connection,
    settings: AlertSettings,
    *,
    now: str,
    sender: AlertSender,
    memo: AlertMemo | None = None,
) -> tuple[Alert, ...]:
    """Evaluate and send only ``DELIVERY_FAILURE`` from the ``deliver`` process.

    Keeps delivery-failure alerting independent of ``run-live`` and the AI
    pipeline while using ``AlertMemo`` to avoid repeating an already-active
    condition on every delivery tick.
    """
    from backend.health import failed_delivery_count_in_window

    observed = failed_delivery_count_in_window(connection, settings, now=now)
    alerts: tuple[Alert, ...] = ()
    if observed >= settings.delivery_failure_alert_count:
        alerts = (
            Alert(
                rule=DELIVERY_FAILURE_RULE,
                severity="WARNING",
                observed=observed,
                threshold=settings.delivery_failure_alert_count,
                message="failed delivery attempts in the health window",
                at=now,
            ),
        )
    emitted = alerts if memo is None else memo.filter_repeats(alerts)
    for alert in emitted:
        sender.send(alert)
    return emitted
