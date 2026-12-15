"""D5: health snapshot, alert rules, suppression and the live-tick wiring.

The snapshot is read-only and carries counts and instants only. The rules are
pure, so every threshold boundary can be pinned here without a worker, a clock
or a network. Alert text never carries message content or a Discord id.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from backend.alerts import (
    DELIVERY_FAILURE_RULE,
    OLDEST_BUCKET_RULE,
    POLL_FAILURE_RULE,
    SILENT_GROUP_RULE,
    UNKNOWN_SENDER_RULE,
    UNMAPPED_RULE,
    Alert,
    AlertMemo,
    run_alert_pass,
)
from backend.config import (
    ALERT_EVENT_HOURS_END_KEY,
    ALERT_EVENT_HOURS_START_KEY,
    ALERT_HEALTH_WINDOW_KEY,
    ALERT_TIME_ZONE_KEY,
    AlertSettings,
    Config,
    ConfigError,
    load_alert_settings,
)
from backend.db.connection import connect
from backend.db.migrations import apply_migrations
from backend.health import evaluate_alerts, health_snapshot, inside_event_hours
from backend.worker import run_live_tick

BASE = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)


def iso(seconds: int) -> str:
    return (BASE + timedelta(seconds=seconds)).isoformat()


NOW = iso(0)
#: 10:00 in Asia/Kolkata is 04:30 UTC; BASE is 09:00 UTC = 14:30 local.
INSIDE_EVENT_HOURS = NOW
OUTSIDE_EVENT_HOURS = "2026-12-15T20:00:00+00:00"  # 01:30 local next day


@pytest.fixture()
def conn() -> sqlite3.Connection:
    connection = connect(":memory:")
    apply_migrations(connection)
    connection.execute(
        "INSERT INTO source_group (id, discord_channel_id) VALUES (1, 'chan-1')"
    )
    connection.commit()
    yield connection
    connection.close()


def _message(
    conn: sqlite3.Connection,
    message_id: int,
    *,
    received_at: str,
    group_id: int = 1,
    unknown: bool = False,
    unmapped: bool = False,
) -> None:
    conn.execute(
        "INSERT INTO source_message (id, source, source_message_id, group_id,"
        " event_timestamp, received_at, content, flag_unknown_sender,"
        " flag_unmapped) VALUES (?, 'discord', ?, ?, ?, ?, 'synthetic', ?, ?)",
        (
            message_id,
            f"m-{message_id}",
            group_id,
            received_at,
            received_at,
            1 if unknown else 0,
            1 if unmapped else 0,
        ),
    )


def _bucket(
    conn: sqlite3.Connection, bucket_id: int, message_id: int, state: str = "CLOSED"
) -> None:
    conn.execute(
        "INSERT INTO bucket (id, group_id, start_event_timestamp,"
        " end_event_timestamp, processing_state)"
        " VALUES (?, 1, ?, ?, ?)",
        (bucket_id, NOW, NOW, state),
    )
    conn.execute(
        "INSERT INTO bucket_message (bucket_id, message_id, group_id)"
        " VALUES (?, ?, 1)",
        (bucket_id, message_id),
    )


def _failed_attempt(conn: sqlite3.Connection, recorded_at: str) -> None:
    """One failed delivery attempt; FK enforcement is off for a synthetic row."""
    row = conn.execute(
        "SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM notification_attempt"
    ).fetchone()
    next_id = 1 if row is None else int(row["next_id"])
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute(
            "INSERT INTO notification_attempt (notification_id, attempt_number,"
            " outcome, recorded_at) VALUES (?, 1, 'FAILED', ?)",
            (next_id, recorded_at),
        )
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _settings(**overrides: object) -> AlertSettings:
    return AlertSettings(**overrides)  # type: ignore[arg-type]


def test_alert_settings_defaults_and_overrides() -> None:
    defaults = load_alert_settings(Config({}))

    assert defaults.health_window_minutes == 15
    assert defaults.event_hours_start_minutes == 8 * 60
    assert defaults.event_hours_end_minutes == 23 * 60
    assert defaults.event_time_zone == "Asia/Kolkata"

    configured = load_alert_settings(
        Config(
            {
                ALERT_HEALTH_WINDOW_KEY: "30",
                ALERT_EVENT_HOURS_START_KEY: "09:15",
                ALERT_EVENT_HOURS_END_KEY: "17:45",
                ALERT_TIME_ZONE_KEY: "UTC",
            }
        )
    )
    assert configured.health_window_minutes == 30
    assert configured.event_hours_start_minutes == 9 * 60 + 15
    assert configured.event_hours_end_minutes == 17 * 60 + 45
    assert configured.event_time_zone == "UTC"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        (ALERT_HEALTH_WINDOW_KEY, "0"),
        (ALERT_HEALTH_WINDOW_KEY, "soon"),
        (ALERT_EVENT_HOURS_START_KEY, "8am"),
        (ALERT_EVENT_HOURS_END_KEY, "24:00"),
        (ALERT_EVENT_HOURS_END_KEY, "12:60"),
        (ALERT_TIME_ZONE_KEY, "Mars/Olympus"),
    ],
)
def test_invalid_alert_settings_are_refused(key: str, value: str) -> None:
    with pytest.raises(ConfigError):
        load_alert_settings(Config({key: value}))


def test_a_snapshot_counts_only_what_the_window_covers(
    conn: sqlite3.Connection,
) -> None:
    _message(conn, 1, received_at=iso(-60), unknown=True)
    _message(conn, 2, received_at=iso(-120), unmapped=True)
    _message(conn, 3, received_at=iso(-3600), unknown=True)
    _failed_attempt(conn, iso(-60))
    _failed_attempt(conn, iso(-3600))
    _message(conn, 4, received_at=iso(-30))
    _bucket(conn, 1, 4, state="CLOSED")
    conn.commit()

    snapshot = health_snapshot(conn, _settings(), now=NOW)

    assert snapshot.at == NOW
    assert snapshot.migrations_current is True
    assert snapshot.unknown_sender_count == 1
    assert snapshot.unmapped_count == 1
    assert snapshot.failed_delivery_count == 1
    assert snapshot.oldest_unprocessed_bucket_id == 1
    assert snapshot.oldest_unprocessed_age_seconds == 30
    assert snapshot.last_message_at_by_group == ((1, iso(-30)),)


def test_the_oldest_bucket_age_uses_receipt_time_for_wall_clock_stalling(
    conn: sqlite3.Connection,
) -> None:
    _message(conn, 10, received_at=iso(-600))
    _bucket(conn, 5, 10, state="CLOSED")
    _message(conn, 11, received_at=iso(-60))
    _bucket(conn, 6, 11, state="AWAITING_RECOVERY")
    conn.commit()

    snapshot = health_snapshot(conn, _settings(), now=NOW)

    assert snapshot.oldest_unprocessed_bucket_id == 5
    assert snapshot.oldest_unprocessed_age_seconds == 600


def test_a_processed_bucket_is_not_stalled(conn: sqlite3.Connection) -> None:
    _message(conn, 20, received_at=iso(-600))
    _bucket(conn, 7, 20, state="PROCESSED")
    conn.commit()

    snapshot = health_snapshot(conn, _settings(), now=NOW)

    assert snapshot.oldest_unprocessed_bucket_id is None
    assert snapshot.oldest_unprocessed_age_seconds is None
    assert evaluate_alerts(snapshot, _settings()) == ()


def test_event_hours_use_the_configured_local_zone() -> None:
    settings = _settings()

    assert inside_event_hours(datetime.fromisoformat(INSIDE_EVENT_HOURS), settings)
    assert not inside_event_hours(
        datetime.fromisoformat(OUTSIDE_EVENT_HOURS), settings
    )
    midnight_span = _settings(
        event_hours_start_minutes=20 * 60, event_hours_end_minutes=2 * 60
    )
    # 01:30 local is inside a 20:00-02:00 window that spans midnight.
    assert inside_event_hours(datetime.fromisoformat(OUTSIDE_EVENT_HOURS), midnight_span)


def test_a_rule_fires_at_the_threshold_not_below_it() -> None:
    settings = _settings(oldest_bucket_alert_seconds=600)

    below = health_snapshot(
        _snapshot_connection(oldest_age=599), settings, now=NOW
    )
    at = health_snapshot(_snapshot_connection(oldest_age=600), settings, now=NOW)

    assert evaluate_alerts(below, settings) == ()
    alerts = evaluate_alerts(at, settings)
    assert [alert.rule for alert in alerts] == [OLDEST_BUCKET_RULE]
    assert alerts[0].severity == "CRITICAL"
    assert alerts[0].observed == 600
    assert alerts[0].threshold == 600


def _snapshot_connection(*, oldest_age: int) -> sqlite3.Connection:
    connection = connect(":memory:")
    apply_migrations(connection)
    connection.execute(
        "INSERT INTO source_group (id, discord_channel_id) VALUES (1, 'chan-1')"
    )
    _message(connection, 1, received_at=iso(-oldest_age))
    _bucket(connection, 1, 1, state="CLOSED")
    connection.commit()
    return connection


def test_count_rules_fire_with_their_own_vocabulary(
    conn: sqlite3.Connection,
) -> None:
    for index in range(3):
        _message(conn, 100 + index, received_at=iso(-10), unknown=True)
    for index in range(2):
        _message(conn, 200 + index, received_at=iso(-10), unmapped=True)
    _failed_attempt(conn, iso(-10))
    _failed_attempt(conn, iso(-11))
    conn.commit()
    settings = _settings(
        unknown_sender_alert_count=3,
        unmapped_alert_count=3,
        delivery_failure_alert_count=2,
    )

    alerts = evaluate_alerts(health_snapshot(conn, settings, now=NOW), settings)

    rules = [alert.rule for alert in alerts]
    assert rules == [UNKNOWN_SENDER_RULE, DELIVERY_FAILURE_RULE]
    assert UNMAPPED_RULE not in rules


def test_a_silent_mapped_group_alerts_only_during_event_hours(
    conn: sqlite3.Connection,
) -> None:
    _message(conn, 1, received_at=iso(-7200))
    conn.commit()
    settings = _settings(silent_group_alert_minutes=30)

    outside = health_snapshot(conn, settings, now=OUTSIDE_EVENT_HOURS)
    assert evaluate_alerts(outside, settings) == ()

    inside = health_snapshot(conn, settings, now=INSIDE_EVENT_HOURS)
    alerts = evaluate_alerts(inside, settings)

    assert [alert.rule for alert in alerts] == [SILENT_GROUP_RULE]
    assert alerts[0].observed == 7200
    assert alerts[0].threshold == 1800
    assert "group 1" in alerts[0].message


def test_a_mapped_group_with_no_message_ever_alerts_during_event_hours(
    conn: sqlite3.Connection,
) -> None:
    settings = _settings(silent_group_alert_minutes=30)

    alerts = evaluate_alerts(
        health_snapshot(conn, settings, now=INSIDE_EVENT_HOURS), settings
    )

    assert [alert.rule for alert in alerts] == [SILENT_GROUP_RULE]
    assert alerts[0].observed == alerts[0].threshold
    assert "no stored message" in alerts[0].message


def test_a_fresh_message_does_not_trip_the_silent_group_rule(
    conn: sqlite3.Connection,
) -> None:
    _message(conn, 1, received_at=iso(-60))
    conn.commit()
    settings = _settings(silent_group_alert_minutes=30)

    assert evaluate_alerts(
        health_snapshot(conn, settings, now=INSIDE_EVENT_HOURS), settings
    ) == ()


class RecordingSender:
    def __init__(self) -> None:
        self.alerts: list[Alert] = []

    def send(self, alert: Alert) -> None:
        self.alerts.append(alert)


def test_the_memo_suppresses_a_repeat_until_the_condition_clears() -> None:
    memo = AlertMemo()
    alert = Alert(
        rule=OLDEST_BUCKET_RULE,
        severity="CRITICAL",
        observed=600,
        threshold=600,
        message="oldest bucket is stale",
        at=NOW,
    )

    assert memo.filter_repeats([alert]) == (alert,)
    assert memo.filter_repeats([alert]) == ()
    assert memo.filter_repeats([]) == ()
    assert memo.filter_repeats([alert]) == (alert,)


def test_run_alert_pass_sends_and_suppresses(conn: sqlite3.Connection) -> None:
    _message(conn, 1, received_at=iso(-7200))
    conn.commit()
    settings = _settings(silent_group_alert_minutes=30)
    sender = RecordingSender()
    memo = AlertMemo()

    first = run_alert_pass(
        conn, settings, now=INSIDE_EVENT_HOURS, sender=sender, memo=memo
    )
    second = run_alert_pass(
        conn, settings, now=INSIDE_EVENT_HOURS, sender=sender, memo=memo
    )

    assert [alert.rule for alert in first] == [SILENT_GROUP_RULE]
    assert second == ()
    assert len(sender.alerts) == 1


class NoMessageSource:
    """A live source with nothing new; the tick still runs the pipeline."""

    def fetch_messages(
        self, *, channel_id: str, after: str | None
    ) -> tuple[object, ...]:
        return ()

    def fetch_latest_page(self, *, channel_id: str) -> tuple[object, ...]:
        return ()

    def fetch_reactions(self, *, channel_id: str, message_id: str) -> tuple[object, ...]:
        raise NotImplementedError


def test_run_live_tick_runs_the_health_pass_through_the_alert_sender(
    tmp_path: Path,
) -> None:
    database = tmp_path / "live.db"
    connection = connect(database)
    try:
        apply_migrations(connection)
        connection.execute(
            "INSERT INTO source_group (id, discord_channel_id) VALUES (1, 'chan-1')"
        )
        _message(connection, 1, received_at=iso(-7200))
        _bucket(connection, 1, 1, state="CLOSED")
        connection.commit()
        sender = RecordingSender()

        run_live_tick(
            connection,
            source=NoMessageSource(),  # type: ignore[arg-type]
            now=lambda: INSIDE_EVENT_HOURS,
            alert_sender=sender,
            alert_settings=_settings(silent_group_alert_minutes=30),
            alert_memo=AlertMemo(),
        )
    finally:
        connection.close()

    rules = [alert.rule for alert in sender.alerts]
    assert SILENT_GROUP_RULE in rules
    assert POLL_FAILURE_RULE not in rules
