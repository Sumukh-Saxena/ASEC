"""Read-only health snapshot and alert rules (plan §4.6.4/§4.6.5).

The snapshot answers "is the live path keeping up?" with counts and timestamps
only: no message content, sender label, phone or Discord id ever leaves this
module (NFR-SEC-01). Every statement is read-only, so the health pass cannot
change domain state.

Rules are pure: :func:`evaluate_alerts` turns one snapshot into zero or more
:class:`backend.alerts.Alert` values, and :func:`backend.alerts.run_alert_pass`
is the only place that sends them. Thresholds come from
:class:`backend.config.AlertSettings`; none is a hard-coded SRS value.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from backend.alerts import (
    DELIVERY_FAILURE_RULE,
    OLDEST_BUCKET_RULE,
    SILENT_GROUP_RULE,
    UNKNOWN_SENDER_RULE,
    UNMAPPED_RULE,
    Alert,
)
from backend.bucketing import parse_event_time
from backend.config import AlertSettings
from backend.db.migrations import pending_migrations
from backend.timezones import resolve_time_zone


@dataclass(frozen=True)
class HealthSnapshot:
    """One read-only health reading; counts and instants only."""

    at: str
    migrations_current: bool
    oldest_unprocessed_bucket_id: int | None
    oldest_unprocessed_age_seconds: int | None
    unknown_sender_count: int
    unmapped_count: int
    last_message_at_by_group: tuple[tuple[int, str | None], ...]
    failed_delivery_count: int


def _count(connection: sqlite3.Connection, sql: str, parameters: tuple[object, ...]) -> int:
    row = connection.execute(sql, parameters).fetchone()
    return 0 if row is None else int(row[0])


def _window_clause(column: str) -> str:
    """``julianday`` window predicate; an unparsable instant is never recent."""
    return f"julianday({column}) >= julianday(?) - (? / 1440.0)"


def _seconds_between(now: str, earlier: str) -> int | None:
    """Whole seconds from ``earlier`` to ``now``, or ``None`` when unparsable."""
    try:
        return int((parse_event_time(now) - parse_event_time(earlier)).total_seconds())
    except ValueError:
        return None


def _oldest_unprocessed_bucket(
    connection: sqlite3.Connection, *, now: str
) -> tuple[int | None, int | None]:
    """The stalled bucket furthest behind, judged on wall-clock receipt time.

    Uses the newest member's ``received_at`` so a worker that is behind is
    visible even when event time runs ahead of progress. A bucket with no
    datable member contributes nothing; an age is never guessed.
    """
    row = connection.execute(
        "SELECT b.id AS bucket_id, MAX(sm.received_at) AS newest"
        "  FROM bucket AS b"
        "  JOIN bucket_message AS bm ON bm.bucket_id = b.id"
        "  JOIN source_message AS sm ON sm.id = bm.message_id"
        " WHERE b.processing_state != 'PROCESSED'"
        "   AND julianday(sm.received_at) IS NOT NULL"
        " GROUP BY b.id"
        " ORDER BY julianday(MAX(sm.received_at)) ASC, b.id ASC"
        " LIMIT 1"
    ).fetchone()
    if row is None:
        return None, None
    bucket_id = int(row["bucket_id"])
    newest = None if row["newest"] is None else str(row["newest"])
    age = None if newest is None else _seconds_between(now, newest)
    return bucket_id, None if age is None else max(age, 0)


def failed_delivery_count_in_window(
    connection: sqlite3.Connection, settings: AlertSettings, *, now: str
) -> int:
    """Read-only count of failed notification attempts in the health window."""
    return _count(
        connection,
        "SELECT COUNT(*) FROM notification_attempt"
        " WHERE outcome = 'FAILED'"
        f" AND {_window_clause('recorded_at')}",
        (now, settings.health_window_minutes),
    )


def health_snapshot(
    connection: sqlite3.Connection, settings: AlertSettings, *, now: str
) -> HealthSnapshot:
    """Read-only health reading for one instant (plan §4.6.4)."""
    window = settings.health_window_minutes
    oldest_id, oldest_age = _oldest_unprocessed_bucket(connection, now=now)
    unknown_sender_count = _count(
        connection,
        "SELECT COUNT(*) FROM source_message"
        f" WHERE flag_unknown_sender = 1 AND {_window_clause('received_at')}",
        (now, window),
    )
    unmapped_count = _count(
        connection,
        "SELECT COUNT(*) FROM source_message"
        f" WHERE flag_unmapped = 1 AND {_window_clause('received_at')}",
        (now, window),
    )
    failed_delivery_count = failed_delivery_count_in_window(
        connection, settings, now=now
    )
    last_message_at_by_group = tuple(
        (int(row["group_id"]), None if row["last_at"] is None else str(row["last_at"]))
        for row in connection.execute(
            "SELECT g.id AS group_id, MAX(sm.received_at) AS last_at"
            "  FROM source_group AS g"
            "  LEFT JOIN source_message AS sm ON sm.group_id = g.id"
            " GROUP BY g.id"
            " ORDER BY g.id"
        ).fetchall()
    )
    return HealthSnapshot(
        at=now,
        migrations_current=not pending_migrations(connection),
        oldest_unprocessed_bucket_id=oldest_id,
        oldest_unprocessed_age_seconds=oldest_age,
        unknown_sender_count=unknown_sender_count,
        unmapped_count=unmapped_count,
        last_message_at_by_group=last_message_at_by_group,
        failed_delivery_count=failed_delivery_count,
    )


def inside_event_hours(instant: datetime, settings: AlertSettings) -> bool:
    """True when ``instant`` falls in the configured local event window.

    A window whose start is after its end spans midnight; a zero-length window
    is never inside. An unknown zone is never treated as UTC: it returns
    ``False`` and the caller does not guess.
    """
    zone = resolve_time_zone(settings.event_time_zone)
    if zone is None:
        return False
    local = instant.astimezone(zone)
    minutes = local.hour * 60 + local.minute
    start = settings.event_hours_start_minutes
    end = settings.event_hours_end_minutes
    if start == end:
        return False
    if start < end:
        return start <= minutes < end
    return minutes >= start or minutes < end


def _silent_group_alerts(
    snapshot: HealthSnapshot, settings: AlertSettings
) -> list[Alert]:
    try:
        instant = parse_event_time(snapshot.at)
    except ValueError:
        return []
    if not inside_event_hours(instant, settings):
        return []
    threshold = settings.silent_group_alert_minutes * 60
    alerts: list[Alert] = []
    for group_id, last_at in snapshot.last_message_at_by_group:
        if last_at is None:
            observed = threshold
            message = (
                f"group {group_id} has no stored message during event hours"
            )
        else:
            age = _seconds_between(snapshot.at, last_at)
            if age is None or age < threshold:
                continue
            observed = age
            message = (
                f"group {group_id} has no new message within the silent limit"
                " during event hours"
            )
        alerts.append(
            Alert(
                rule=SILENT_GROUP_RULE,
                severity="WARNING",
                observed=observed,
                threshold=threshold,
                message=message,
                at=snapshot.at,
            )
        )
    return alerts


def evaluate_alerts(
    snapshot: HealthSnapshot, settings: AlertSettings
) -> tuple[Alert, ...]:
    """One snapshot to zero or more alerts; pure and deterministic."""
    alerts: list[Alert] = []
    age = snapshot.oldest_unprocessed_age_seconds
    if (
        age is not None
        and snapshot.oldest_unprocessed_bucket_id is not None
        and age >= settings.oldest_bucket_alert_seconds
    ):
        alerts.append(
            Alert(
                rule=OLDEST_BUCKET_RULE,
                severity="CRITICAL",
                observed=age,
                threshold=settings.oldest_bucket_alert_seconds,
                message=(
                    f"oldest unprocessed bucket"
                    f" {snapshot.oldest_unprocessed_bucket_id} is older than the"
                    " configured limit"
                ),
                at=snapshot.at,
            )
        )
    if snapshot.unknown_sender_count >= settings.unknown_sender_alert_count:
        alerts.append(
            Alert(
                rule=UNKNOWN_SENDER_RULE,
                severity="WARNING",
                observed=snapshot.unknown_sender_count,
                threshold=settings.unknown_sender_alert_count,
                message="unknown senders in the health window",
                at=snapshot.at,
            )
        )
    if snapshot.unmapped_count >= settings.unmapped_alert_count:
        alerts.append(
            Alert(
                rule=UNMAPPED_RULE,
                severity="WARNING",
                observed=snapshot.unmapped_count,
                threshold=settings.unmapped_alert_count,
                message="unmapped messages in the health window",
                at=snapshot.at,
            )
        )
    if snapshot.failed_delivery_count >= settings.delivery_failure_alert_count:
        alerts.append(
            Alert(
                rule=DELIVERY_FAILURE_RULE,
                severity="WARNING",
                observed=snapshot.failed_delivery_count,
                threshold=settings.delivery_failure_alert_count,
                message="failed delivery attempts in the health window",
                at=snapshot.at,
            )
        )
    alerts.extend(_silent_group_alerts(snapshot, settings))
    return tuple(alerts)
