"""S1: idempotency on task edit / proposal edit and scheduled key cleanup.

The two edit routes used to run outside :func:`_run_mutation`, so a lost
response made the retry look like a stale-version conflict. These tests pin the
replay, reuse and "a 4xx is never stored" rules for both routes, prove the
three naturally repeatable routes stay outside the wrapper, and pin the
bounded, throttled cleanup that the delivery and live loops now run.

Every value here is synthetic. Keys are test values, never credentials.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from backend.__main__ import main  # noqa: E402
from backend.api import idempotency  # noqa: E402
from backend.config import Config, IdempotencySettings  # noqa: E402
from backend.db.connection import connect  # noqa: E402
from backend.db.migrations import apply_migrations  # noqa: E402
from backend.fcm_sender import FCM_SERVICE_ACCOUNT_JSON_KEY  # noqa: E402
from backend.notification_delivery import register_endpoint  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    AH_ROLL,
    NOW,
    VOLUNTEER_ROLL,
    ApiHarness,
    build_harness,
    count,
    make_proposal,
    make_task,
    query,
    seed_world,
)
from tests.notification_fixtures import (  # noqa: E402
    add_notification,
    add_person,
    add_proposal,
    add_task,
    seed_message_chain,
    seed_roster,
)

KEY = "s1-key-0123456789abcdef"
SERVICE_ACCOUNT = '{"project_id": "fake-project"}'


@pytest.fixture()
def harness(tmp_path: Path) -> ApiHarness:
    built = build_harness(tmp_path)
    seed_world(built.database)
    return built


def _headers(harness: ApiHarness, roll: str, key: str = KEY) -> dict[str, str]:
    return {
        "authorization": f"Bearer {harness.sign_in(roll)}",
        "idempotency-key": key,
    }


def _shift(instant: str, seconds: float) -> str:
    parsed = datetime.fromisoformat(instant)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return (parsed + timedelta(seconds=seconds)).isoformat()


def _insert_stored_row(
    database: Path,
    *,
    person_id: int = 4,
    key: str,
    route_key: str = "TASK_CLAIM",
    expires_at: str,
    created_at: str = NOW,
    status: int = 200,
    body: str = '{"ok": true}',
) -> None:
    connection = connect(database)
    try:
        with connection:
            connection.execute(
                "INSERT INTO idempotency_key (person_id, route_key, key,"
                " request_hash, response_status, response_body, created_at,"
                " expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    person_id,
                    route_key,
                    key,
                    "a" * 64,
                    status,
                    body,
                    created_at,
                    expires_at,
                ),
            )
    finally:
        connection.close()


# --- PATCH /tasks/{id} ------------------------------------------------------


def test_task_edit_retry_replays_the_stored_response_and_edits_once(
    harness: ApiHarness,
) -> None:
    task_id = make_task(harness.database)
    headers = _headers(harness, AH_ROLL)
    body = {"expected_version": 1, "description": "Bring the spare generator"}

    first = harness.call(
        "PATCH", f"/tasks/{task_id}", headers=headers, json_body=body
    )
    second = harness.call(
        "PATCH", f"/tasks/{task_id}", headers=headers, json_body=body
    )

    assert first.status == 200
    assert second.status == 200
    assert second.body == first.body
    stored = query(
        harness.database, "SELECT version, description FROM task WHERE id = ?",
        (task_id,),
    )[0]
    assert stored["version"] == 2
    assert stored["description"] == "Bring the spare generator"
    assert count(harness.database, "idempotency_key") == 1


def test_task_edit_same_key_with_a_different_body_is_a_reuse(
    harness: ApiHarness,
) -> None:
    task_id = make_task(harness.database)
    headers = _headers(harness, AH_ROLL)

    first = harness.call(
        "PATCH",
        f"/tasks/{task_id}",
        headers=headers,
        json_body={"expected_version": 1, "description": "First wording"},
    )
    reused = harness.call(
        "PATCH",
        f"/tasks/{task_id}",
        headers=headers,
        json_body={"expected_version": 2, "description": "Second wording"},
    )

    assert first.status == 200
    assert reused.status == 422
    assert reused.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    stored = query(
        harness.database, "SELECT version, description FROM task WHERE id = ?",
        (task_id,),
    )[0]
    assert stored["version"] == 2
    assert stored["description"] == "First wording"


def test_a_refused_task_edit_is_not_stored_so_the_retry_can_succeed(
    harness: ApiHarness,
) -> None:
    task_id = make_task(harness.database)
    headers = _headers(harness, AH_ROLL)

    stale = harness.call(
        "PATCH",
        f"/tasks/{task_id}",
        headers=headers,
        json_body={"expected_version": 9, "description": "Too late"},
    )
    assert stale.status == 409
    assert count(harness.database, "idempotency_key") == 0

    retried = harness.call(
        "PATCH",
        f"/tasks/{task_id}",
        headers=headers,
        json_body={"expected_version": 1, "description": "Too late"},
    )
    assert retried.status == 200
    assert count(harness.database, "idempotency_key") == 1


# --- POST /proposals/{id}/edits --------------------------------------------


def test_proposal_edit_retry_replays_and_appends_one_revision(
    harness: ApiHarness,
) -> None:
    proposal_id = make_proposal(
        harness.database,
        sender_person_id=3,
        assignees=(("Volunteer One", "RESOLVED", 4, "MENTION"),),
    )
    headers = _headers(harness, AH_ROLL)
    body = {"expected_revision_number": 0, "description": "Bring a generator"}

    first = harness.call(
        "POST", f"/proposals/{proposal_id}/edits", headers=headers, json_body=body
    )
    second = harness.call(
        "POST", f"/proposals/{proposal_id}/edits", headers=headers, json_body=body
    )

    assert first.status == 200
    assert second.status == 200
    assert second.body == first.body
    assert count(
        harness.database, "proposal_revision", "proposal_id = ?", (proposal_id,)
    ) == 1
    assert count(harness.database, "idempotency_key") == 1


def test_proposal_edit_same_key_with_a_different_body_is_a_reuse(
    harness: ApiHarness,
) -> None:
    proposal_id = make_proposal(
        harness.database,
        sender_person_id=3,
        assignees=(("Volunteer One", "RESOLVED", 4, "MENTION"),),
    )
    headers = _headers(harness, AH_ROLL)

    first = harness.call(
        "POST",
        f"/proposals/{proposal_id}/edits",
        headers=headers,
        json_body={"expected_revision_number": 0, "description": "First draft"},
    )
    reused = harness.call(
        "POST",
        f"/proposals/{proposal_id}/edits",
        headers=headers,
        json_body={"expected_revision_number": 1, "description": "Second draft"},
    )

    assert first.status == 200
    assert reused.status == 422
    assert reused.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert count(
        harness.database, "proposal_revision", "proposal_id = ?", (proposal_id,)
    ) == 1


def test_a_refused_proposal_edit_is_not_stored(
    harness: ApiHarness,
) -> None:
    proposal_id = make_proposal(
        harness.database,
        sender_person_id=3,
        assignees=(("Volunteer One", "RESOLVED", 4, "MENTION"),),
    )
    headers = _headers(harness, AH_ROLL)

    stale = harness.call(
        "POST",
        f"/proposals/{proposal_id}/edits",
        headers=headers,
        json_body={"expected_revision_number": 7, "description": "Too late"},
    )
    assert stale.status == 409
    assert count(harness.database, "idempotency_key") == 0

    retried = harness.call(
        "POST",
        f"/proposals/{proposal_id}/edits",
        headers=headers,
        json_body={"expected_revision_number": 0, "description": "Too late"},
    )
    assert retried.status == 200
    assert count(harness.database, "idempotency_key") == 1


# --- naturally repeatable routes stay outside the wrapper -------------------


def test_marking_a_notification_read_twice_is_not_an_error(
    harness: ApiHarness,
) -> None:
    task_id = make_task(harness.database)
    connection = connect(harness.database)
    try:
        with connection:
            notification_id = add_notification(
                connection,
                event_type="TASK_ASSIGNED",
                recipient_person_id=4,
                dedupe_key="S1-READ:1:4",
                created_at=NOW,
                task_id=task_id,
            )
    finally:
        connection.close()
    headers = _headers(harness, VOLUNTEER_ROLL)

    first = harness.call(
        "POST", f"/notifications/{notification_id}/read", headers=headers
    )
    second = harness.call(
        "POST", f"/notifications/{notification_id}/read", headers=headers
    )

    assert first.status == 200
    assert first.json()["read"] is True
    assert second.status == 200
    assert second.json()["read"] is False
    assert count(harness.database, "idempotency_key") == 0


def test_deactivating_an_endpoint_twice_is_not_an_error(
    harness: ApiHarness,
) -> None:
    connection = connect(harness.database)
    try:
        endpoint_id = register_endpoint(
            connection, person_id=4, token="fake-endpoint-token", now=NOW
        )
    finally:
        connection.close()
    headers = _headers(harness, VOLUNTEER_ROLL)

    first = harness.call(
        "DELETE", f"/push-endpoints/{endpoint_id}", headers=headers
    )
    second = harness.call(
        "DELETE", f"/push-endpoints/{endpoint_id}", headers=headers
    )

    assert first.status == 200
    assert second.status == 200
    assert second.body == first.body
    assert count(harness.database, "idempotency_key") == 0


def test_a_second_logout_fails_authentication_but_is_never_stored(
    harness: ApiHarness,
) -> None:
    """A revoked token fails by design (existing contract); no key is stored."""
    token = harness.sign_in(VOLUNTEER_ROLL)

    first = harness.logout(token)
    second = harness.logout(token)

    assert first.status == 204
    assert second.status == 401
    assert second.json()["error"]["code"] == "UNAUTHENTICATED"
    assert count(harness.database, "idempotency_key") == 0


# --- scheduled cleanup ------------------------------------------------------


def test_cleanup_due_is_bounded_throttled_and_keeps_live_rows(
    harness: ApiHarness,
) -> None:
    _insert_stored_row(
        harness.database,
        key="expired-1-0123456789abcd",
        expires_at=_shift(NOW, -1),
    )
    _insert_stored_row(
        harness.database,
        key="expired-2-0123456789abcd",
        expires_at=_shift(NOW, -1),
    )
    _insert_stored_row(
        harness.database,
        key="live-row-0123456789abcde",
        expires_at=_shift(NOW, 7200),
    )
    connection = connect(harness.database)
    try:
        throttle = idempotency.CleanupThrottle()
        first = idempotency.cleanup_due(
            connection, now=NOW, throttle=throttle, batch_limit=1
        )
        assert first == 1
        assert count(harness.database, "idempotency_key") == 2

        throttled = idempotency.cleanup_due(
            connection, now=_shift(NOW, 60), throttle=throttle, batch_limit=10
        )
        assert throttled == 0
        assert count(harness.database, "idempotency_key") == 2

        later = idempotency.cleanup_due(
            connection,
            now=_shift(NOW, 3601),
            throttle=throttle,
            batch_limit=10,
        )
        assert later == 1
        remaining = query(
            harness.database, "SELECT key FROM idempotency_key"
        )
        assert [row["key"] for row in remaining] == ["live-row-0123456789abcde"]
    finally:
        connection.close()


def test_cleanup_due_marks_the_attempt_before_running_and_never_raises(
    harness: ApiHarness,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(*_args: Any, **_kwargs: Any) -> int:
        raise sqlite3.OperationalError("database is busy somewhere")

    monkeypatch.setattr(idempotency, "cleanup_expired", explode)
    connection = connect(harness.database)
    try:
        throttle = idempotency.CleanupThrottle()
        with caplog.at_level(logging.ERROR, logger="asec.api.idempotency"):
            assert idempotency.cleanup_due(
                connection, now=NOW, throttle=throttle, batch_limit=10
            ) == 0
            # The attempt was marked before the failure: no retry this hour.
            assert idempotency.cleanup_due(
                connection,
                now=_shift(NOW, 60),
                throttle=throttle,
                batch_limit=10,
            ) == 0
    finally:
        connection.close()
    assert "idempotency cleanup failed: OperationalError" in caplog.text
    assert "database is busy somewhere" not in caplog.text


# --- the delivery and live ticks really run the cleanup ---------------------


class FakeDeliverySender:
    def __init__(self) -> None:
        self.calls = 0

    def preflight(self) -> None:
        return None

    def send(self, **_kwargs: Any) -> str:
        self.calls += 1
        return "fake-provider-message"


def _delivery_database(tmp_path: Path) -> Path:
    database = tmp_path / "s1-deliver.db"
    connection = connect(database)
    try:
        apply_migrations(connection)
        seed_roster(connection)
        seed_message_chain(connection)
        add_proposal(connection, 1)
        add_task(connection, 1)
        add_notification(
            connection,
            event_type="TASK_ASSIGNED",
            recipient_person_id=3,
            dedupe_key="S1-DELIVER:1:3",
            task_id=1,
        )
        register_endpoint(
            connection, person_id=3, token="fake-delivery-token", now=NOW
        )
    finally:
        connection.close()
    return database


def test_delivery_tick_cleans_expired_rows_without_blocking_delivery(
    tmp_path: Path,
) -> None:
    database = _delivery_database(tmp_path)
    _insert_stored_row(
        database,
        key="expired-deliver-012345678",
        expires_at=_shift(NOW, -1),
    )
    sender = FakeDeliverySender()

    code = main(
        ["deliver", "--db", str(database), "--once"],
        config=Config({FCM_SERVICE_ACCOUNT_JSON_KEY: SERVICE_ACCOUNT}),
        sleep=lambda _seconds: None,
        now=lambda: NOW,
        push_sender_factory=lambda _config: sender,
    )

    assert code == 0
    assert sender.calls == 1
    assert count(database, "idempotency_key") == 0


def test_a_cleanup_failure_does_not_stop_a_delivery_tick(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = _delivery_database(tmp_path)
    _insert_stored_row(
        database,
        key="expired-deliver-012345678",
        expires_at=_shift(NOW, -1),
    )
    sender = FakeDeliverySender()

    def explode(*_args: Any, **_kwargs: Any) -> int:
        raise sqlite3.OperationalError("private detail must not be logged")

    monkeypatch.setattr(idempotency, "cleanup_expired", explode)
    with caplog.at_level(logging.ERROR, logger="asec.api.idempotency"):
        code = main(
            ["deliver", "--db", str(database), "--once"],
            config=Config({FCM_SERVICE_ACCOUNT_JSON_KEY: SERVICE_ACCOUNT}),
            sleep=lambda _seconds: None,
            now=lambda: NOW,
            push_sender_factory=lambda _config: sender,
        )

    assert code == 0
    assert sender.calls == 1
    assert count(database, "idempotency_key") == 1
    assert "idempotency cleanup failed: OperationalError" in caplog.text
    assert "private detail must not be logged" not in caplog.text


class FakeTransport:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)

    def request(self, **_kwargs: Any) -> Any:
        return self._responses.pop(0)


def test_run_live_cycle_cleans_expired_rows(tmp_path: Path) -> None:
    from backend.discord_adapter import HttpResponse

    database = tmp_path / "s1-live.db"
    connection = connect(database)
    try:
        apply_migrations(connection)
        add_person(connection, 4, "Synthetic Volunteer", "Volunteer")
        connection.execute(
            "INSERT INTO source_group (id, discord_channel_id) VALUES (1, 'chan-1')"
        )
    finally:
        connection.close()
    _insert_stored_row(
        database,
        key="expired-live-0123456789ab",
        expires_at="2026-12-09T00:00:00+00:00",
        created_at="2026-12-08T00:00:00+00:00",
    )
    transport = FakeTransport(
        [
            HttpResponse(status=200, headers={}, body=b"[]"),
            HttpResponse(status=200, headers={}, body=b"[]"),
        ]
    )

    code = main(
        ["run-live", "--db", str(database), "--once"],
        config=Config({"DISCORD_BOT_TOKEN": "test-token-not-a-secret"}),
        transport=transport,
        now=lambda: "2026-12-10T00:00:00+00:00",
    )

    assert code == 0
    assert count(database, "idempotency_key") == 0


def test_cleanup_defaults_come_from_the_validated_settings() -> None:
    settings = IdempotencySettings()
    assert idempotency.CLEANUP_INTERVAL_SECONDS == 3600
    assert settings.cleanup_batch >= 1
