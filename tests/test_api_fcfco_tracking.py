"""FCO cross-vertical tracking and explicit in-app nudges (S2b)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.config import ConfigError  # noqa: E402
from backend.db.connection import connect  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    AH_ROLL,
    HEAD_ROLL,
    NOW,
    VOLUNTEER_ROLL,
    WORLD_AT,
    ApiHarness,
    add_person,
    api_config,
    assign,
    build_harness,
    count,
    make_approval,
    make_task,
    query,
    seed_world,
)

FCO_ID = 21
FC_ID = 20
TARGET_HEAD_ID = 8
TARGET_AH_ID = 9
SECOND_FCO_ID = 22

FCO_ROLL = "R-FCO"
FCO2_ROLL = "R-FCO2"
FC_ROLL = "R-FC"
TARGET_HEAD_ROLL = "R-TARGET-HEAD"
TARGET_AH_ROLL = "R-TARGET-AH"


def _global_person(
    harness: ApiHarness, person_id: int, role: str, roll: str, name: str
) -> None:
    connection = connect(harness.database)
    try:
        connection.execute(
            "INSERT INTO person (id, name, discord_user_id, phone, role,"
            " reports_to, active, roll_number) VALUES (?, ?, ?, ?, ?, NULL, 1, ?)",
            (
                person_id,
                name,
                f"user-{person_id}",
                f"synthetic-phone-{person_id}",
                role,
                roll,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def _harness(
    tmp_path: Path, values: dict[str, str] | None = None
) -> ApiHarness:
    config_values = {"AUTH_OTP_REQUEST_LIMIT": "100"}
    if values is not None:
        config_values.update(values)
    harness = build_harness(
        tmp_path,
        config=api_config(config_values),
    )
    seed_world(harness.database)
    _global_person(harness, FC_ID, "FC", FC_ROLL, "FC Coordinator")
    _global_person(harness, FCO_ID, "FCO", FCO_ROLL, "FCO Coordinator")
    add_person(
        harness.database,
        person_id=TARGET_HEAD_ID,
        name="Target Head",
        role="Head",
        roll_number=TARGET_HEAD_ROLL,
        discord_id="100000000000000008",
        vertical_id=2,
    )
    add_person(
        harness.database,
        person_id=TARGET_AH_ID,
        name="Target AH",
        role="AH",
        roll_number=TARGET_AH_ROLL,
        discord_id="100000000000000009",
        vertical_id=2,
    )
    return harness


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _pending_request(
    harness: ApiHarness,
) -> tuple[int, int]:
    task_id = make_task(
        harness.database,
        creator_id=3,
        source_vertical_id=1,
        responsible_vertical_id=2,
        approval_state="PENDING",
    )
    request_id = make_approval(
        harness.database,
        task_id,
        requested_by=3,
        recipients=(TARGET_HEAD_ID, TARGET_AH_ID),
    )
    return task_id, request_id


def _live_task(
    harness: ApiHarness,
    *,
    source_vertical_id: int = 1,
    responsible_vertical_id: int = 2,
    approval_state: str = "NOT_REQUIRED",
    assignment_mode: str = "EXPLICIT",
    people_needed: int | None = None,
    people_needed_unlimited: int = 0,
    cancellation: str = "ACTIVE",
) -> int:
    return make_task(
        harness.database,
        creator_id=2,
        source_vertical_id=source_vertical_id,
        responsible_vertical_id=responsible_vertical_id,
        approval_state=approval_state,
        assignment_mode=assignment_mode,
        people_needed=people_needed,
        people_needed_unlimited=people_needed_unlimited,
        cancellation=cancellation,
    )


def _nudge(
    harness: ApiHarness,
    roll: str,
    *,
    item_type: str,
    item_id: int,
    key: str | None = None,
):
    headers = _headers(harness, roll)
    if key is not None:
        headers["Idempotency-Key"] = key
    return harness.call(
        "POST",
        "/coordination/nudges",
        headers=headers,
        json_body={"item_type": item_type, "item_id": item_id},
    )


def _tracking(harness: ApiHarness) -> dict[str, object]:
    response = harness.call(
        "GET", "/coordination/tracking", headers=_headers(harness, FCO_ROLL)
    )
    assert response.status == 200, response.body
    return response.json()


def test_fco_tracking_reads_pending_decided_and_outstanding_work(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    pending_task, pending_request = _pending_request(harness)

    live_task = _live_task(harness)
    assign(harness.database, live_task, 4, agreement="ACCEPTED")
    assign(
        harness.database,
        live_task,
        7,
        agreement="ACCEPTED",
        work_status="IN_PROGRESS",
    )

    completed_task = _live_task(harness)
    assign(
        harness.database,
        completed_task,
        4,
        agreement="ACCEPTED",
        work_status="COMPLETED",
    )

    decided_task, decided_request = _pending_request(harness)
    decision = harness.call(
        "POST",
        f"/approvals/{decided_request}/decision",
        headers=_headers(harness, TARGET_AH_ROLL),
        json_body={"decision": "DENIED"},
    )
    assert decision.status == 200, decision.body

    tracking = _tracking(harness)

    assert [item["request_id"] for item in tracking["pending_requests"]] == [
        pending_request
    ]
    assert [item["task_id"] for item in tracking["pending_requests"]] == [
        pending_task
    ]
    assert [item["request_id"] for item in tracking["decided_requests"]] == [
        decided_request
    ]
    decided = tracking["decided_requests"][0]
    assert decided["task_id"] == decided_task
    assert decided["decision"] == "DENIED"
    assert decided["decider_name"] == "Target AH"
    assert decided["decider_role"] == "AH"
    assert decided["decided_at"] is not None

    assert [item["task_id"] for item in tracking["outstanding_tasks"]] == [
        live_task
    ]
    outstanding = tracking["outstanding_tasks"][0]
    assert outstanding["accepted_count"] == 2
    assert outstanding["completed_count"] == 0
    assert outstanding["people_needed"] is None
    assert outstanding["people_needed_unlimited"] is False

    expected_elapsed = int(
        (
            datetime.fromisoformat(NOW) - datetime.fromisoformat(WORLD_AT)
        ).total_seconds()
    )
    assert tracking["pending_requests"][0]["elapsed_seconds"] == expected_elapsed
    # Older than the 12-hour default threshold, so the read model flags it.
    assert tracking["pending_requests"][0]["stale"] is True
    assert outstanding["elapsed_seconds"] == expected_elapsed

    harness.clock.advance(60)
    advanced = _tracking(harness)
    assert (
        advanced["pending_requests"][0]["elapsed_seconds"]
        == expected_elapsed + 60
    )
    assert (
        advanced["outstanding_tasks"][0]["elapsed_seconds"]
        == expected_elapsed + 60
    )


def test_pending_stale_flag_uses_strict_threshold_boundary(
    tmp_path: Path,
) -> None:
    expected_elapsed = int(
        (
            datetime.fromisoformat(NOW) - datetime.fromisoformat(WORLD_AT)
        ).total_seconds()
    )

    # A larger threshold keeps the same request fresh.
    (tmp_path / "fresh").mkdir()
    fresh = _harness(
        tmp_path / "fresh",
        {"FCO_PENDING_STALE_SECONDS": str(expected_elapsed + 1)},
    )
    _pending_request(fresh)
    assert _tracking(fresh)["pending_requests"][0]["stale"] is False

    # Exactly at the threshold is not stale; one second older is.
    (tmp_path / "boundary").mkdir()
    boundary = _harness(
        tmp_path / "boundary",
        {"FCO_PENDING_STALE_SECONDS": str(expected_elapsed)},
    )
    _pending_request(boundary)
    assert _tracking(boundary)["pending_requests"][0]["stale"] is False
    boundary.clock.advance(1)
    assert _tracking(boundary)["pending_requests"][0]["stale"] is True

    # A smaller threshold flags the request immediately.
    (tmp_path / "stale").mkdir()
    stale = _harness(
        tmp_path / "stale",
        {"FCO_PENDING_STALE_SECONDS": str(expected_elapsed - 1)},
    )
    _pending_request(stale)
    assert _tracking(stale)["pending_requests"][0]["stale"] is True


def test_tracking_never_exposes_volunteer_names_or_contact_data(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    _pending_request(harness)
    live_task = _live_task(harness)
    assign(harness.database, live_task, 4, agreement="ACCEPTED")
    assign(harness.database, live_task, 7, agreement="ACCEPTED")

    body = harness.call(
        "GET", "/coordination/tracking", headers=_headers(harness, FCO_ROLL)
    ).body.decode("utf-8")

    assert "Volunteer One" not in body
    assert "Volunteer Two" not in body
    assert "ph-4" not in body
    assert "ph-7" not in body


def test_finite_open_work_stays_outstanding_until_every_place_completes(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    partly_filled = _live_task(
        harness,
        assignment_mode="OPEN",
        people_needed=2,
        people_needed_unlimited=0,
    )
    assign(
        harness.database,
        partly_filled,
        4,
        agreement="ACCEPTED",
        work_status="COMPLETED",
    )
    fully_completed = _live_task(
        harness,
        assignment_mode="OPEN",
        people_needed=2,
        people_needed_unlimited=0,
    )
    assign(
        harness.database,
        fully_completed,
        4,
        agreement="ACCEPTED",
        work_status="COMPLETED",
    )
    assign(
        harness.database,
        fully_completed,
        7,
        agreement="ACCEPTED",
        work_status="COMPLETED",
    )

    tracking = _tracking(harness)
    assert [item["task_id"] for item in tracking["outstanding_tasks"]] == [
        partly_filled
    ]


@pytest.mark.parametrize(
    "roll", [FC_ROLL, HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL, ADMIN_ROLL]
)
def test_only_fco_can_read_tracking_or_nudge(tmp_path: Path, roll: str) -> None:
    harness = _harness(tmp_path)
    _task_id, request_id = _pending_request(harness)

    assert (
        harness.call(
            "GET", "/coordination/tracking", headers=_headers(harness, roll)
        ).status
        == 403
    )
    assert _nudge(
        harness, roll, item_type="APPROVAL_REQUEST", item_id=request_id
    ).status == 403
    assert count(harness.database, "notification") == 0


def test_fco_nudge_records_audit_and_notifies_request_recipients(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id, request_id = _pending_request(harness)

    response = _nudge(
        harness,
        FCO_ROLL,
        item_type="APPROVAL_REQUEST",
        item_id=request_id,
    )
    assert response.status == 200, response.body
    payload = response.json()
    assert payload["item_type"] == "APPROVAL_REQUEST"
    assert payload["item_id"] == request_id
    assert payload["nudged_person_ids"] == [TARGET_HEAD_ID, TARGET_AH_ID]
    assert payload["skipped_person_ids"] == []
    assert payload["notified"] == 2

    notifications = query(
        harness.database,
        "SELECT event_type, recipient_person_id, approval_request_id, task_id,"
        " delivery_state FROM notification ORDER BY recipient_person_id",
    )
    assert [
        (
            row["event_type"],
            row["recipient_person_id"],
            row["approval_request_id"],
            row["task_id"],
        )
        for row in notifications
    ] == [
        ("FCO_COORDINATION_NUDGE", TARGET_HEAD_ID, request_id, None),
        ("FCO_COORDINATION_NUDGE", TARGET_AH_ID, request_id, None),
    ]
    assert all(row["delivery_state"] == "PENDING" for row in notifications)

    history = query(
        harness.database,
        "SELECT field_name, new_value, actor_person_id, actor_role,"
        " actor_vertical_id, reason FROM task_history WHERE task_id = ?"
        " ORDER BY id",
        (task_id,),
    )
    assert len(history) == 2
    assert {
        (row["field_name"], row["new_value"], row["reason"]) for row in history
    } == {
        (
            "FCO_COORDINATION_NUDGE",
            f"APPROVAL_REQUEST:{request_id}",
            f"NUDGE_RECIPIENT:{TARGET_HEAD_ID}",
        ),
        (
            "FCO_COORDINATION_NUDGE",
            f"APPROVAL_REQUEST:{request_id}",
            f"NUDGE_RECIPIENT:{TARGET_AH_ID}",
        ),
    }
    for row in history:
        assert (row["actor_person_id"], row["actor_role"]) == (FCO_ID, "FCO")
        assert row["actor_vertical_id"] is None

    for roll in (TARGET_HEAD_ROLL, TARGET_AH_ROLL):
        visible = harness.call(
            "GET", "/notifications", headers=_headers(harness, roll)
        ).json()["notifications"]
        nudge = next(
            item
            for item in visible
            if item["event_type"] == "FCO_COORDINATION_NUDGE"
        )
        assert "FCO Coordinator" in nudge["body"]


def test_fco_nudge_reaches_current_target_head_and_ah_for_live_work(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    task_id = _live_task(harness)
    assign(harness.database, task_id, 4, agreement="ACCEPTED")

    response = _nudge(harness, FCO_ROLL, item_type="TASK", item_id=task_id)
    assert response.status == 200, response.body
    assert response.json()["nudged_person_ids"] == [
        TARGET_HEAD_ID,
        TARGET_AH_ID,
    ]

    notifications = query(
        harness.database,
        "SELECT event_type, recipient_person_id, approval_request_id, task_id"
        " FROM notification ORDER BY recipient_person_id",
    )
    assert [
        (row["event_type"], row["recipient_person_id"], row["task_id"])
        for row in notifications
    ] == [
        ("FCO_COORDINATION_NUDGE", TARGET_HEAD_ID, task_id),
        ("FCO_COORDINATION_NUDGE", TARGET_AH_ID, task_id),
    ]
    assert all(row["approval_request_id"] is None for row in notifications)
    # No volunteer is an FCO nudge recipient.
    assert {row["recipient_person_id"] for row in notifications} == {
        TARGET_HEAD_ID,
        TARGET_AH_ID,
    }

    history = query(
        harness.database,
        "SELECT new_value, reason FROM task_history WHERE task_id = ? ORDER BY id",
        (task_id,),
    )
    assert {row["new_value"] for row in history} == {f"TASK:{task_id}"}


def test_nudge_cooldown_is_per_fco_item_and_recipient(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    _task_id, request_id = _pending_request(harness)

    first = _nudge(
        harness,
        FCO_ROLL,
        item_type="APPROVAL_REQUEST",
        item_id=request_id,
    )
    assert first.status == 200, first.body
    assert count(harness.database, "notification") == 2

    # The same FCO, item and recipients are inside the default four-hour window.
    assert (
        _nudge(
            harness,
            FCO_ROLL,
            item_type="APPROVAL_REQUEST",
            item_id=request_id,
        ).status
        == 409
    )
    assert count(harness.database, "notification") == 2

    # A different FCO has its own cooldown key.
    _global_person(harness, SECOND_FCO_ID, "FCO", FCO2_ROLL, "Second FCO")
    assert (
        _nudge(
            harness,
            FCO2_ROLL,
            item_type="APPROVAL_REQUEST",
            item_id=request_id,
        ).status
        == 200
    )
    assert count(harness.database, "notification") == 4

    harness.clock.advance(4 * 60 * 60 - 1)
    assert (
        _nudge(
            harness,
            FCO_ROLL,
            item_type="APPROVAL_REQUEST",
            item_id=request_id,
        ).status
        == 409
    )
    harness.clock.advance(2)
    assert (
        _nudge(
            harness,
            FCO_ROLL,
            item_type="APPROVAL_REQUEST",
            item_id=request_id,
        ).status
        == 200
    )
    assert count(harness.database, "notification") == 6


def test_nudge_cooldown_window_is_configurable(tmp_path: Path) -> None:
    harness = _harness(tmp_path, {"FCO_NUDGE_COOLDOWN_SECONDS": "60"})
    _task_id, request_id = _pending_request(harness)

    assert (
        _nudge(
            harness,
            FCO_ROLL,
            item_type="APPROVAL_REQUEST",
            item_id=request_id,
        ).status
        == 200
    )
    harness.clock.advance(59)
    assert (
        _nudge(
            harness,
            FCO_ROLL,
            item_type="APPROVAL_REQUEST",
            item_id=request_id,
        ).status
        == 409
    )
    harness.clock.advance(2)
    assert (
        _nudge(
            harness,
            FCO_ROLL,
            item_type="APPROVAL_REQUEST",
            item_id=request_id,
        ).status
        == 200
    )


def test_nudge_cooldown_configuration_is_validated(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        build_harness(
            tmp_path,
            config=api_config({"FCO_NUDGE_COOLDOWN_SECONDS": "0"}),
        )


def test_pending_stale_configuration_is_validated(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        build_harness(
            tmp_path,
            config=api_config({"FCO_PENDING_STALE_SECONDS": "0"}),
        )


def test_nudge_refuses_decided_completed_cancelled_and_unknown_items(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    _task_id, request_id = _pending_request(harness)
    assert (
        harness.call(
            "POST",
            f"/approvals/{request_id}/decision",
            headers=_headers(harness, TARGET_AH_ROLL),
            json_body={"decision": "APPROVED"},
        ).status
        == 200
    )
    assert (
        _nudge(
            harness,
            FCO_ROLL,
            item_type="APPROVAL_REQUEST",
            item_id=request_id,
        ).status
        == 409
    )

    completed = _live_task(harness)
    assign(
        harness.database,
        completed,
        4,
        agreement="ACCEPTED",
        work_status="COMPLETED",
    )
    assert (
        _nudge(harness, FCO_ROLL, item_type="TASK", item_id=completed).status
        == 409
    )

    cancelled = _live_task(harness, cancellation="CANCELLED")
    assert (
        _nudge(harness, FCO_ROLL, item_type="TASK", item_id=cancelled).status
        == 409
    )

    pending_task, _pending = _pending_request(harness)
    assert (
        _nudge(harness, FCO_ROLL, item_type="TASK", item_id=pending_task).status
        == 409
    )

    internal = _live_task(
        harness, source_vertical_id=1, responsible_vertical_id=1
    )
    assert (
        _nudge(harness, FCO_ROLL, item_type="TASK", item_id=internal).status
        == 409
    )

    assert (
        _nudge(
            harness,
            FCO_ROLL,
            item_type="APPROVAL_REQUEST",
            item_id=9999,
        ).status
        == 404
    )
    assert (
        _nudge(harness, FCO_ROLL, item_type="TASK", item_id=9999).status == 404
    )
    assert (
        count(
            harness.database,
            "task_history",
            "field_name = 'FCO_COORDINATION_NUDGE'",
        )
        == 0
    )
    assert (
        count(
            harness.database,
            "notification",
            "event_type = 'FCO_COORDINATION_NUDGE'",
        )
        == 0
    )


def test_nudge_retry_with_the_same_idempotency_key_does_not_duplicate(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    _task_id, request_id = _pending_request(harness)
    key = "fcfco-nudge-key-0001"

    first = _nudge(
        harness,
        FCO_ROLL,
        item_type="APPROVAL_REQUEST",
        item_id=request_id,
        key=key,
    )
    assert first.status == 200, first.body
    second = _nudge(
        harness,
        FCO_ROLL,
        item_type="APPROVAL_REQUEST",
        item_id=request_id,
        key=key,
    )

    assert second.status == first.status
    assert second.body == first.body
    assert count(harness.database, "notification") == 2
    assert (
        count(
            harness.database,
            "task_history",
            "field_name = 'FCO_COORDINATION_NUDGE'",
        )
        == 2
    )
