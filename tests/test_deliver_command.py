"""``python -m backend deliver`` (FR-NOT-04/05/07, EIR-04, NFR-SEC-01).

The command is the process that actually sends pending notifications. These
tests pin the startup refusals, the preflight, the tick counts, the retry and
exhaust rules, the one-process lock and the no-secret output rule. All senders,
transports and token providers here are fakes; no test contacts Firebase.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from backend.__main__ import main
from backend.config import Config
from backend.db.connection import connect
from backend.db.migrations import apply_migrations
from backend.delivery_lock import delivery_lock
from backend.fcm_sender import (
    FCM_SERVICE_ACCOUNT_JSON_KEY,
    FcmPushSender,
    FcmResponse,
    PushProviderNotConfigured,
)
from backend.heartbeat import read_heartbeat
from backend.notification_delivery import PushDeliveryError, register_endpoint
from backend.system_control import DELIVERY, pause
from tests.notification_fixtures import (
    add_notification,
    add_proposal,
    add_task,
    seed_message_chain,
    seed_roster,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
TOKEN = "fake-delivery-token-not-real"
BEARER = "fake-bearer-token-not-real"
BODY_MARKER = "clip the wires"
T0 = "2026-11-01T10:00:00+00:00"
SERVICE_ACCOUNT = json.dumps({"project_id": "fake-project"})


class FakeDeliverySender:
    def __init__(
        self,
        *,
        outcomes: list[Any] | None = None,
        preflight_error: BaseException | None = None,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self.preflights = 0
        self._outcomes = list(outcomes or [])
        self._preflight_error = preflight_error

    def preflight(self) -> None:
        self.preflights += 1
        if self._preflight_error is not None:
            raise self._preflight_error

    def send(
        self,
        *,
        token: str,
        title: str,
        body: str,
        deep_link: str | None,
        collapse_key: str,
    ) -> str | None:
        self.calls.append(
            {
                "token": token,
                "title": title,
                "body": body,
                "deep_link": deep_link,
                "collapse_key": collapse_key,
            }
        )
        if self._outcomes:
            outcome = self._outcomes.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome
        return "fake-provider-message"


class FakeTransport:
    def __init__(self, responses: list[FcmResponse]) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    def request(
        self,
        *,
        url: str,
        headers: dict[str, str],
        body: bytes,
        timeout: float,
    ) -> FcmResponse:
        self.requests.append(
            {"url": url, "headers": dict(headers), "body": body, "timeout": timeout}
        )
        return self.responses.pop(0)


class FakeTokenProvider:
    def __init__(self, token: str = BEARER) -> None:
        self._token = token
        self.calls = 0

    def token(self, *, service_account_json: str) -> str:
        self.calls += 1
        return self._token


def _config(**values: str) -> Config:
    return Config({FCM_SERVICE_ACCOUNT_JSON_KEY: SERVICE_ACCOUNT, **values})


def _database(tmp_path: Path) -> Path:
    database = tmp_path / "deliver.db"
    connection = connect(database)
    try:
        apply_migrations(connection)
        seed_roster(connection)
        seed_message_chain(connection)
        add_proposal(connection, 1, description=BODY_MARKER)
        add_task(connection, 1, proposal_id=1, description=BODY_MARKER)
    finally:
        connection.close()
    return database


def _notification(
    database: Path, *, recipient: int = 3, suffix: str = "one"
) -> int:
    connection = connect(database)
    try:
        return add_notification(
            connection,
            event_type="TASK_ASSIGNED",
            recipient_person_id=recipient,
            dedupe_key=f"TASK_ASSIGNED:1:{recipient}:{suffix}",
            created_at=T0,
            task_id=1,
        )
    finally:
        connection.close()


def _register(database: Path, *, person_id: int = 3) -> int:
    connection = connect(database)
    try:
        return register_endpoint(
            connection, person_id=person_id, token=TOKEN, now=T0
        )
    finally:
        connection.close()


def _state(database: Path, notification_id: int) -> str:
    connection = connect(database)
    try:
        row = connection.execute(
            "SELECT delivery_state FROM notification WHERE id = ?",
            (notification_id,),
        ).fetchone()
        assert row is not None
        return str(row["delivery_state"])
    finally:
        connection.close()


def _states(database: Path) -> list[str]:
    connection = connect(database)
    try:
        rows = connection.execute(
            "SELECT delivery_state FROM notification ORDER BY id"
        ).fetchall()
        return [str(row["delivery_state"]) for row in rows]
    finally:
        connection.close()


def _attempts(database: Path) -> list[tuple[int, str, str | None]]:
    connection = connect(database)
    try:
        rows = connection.execute(
            "SELECT attempt_number, outcome, error FROM notification_attempt"
            " ORDER BY attempt_number"
        ).fetchall()
        return [
            (int(row["attempt_number"]), str(row["outcome"]), row["error"])
            for row in rows
        ]
    finally:
        connection.close()


def _deliver(
    database: Path,
    *,
    config: Config | None = None,
    args: list[str] | None = None,
    sleep: Callable[[float], None] | None = None,
    factory: Callable[[Config], object] | None = None,
    now: Callable[[], str] | None = None,
) -> int:
    command = ["deliver", "--db", str(database)]
    command.extend(["--once"] if args is None else args)
    return main(
        command,
        config=_config() if config is None else config,
        sleep=(lambda _seconds: None) if sleep is None else sleep,
        now=(lambda: T0) if now is None else now,
        push_sender_factory=factory,
    )


def test_deliver_without_service_account_exits_2_and_names_only_the_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    sender = FakeDeliverySender()

    code = _deliver(
        database, config=Config({}), factory=lambda _config: sender
    )

    captured = capsys.readouterr()
    assert code == 2
    assert FCM_SERVICE_ACCOUNT_JSON_KEY in captured.err
    assert SERVICE_ACCOUNT not in captured.err
    assert sender.preflights == 0
    assert _state(database, notification_id) == "PENDING"
    assert _attempts(database) == []


def test_deliver_with_invalid_service_account_json_exits_2_without_sending(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)

    code = _deliver(database, config=Config({FCM_SERVICE_ACCOUNT_JSON_KEY: "not-json"}))

    captured = capsys.readouterr()
    assert code == 2
    assert "PUSH_PROVIDER_NOT_CONFIGURED" in captured.err
    assert _state(database, notification_id) == "PENDING"
    assert _attempts(database) == []


def test_deliver_preflight_failure_leaves_rows_pending_and_writes_no_attempts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    _register(database)
    sender = FakeDeliverySender(
        preflight_error=PushProviderNotConfigured("FCM signing failed")
    )

    code = _deliver(database, factory=lambda _config: sender)

    captured = capsys.readouterr()
    assert code == 2
    assert "PUSH_PROVIDER_NOT_CONFIGURED" in captured.err
    assert sender.preflights == 1
    assert sender.calls == []
    assert _state(database, notification_id) == "PENDING"
    assert _attempts(database) == []


def test_deliver_once_marks_a_pending_notification_sent(tmp_path: Path) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    _register(database)
    sender = FakeDeliverySender()

    code = _deliver(database, factory=lambda _config: sender)

    assert code == 0
    assert sender.preflights == 1
    assert len(sender.calls) == 1
    assert sender.calls[0]["token"] == TOKEN
    assert sender.calls[0]["body"] == f"Task assigned to you, awaiting your response: {BODY_MARKER}"
    assert _state(database, notification_id) == "SENT"
    assert _attempts(database) == [(1, "SENT", None)]
    heartbeat = read_heartbeat(database, process="deliver")
    assert heartbeat.timestamp == T0
    assert heartbeat.interval_seconds == 2


def test_deliver_once_records_interval_override_in_heartbeat(tmp_path: Path) -> None:
    database = _database(tmp_path)
    code = _deliver(
        database,
        args=["--db", str(database), "--interval-seconds", "9", "--once"],
        factory=lambda _config: FakeDeliverySender(),
        now=lambda: T0,
    )
    assert code == 0
    assert read_heartbeat(database, process="deliver").interval_seconds == 9


def test_continuous_deliver_writes_after_successful_tick(tmp_path: Path) -> None:
    database = _database(tmp_path)

    def stop(_seconds: float) -> None:
        raise KeyboardInterrupt

    code = _deliver(
        database,
        args=["--db", str(database), "--interval-seconds", "8"],
        sleep=stop,
        factory=lambda _config: FakeDeliverySender(),
        now=lambda: T0,
    )
    assert code == 0
    assert read_heartbeat(database, process="deliver").interval_seconds == 8


def test_failed_continuous_deliver_tick_does_not_write_heartbeat(
    tmp_path: Path,
) -> None:
    database = _database(tmp_path)
    connection = connect(database)
    try:
        connection.execute("DROP TABLE announcement")
    finally:
        connection.close()

    def stop(_seconds: float) -> None:
        raise KeyboardInterrupt

    code = _deliver(
        database,
        args=["--db", str(database), "--interval-seconds", "8"],
        sleep=stop,
        factory=lambda _config: FakeDeliverySender(),
        now=lambda: T0,
    )
    assert code == 0
    assert not Path(f"{database}.deliver.heartbeat").exists()


def test_deliver_once_marks_a_recipient_without_an_endpoint_exhausted(
    tmp_path: Path,
) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    sender = FakeDeliverySender()

    code = _deliver(database, factory=lambda _config: sender)

    assert code == 0
    assert sender.calls == []
    assert _state(database, notification_id) == "EXHAUSTED"
    assert _attempts(database) == [(1, "NO_ENDPOINT", "NO_ACTIVE_ENDPOINT")]


def test_deliver_treats_a_5xx_as_retryable(tmp_path: Path) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    _register(database)
    sender = FakeDeliverySender(
        outcomes=[
            PushDeliveryError(
                permanent=False, status_code=503, provider_code="UNAVAILABLE"
            )
        ]
    )

    code = _deliver(database, factory=lambda _config: sender)

    assert code == 0
    assert _state(database, notification_id) == "FAILED"
    assert _attempts(database) == [(1, "FAILED", "HTTP 503 UNAVAILABLE")]


def test_deliver_treats_a_4xx_as_permanent(tmp_path: Path) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    _register(database)
    sender = FakeDeliverySender(
        outcomes=[
            PushDeliveryError(
                permanent=True, status_code=400, provider_code="INVALID_ARGUMENT"
            )
        ]
    )

    code = _deliver(database, factory=lambda _config: sender)

    assert code == 0
    assert _state(database, notification_id) == "EXHAUSTED"
    assert _attempts(database) == [(1, "FAILED", "HTTP 400 INVALID_ARGUMENT")]


def test_deliver_prints_counts_only_and_never_the_token_title_or_body(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    _notification(database)
    _register(database)
    sender = FakeDeliverySender()

    code = _deliver(database, factory=lambda _config: sender)

    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert code == 0
    assert "attempted=1 sent=1 retrying=0 exhausted=0" in output
    assert TOKEN not in output
    assert "Task assigned" not in output
    assert BODY_MARKER not in output


def test_deliver_uses_notification_settings_for_the_batch_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    _notification(database, suffix="one")
    _notification(database, suffix="two")
    _register(database)
    sender = FakeDeliverySender()

    code = _deliver(
        database,
        config=_config(NOTIFICATION_BATCH_LIMIT="1"),
        factory=lambda _config: sender,
    )

    captured = capsys.readouterr()
    assert code == 0
    assert "attempted=1 sent=1 retrying=0 exhausted=0" in captured.out
    assert sorted(_states(database)) == ["PENDING", "SENT"]


def test_deliver_once_through_the_real_fcm_sender_with_fakes(
    tmp_path: Path,
) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    _register(database)
    transport = FakeTransport(
        [
            FcmResponse(
                status=200,
                headers={},
                body=b'{"name": "projects/fake-project/messages/1"}',
            )
        ]
    )
    provider = FakeTokenProvider()

    def factory(config: Config) -> FcmPushSender:
        return FcmPushSender(
            config=config, transport=transport, token_provider=provider
        )

    code = _deliver(database, factory=factory)

    assert code == 0
    assert provider.calls == 2
    assert len(transport.requests) == 1
    assert (
        transport.requests[0]["headers"]["Authorization"] == f"Bearer {BEARER}"
    )
    assert json.loads(transport.requests[0]["body"])["message"]["token"] == TOKEN
    assert _state(database, notification_id) == "SENT"


def test_deliver_refuses_a_missing_database_without_migrating(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = tmp_path / "missing.db"

    code = _deliver(database, factory=lambda _config: FakeDeliverySender())

    captured = capsys.readouterr()
    assert code == 2
    assert "apply migrations before deliver" in captured.err
    assert not database.exists()


def test_deliver_refuses_the_production_database_path_as_db(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    sender = FakeDeliverySender()
    config = Config(
        {
            FCM_SERVICE_ACCOUNT_JSON_KEY: SERVICE_ACCOUNT,
            "ASEC_DB_PATH": str(database),
        }
    )

    code = _deliver(database, config=config, factory=lambda _config: sender)

    captured = capsys.readouterr()
    assert code == 2
    assert "production" in captured.err.lower()
    assert sender.preflights == 0


def test_deliver_refuses_when_the_lock_is_held(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    _register(database)
    sender = FakeDeliverySender()

    with delivery_lock(database):
        code = _deliver(database, factory=lambda _config: sender)

    captured = capsys.readouterr()
    assert code == 2
    assert "already running" in captured.err
    assert sender.preflights == 0
    assert _state(database, notification_id) == "PENDING"


def test_deliver_releases_the_lock_on_normal_exit(tmp_path: Path) -> None:
    database = _database(tmp_path)
    sender = FakeDeliverySender()

    code = _deliver(database, factory=lambda _config: sender)

    assert code == 0
    with delivery_lock(database):
        pass


def test_deliver_releases_the_lock_after_ctrl_c(tmp_path: Path) -> None:
    database = _database(tmp_path)
    sender = FakeDeliverySender()

    def stop(_seconds: float) -> None:
        raise KeyboardInterrupt

    code = _deliver(database, args=[], sleep=stop, factory=lambda _config: sender)

    assert code == 0
    with delivery_lock(database):
        pass


def test_deliver_once_exits_2_when_a_tick_raises_unexpectedly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    database = _database(tmp_path)
    connection = connect(database)
    try:
        connection.execute("DROP TABLE announcement")
    finally:
        connection.close()
    sender = FakeDeliverySender()

    with caplog.at_level(logging.ERROR, logger="asec.cli"):
        code = _deliver(database, factory=lambda _config: sender)

    captured = capsys.readouterr()
    assert code == 2
    assert "delivery tick failed: OperationalError" in caplog.text
    assert "no such table" not in caplog.text
    assert "no such table" not in captured.err
    assert not Path(f"{database}.deliver.heartbeat").exists()


def test_deliver_honours_the_delivery_pause(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    _register(database)
    connection = connect(database)
    try:
        pause(connection, control=DELIVERY, actor_person_id=6, now=T0)
    finally:
        connection.close()
    sender = FakeDeliverySender()

    code = _deliver(database, factory=lambda _config: sender)

    captured = capsys.readouterr()
    assert code == 0
    assert sender.preflights == 1
    assert sender.calls == []
    assert "attempted=0 sent=0 retrying=0 exhausted=0" in captured.out
    assert _state(database, notification_id) == "PENDING"
    assert _attempts(database) == []


def test_deliver_exits_2_when_the_push_extra_is_missing(
    tmp_path: Path,
) -> None:
    database = _database(tmp_path)
    notification_id = _notification(database)
    _register(database)
    script = """
import builtins, sys
real_import = builtins.__import__
def blocked(name, *args, **kwargs):
    if name == "google" or name.startswith("google."):
        raise ImportError("push extra is blocked for this test")
    return real_import(name, *args, **kwargs)
builtins.__import__ = blocked
from backend.__main__ import main
raise SystemExit(main(["deliver", "--once", "--db", sys.argv[1]]))
"""
    environment = {**os.environ, FCM_SERVICE_ACCOUNT_JSON_KEY: SERVICE_ACCOUNT}

    result = subprocess.run(
        [sys.executable, "-c", script, str(database)],
        cwd=REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "PUSH_PROVIDER_NOT_CONFIGURED" in result.stderr
    assert _state(database, notification_id) == "PENDING"
    assert _attempts(database) == []
