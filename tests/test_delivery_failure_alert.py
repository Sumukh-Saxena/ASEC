"""Tests for DELIVERY_FAILURE alerting in deliver without double-alerting."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

import pytest

from backend.__main__ import _run_deliver
from backend.alerts import (
    DELIVERY_FAILURE_RULE,
    Alert,
    AlertMemo,
    run_alert_pass,
    run_delivery_failure_alert_pass,
)
from backend.config import AlertSettings, Config
from backend.db.connection import connect
from backend.db.migrations import apply_migrations
from backend.worker import run_live_tick

NOW = "2026-12-24T10:00:00Z"


class _CapturingSender:
    def __init__(self) -> None:
        self.alerts: list[Alert] = []

    def send(self, alert: Alert) -> None:
        self.alerts.append(alert)


class _FakePushSender:
    def __init__(self, _config: Config) -> None:
        pass

    def preflight(self) -> None:
        pass

    def send(self, *_args: object, **_kwargs: object) -> object:
        raise AssertionError("no pending notifications expected")


class _EmptyDiscordSource:
    def fetch_messages(self, *, channel_id: str, after: str | None) -> list[object]:
        return []


def _settings(threshold: int = 2) -> AlertSettings:
    return AlertSettings(
        health_window_minutes=15,
        delivery_failure_alert_count=threshold,
        oldest_bucket_alert_seconds=900,
        unknown_sender_alert_count=10,
        unmapped_alert_count=10,
        silent_group_alert_minutes=30,
        event_hours_start_minutes=8 * 60,
        event_hours_end_minutes=23 * 60,
        event_time_zone="UTC",
    )


def _seed_failed_attempts(conn: sqlite3.Connection, count: int) -> None:
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        for i in range(1, count + 1):
            conn.execute(
                "INSERT INTO notification_attempt"
                " (notification_id, attempt_number, outcome, recorded_at)"
                " VALUES (?, 1, 'FAILED', ?)",
                (i, NOW),
            )
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    conn.commit()


def _make_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "deliver_alert.db"
    conn = connect(db_path)
    try:
        apply_migrations(conn)
    finally:
        conn.close()
    return db_path


def test_delivery_failure_alert_pass_suppresses_repeats(tmp_path: Path) -> None:
    db_path = _make_db(tmp_path)
    conn = connect(db_path)
    try:
        _seed_failed_attempts(conn, 2)
        sender = _CapturingSender()
        memo = AlertMemo()
        settings = _settings(threshold=2)

        first = run_delivery_failure_alert_pass(
            conn, settings, now=NOW, sender=sender, memo=memo
        )
        second = run_delivery_failure_alert_pass(
            conn, settings, now=NOW, sender=sender, memo=memo
        )
        assert [a.rule for a in first] == [DELIVERY_FAILURE_RULE]
        assert second == ()
        assert len(sender.alerts) == 1
    finally:
        conn.close()


def test_run_alert_pass_can_exclude_delivery_failure(tmp_path: Path) -> None:
    db_path = _make_db(tmp_path)
    conn = connect(db_path)
    try:
        _seed_failed_attempts(conn, 2)
        sender = _CapturingSender()
        emitted = run_alert_pass(
            conn,
            _settings(threshold=2),
            now=NOW,
            sender=sender,
            exclude_rules=frozenset({DELIVERY_FAILURE_RULE}),
        )
        assert DELIVERY_FAILURE_RULE not in {a.rule for a in emitted}
    finally:
        conn.close()


def test_run_live_tick_does_not_alert_delivery_failure(tmp_path: Path) -> None:
    db_path = _make_db(tmp_path)
    conn = connect(db_path)
    try:
        _seed_failed_attempts(conn, 2)
        sender = _CapturingSender()
        run_live_tick(
            conn,
            source=_EmptyDiscordSource(),  # type: ignore[arg-type]
            now=lambda: NOW,
            alert_sender=sender,
            alert_settings=_settings(threshold=2),
            alert_memo=AlertMemo(),
        )
        assert DELIVERY_FAILURE_RULE not in {a.rule for a in sender.alerts}
    finally:
        conn.close()


def test_deliver_emits_delivery_failure_alert_once_without_run_live(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    db_path = _make_db(tmp_path)
    conn = connect(db_path)
    try:
        _seed_failed_attempts(conn, 2)
    finally:
        conn.close()

    config = Config(
        {
            "FCM_SERVICE_ACCOUNT_JSON": "synthetic-placeholder",
            "ALERT_DELIVERY_FAILURE_COUNT": "2",
            "ALERT_HEALTH_WINDOW_MINUTES": "15",
            "ALERT_TIME_ZONE": "UTC",
        }
    )

    caplog.set_level(logging.WARNING, logger="asec.alerts")
    code = _run_deliver(
        ["--db", str(db_path), "--once"],
        config=config,
        sleep=lambda _s: None,
        now=lambda: NOW,
        push_sender_factory=_FakePushSender,
    )
    assert code == 0
    assert any(
        f"rule={DELIVERY_FAILURE_RULE}" in record.getMessage()
        for record in caplog.records
    )
