"""U1 tests: my_assignment on task reads and /tasks/<id> deep links."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.config import Config
from backend.db.connection import connect
from backend.db.migrations import apply_migrations
from backend.fcm_sender import FCM_SERVICE_ACCOUNT_JSON_KEY, FcmPushSender, FcmResponse
from backend.notification_delivery import render_notification
from tests.api_fixtures import (
    AH_ROLL,
    VOLUNTEER2_ROLL,
    VOLUNTEER_ROLL,
    ApiHarness,
    build_harness,
    seed_team,
    seed_world,
)
from tests.notification_fixtures import (
    add_announcement,
    add_approval_decision,
    add_approval_request,
    add_assignee,
    add_notification,
    add_proposal,
    add_task,
    seed_message_chain,
    seed_roster,
)

EXPECTED_TASK_KEYS = frozenset(
    {
        "id",
        "proposal_id",
        "origin",
        "task_type",
        "source_vertical_id",
        "responsible_vertical_id",
        "creator_id",
        "creator_role",
        "description",
        "assignment_mode",
        "people_needed",
        "people_needed_unlimited",
        "cancellation",
        "version",
        "accepted_count",
        "completed_count",
        "my_assignment",
        "approval_state",
        "approval_request_id",
        "updated_at",
        "declined",
        # Additive S2b/S4d read model: escalation status or null.
        "escalation",
    }
)


@pytest.fixture()
def harness(tmp_path: Path) -> ApiHarness:
    built = build_harness(tmp_path)
    seed_world(built.database)
    seed_team(built.database)
    return built


@pytest.fixture()
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "notif.db")
    apply_migrations(connection)
    seed_roster(connection)
    seed_message_chain(connection)
    yield connection
    connection.close()


def _tokens(harness: ApiHarness, *rolls: str) -> dict[str, str]:
    return {roll: harness.sign_in(roll) for roll in rolls}


def _headers(
    token: str, *, key: str | None = None
) -> dict[str, str]:
    headers = {"authorization": f"Bearer {token}"}
    if key is not None:
        headers["idempotency-key"] = key
    return headers


def _create_task(
    harness: ApiHarness,
    ah_token: str,
    *,
    assignment_mode: str = "EXPLICIT",
    assignee_person_ids: list[int] | None = None,
    people_needed: int | None = None,
    key: str = "u1-create-key-0123456789",
) -> dict[str, object]:
    body: dict[str, object] = {
        "source_vertical_id": 1,
        "task_type": "INTERNAL",
        "assignment_mode": assignment_mode,
        "description": "Stage setup",
    }
    if assignee_person_ids is not None:
        body["assignee_person_ids"] = assignee_person_ids
    if people_needed is not None:
        body["people_needed"] = people_needed
    res = harness.call(
        "POST",
        "/tasks",
        headers=_headers(ah_token, key=key),
        json_body=body,
    )
    assert res.status == 201, res.json()
    return res.json()["task"]  # type: ignore[no-any-return]


def test_task_keys_unchanged_except_my_assignment(harness: ApiHarness) -> None:
    toks = _tokens(harness, AH_ROLL, VOLUNTEER_ROLL)
    created = _create_task(harness, toks[AH_ROLL], assignee_person_ids=[4])
    res = harness.call(
        "GET",
        f"/tasks/{created['id']}",
        headers=_headers(toks[VOLUNTEER_ROLL]),
    )
    assert res.status == 200
    assert set(res.json()["task"].keys()) == EXPECTED_TASK_KEYS


def test_my_assignment_null_for_non_assignee_and_tracks_mutations(
    harness: ApiHarness,
) -> None:
    toks = _tokens(harness, AH_ROLL, VOLUNTEER_ROLL)
    created = _create_task(harness, toks[AH_ROLL], assignee_person_ids=[4])
    task_id = created["id"]

    # AH (creator, not an assignee) sees my_assignment = None
    ah_res = harness.call(
        "GET",
        f"/tasks/{task_id}",
        headers=_headers(toks[AH_ROLL]),
    )
    assert ah_res.status == 200
    assert ah_res.json()["task"]["my_assignment"] is None

    # Assigned volunteer sees AWAITING / NOT_STARTED
    vol_res = harness.call(
        "GET",
        f"/tasks/{task_id}",
        headers=_headers(toks[VOLUNTEER_ROLL]),
    )
    assert vol_res.status == 200
    assert vol_res.json()["task"]["my_assignment"] == {
        "agreement": "AWAITING",
        "work_status": "NOT_STARTED",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }

    # Accept -> ACCEPTED / NOT_STARTED
    accept_res = harness.call(
        "POST",
        f"/tasks/{task_id}/agreement",
        headers=_headers(toks[VOLUNTEER_ROLL], key="u1-accept-0123456789"),
        json_body={"agreement": "ACCEPTED"},
    )
    assert accept_res.status == 200
    after_accept = harness.call(
        "GET", f"/tasks/{task_id}", headers=_headers(toks[VOLUNTEER_ROLL])
    )
    assert after_accept.json()["task"]["my_assignment"] == {
        "agreement": "ACCEPTED",
        "work_status": "NOT_STARTED",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }

    # Start -> ACCEPTED / IN_PROGRESS
    start_res = harness.call(
        "POST",
        f"/tasks/{task_id}/status",
        headers=_headers(toks[VOLUNTEER_ROLL], key="u1-start-01234567890"),
        json_body={"status": "IN_PROGRESS"},
    )
    assert start_res.status == 200
    after_start = harness.call(
        "GET", f"/tasks/{task_id}", headers=_headers(toks[VOLUNTEER_ROLL])
    )
    assert after_start.json()["task"]["my_assignment"] == {
        "agreement": "ACCEPTED",
        "work_status": "IN_PROGRESS",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }

    # Complete -> ACCEPTED / COMPLETED
    complete_res = harness.call(
        "POST",
        f"/tasks/{task_id}/status",
        headers=_headers(toks[VOLUNTEER_ROLL], key="u1-done-012345678901"),
        json_body={"status": "COMPLETED"},
    )
    assert complete_res.status == 200
    after_complete = harness.call(
        "GET", f"/tasks/{task_id}", headers=_headers(toks[VOLUNTEER_ROLL])
    )
    assert after_complete.json()["task"]["my_assignment"] == {
        "agreement": "ACCEPTED",
        "work_status": "COMPLETED",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }


def test_my_assignment_after_deny_and_claim(harness: ApiHarness) -> None:
    toks = _tokens(harness, AH_ROLL, VOLUNTEER_ROLL)
    denied_task = _create_task(
        harness, toks[AH_ROLL], assignee_person_ids=[4], key="u1-deny-task-01234567"
    )
    deny_res = harness.call(
        "POST",
        f"/tasks/{denied_task['id']}/agreement",
        headers=_headers(toks[VOLUNTEER_ROLL], key="u1-deny-012345678901"),
        json_body={"agreement": "DENIED"},
    )
    assert deny_res.status == 200
    # Visibility predicate is unchanged: a denied explicit task is hidden from the volunteer
    after_deny_vol = harness.call(
        "GET",
        f"/tasks/{denied_task['id']}",
        headers=_headers(toks[VOLUNTEER_ROLL]),
    )
    assert after_deny_vol.status == 404
    # AH still sees the task with my_assignment = None (does not leak volunteer's DENIED)
    after_deny_ah = harness.call(
        "GET",
        f"/tasks/{denied_task['id']}",
        headers=_headers(toks[AH_ROLL]),
    )
    assert after_deny_ah.status == 200
    assert after_deny_ah.json()["task"]["my_assignment"] is None

    open_task = _create_task(
        harness,
        toks[AH_ROLL],
        assignment_mode="OPEN",
        people_needed=2,
        key="u1-open-task-01234567",
    )
    # Before claiming, volunteer sees my_assignment = None on open task
    before_claim = harness.call(
        "GET",
        f"/tasks/{open_task['id']}",
        headers=_headers(toks[VOLUNTEER_ROLL]),
    )
    assert before_claim.status == 200
    assert before_claim.json()["task"]["my_assignment"] is None

    # Claim -> ACCEPTED / NOT_STARTED
    claim_res = harness.call(
        "POST",
        f"/tasks/{open_task['id']}/claims",
        headers=_headers(toks[VOLUNTEER_ROLL], key="u1-claim-01234567890"),
        json_body={"expected_version": 1},
    )
    assert claim_res.status == 201
    after_claim = harness.call(
        "GET",
        f"/tasks/{open_task['id']}",
        headers=_headers(toks[VOLUNTEER_ROLL]),
    )
    assert after_claim.json()["task"]["my_assignment"] == {
        "agreement": "ACCEPTED",
        "work_status": "NOT_STARTED",
    }


def test_my_assignment_follows_reassignment_and_ignores_cancelled(
    harness: ApiHarness,
) -> None:
    toks = _tokens(harness, AH_ROLL, VOLUNTEER2_ROLL)
    created = _create_task(harness, toks[AH_ROLL], assignee_person_ids=[4])
    task_id = created["id"]

    # Reassign from person 4 (VOLUNTEER_ROLL) to person 7 (VOLUNTEER2_ROLL)
    reassign_res = harness.call(
        "POST",
        f"/tasks/{task_id}/reassign",
        headers=_headers(toks[AH_ROLL], key="u1-reassign-01234567"),
        json_body={"add": [7], "remove": [4], "expected_version": 1},
    )
    assert reassign_res.status == 200

    # New assignee sees AWAITING / NOT_STARTED
    v2_res = harness.call(
        "GET",
        f"/tasks/{task_id}",
        headers=_headers(toks[VOLUNTEER2_ROLL]),
    )
    assert v2_res.status == 200
    assert v2_res.json()["task"]["my_assignment"] == {
        "agreement": "AWAITING",
        "work_status": "NOT_STARTED",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }

    # Previous assignee's row is cancelled; AH sees None
    ah_res = harness.call(
        "GET",
        f"/tasks/{task_id}",
        headers=_headers(toks[AH_ROLL]),
    )
    assert ah_res.status == 200
    assert ah_res.json()["task"]["my_assignment"] is None


def test_my_assignment_present_in_all_four_places_and_isolated_per_caller(
    harness: ApiHarness,
) -> None:
    toks = _tokens(harness, AH_ROLL, VOLUNTEER_ROLL, VOLUNTEER2_ROLL)
    # Task with two volunteers: person 4 (VOLUNTEER_ROLL) and person 7 (VOLUNTEER2_ROLL)
    explicit_task = _create_task(
        harness, toks[AH_ROLL], assignee_person_ids=[4, 7], key="u1-two-vols-012345678"
    )
    open_task = _create_task(
        harness,
        toks[AH_ROLL],
        assignment_mode="OPEN",
        people_needed=2,
        key="u1-open-dash-01234567",
    )

    # Person 4 accepts explicit_task; person 7 remains AWAITING
    harness.call(
        "POST",
        f"/tasks/{explicit_task['id']}/agreement",
        headers=_headers(toks[VOLUNTEER_ROLL], key="u1-v1-acc-0123456789"),
        json_body={"agreement": "ACCEPTED"},
    )

    # Person 4 claims open_task; person 7 does not
    harness.call(
        "POST",
        f"/tasks/{open_task['id']}/claims",
        headers=_headers(toks[VOLUNTEER_ROLL], key="u1-v1-clm-0123456789"),
        json_body={"expected_version": 1},
    )

    # 1. GET /tasks
    list_v1 = harness.call(
        "GET", "/tasks", headers=_headers(toks[VOLUNTEER_ROLL])
    ).json()["tasks"]
    by_id_v1 = {t["id"]: t for t in list_v1}
    assert by_id_v1[explicit_task["id"]]["my_assignment"] == {
        "agreement": "ACCEPTED",
        "work_status": "NOT_STARTED",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }

    list_v2 = harness.call(
        "GET", "/tasks", headers=_headers(toks[VOLUNTEER2_ROLL])
    ).json()["tasks"]
    by_id_v2 = {t["id"]: t for t in list_v2}
    assert by_id_v2[explicit_task["id"]]["my_assignment"] == {
        "agreement": "AWAITING",
        "work_status": "NOT_STARTED",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }
    assert by_id_v2[open_task["id"]]["my_assignment"] is None

    # 2. GET /tasks/{id}
    detail_v2 = harness.call(
        "GET",
        f"/tasks/{explicit_task['id']}",
        headers=_headers(toks[VOLUNTEER2_ROLL]),
    ).json()["task"]
    assert detail_v2["my_assignment"] == {
        "agreement": "AWAITING",
        "work_status": "NOT_STARTED",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }

    # 3 & 4. GET /dashboard/volunteer (tasks and open_tasks)
    dash_v1 = harness.call(
        "GET",
        "/dashboard/volunteer",
        headers=_headers(toks[VOLUNTEER_ROLL]),
    ).json()
    dash_tasks_v1 = {t["id"]: t for t in dash_v1["tasks"]}
    dash_open_v1 = {t["id"]: t for t in dash_v1["open_tasks"]}
    assert dash_tasks_v1[explicit_task["id"]]["my_assignment"] == {
        "agreement": "ACCEPTED",
        "work_status": "NOT_STARTED",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }
    assert dash_open_v1[open_task["id"]]["my_assignment"] == {
        "agreement": "ACCEPTED",
        "work_status": "NOT_STARTED",
    }

    dash_v2 = harness.call(
        "GET",
        "/dashboard/volunteer",
        headers=_headers(toks[VOLUNTEER2_ROLL]),
    ).json()
    dash_tasks_v2 = {t["id"]: t for t in dash_v2["tasks"]}
    dash_open_v2 = {t["id"]: t for t in dash_v2["open_tasks"]}
    assert dash_tasks_v2[explicit_task["id"]]["my_assignment"] == {
        "agreement": "AWAITING",
        "work_status": "NOT_STARTED",
        "assigned_by": {"person_id": 3, "name": "AH One", "role": "AH"},
    }
    assert dash_open_v2[open_task["id"]]["my_assignment"] is None


@pytest.mark.parametrize(
    "event_type",
    [
        "TASK_ASSIGNED",
        "TASK_REASSIGNED",
        "HEAD_CROSS_VERTICAL_TASK",
        "ASSIGNEE_ACCEPTED",
        "ASSIGNEE_DENIED",
        "WORK_COMPLETED",
        "TASK_EDITED",
        "TASK_CANCELLED",
        "OPEN_TASK_AVAILABLE",
    ],
)
def test_task_notification_events_render_task_deep_link(
    conn: sqlite3.Connection, event_type: str
) -> None:
    # Create task 1 and task 2 so task_id != notification_id
    add_proposal(conn, 1, description="first task")
    add_task(conn, 1, proposal_id=1, description="first task")
    add_proposal(conn, 2, attempt_id=1, description="second task")
    add_task(conn, 2, proposal_id=2, description="second task")
    add_assignee(
        conn,
        task_id=2,
        person_id=3,
        agreement="ACCEPTED",
        agreed_at="2026-11-01T10:01:00+00:00",
    )

    notification_id = add_notification(
        conn,
        event_type=event_type,
        recipient_person_id=3,
        dedupe_key=f"u1:{event_type}:2:3",
        task_id=2,
    )
    assert notification_id != 2

    view = render_notification(conn, notification_id)
    assert view.deep_link == "/tasks/2"


def test_non_task_notification_deep_links_unchanged(
    conn: sqlite3.Connection,
) -> None:
    add_proposal(conn, 1, description="Stage the lights")
    proposal_notif = add_notification(
        conn,
        event_type="PROPOSAL_READY",
        recipient_person_id=2,
        dedupe_key="u1:PROPOSAL_READY:1:2",
        proposal_id=1,
    )
    assert render_notification(conn, proposal_notif).deep_link == "/review/1"

    add_task(conn, 1, proposal_id=1, description="Stage the lights")
    add_approval_request(conn, 1, task_id=1, request_message="Need approval")
    req_notif = add_notification(
        conn,
        event_type="CROSS_VERTICAL_REQUEST",
        recipient_person_id=2,
        dedupe_key="u1:CVR:1:2",
        approval_request_id=1,
    )
    assert render_notification(conn, req_notif).deep_link == "/approvals/1"

    add_approval_decision(conn, request_id=1, decision="APPROVED")
    dec_notif = add_notification(
        conn,
        event_type="CROSS_VERTICAL_DECISION",
        recipient_person_id=2,
        dedupe_key="u1:CVD:1:2",
        approval_request_id=1,
    )
    assert render_notification(conn, dec_notif).deep_link == "/tasks/1"

    add_announcement(conn, 1, proposal_id=1)
    ann_notif = add_notification(
        conn,
        event_type="ANNOUNCEMENT",
        recipient_person_id=3,
        dedupe_key="u1:ANN:1:3",
        announcement_id=1,
    )
    assert render_notification(conn, ann_notif).deep_link is None


def test_fcm_push_payload_carries_task_deep_link() -> None:
    captured: list[dict[str, object]] = []

    class _FakeTransport:
        def request(
            self,
            *,
            url: str,
            headers: dict[str, str],
            body: bytes,
            timeout: float,
        ) -> FcmResponse:
            captured.append(json.loads(body.decode("utf-8")))
            return FcmResponse(
                status=200,
                headers={},
                body=b'{"name": "projects/p/messages/1"}',
            )

    class _FakeTokenProvider:
        def token(self, *, service_account_json: str) -> str:
            return "tok"

    sender = FcmPushSender(
        config=Config({FCM_SERVICE_ACCOUNT_JSON_KEY: '{"project_id": "proj"}'}),
        token_provider=_FakeTokenProvider(),
        transport=_FakeTransport(),
    )
    sender.send(
        token="device-tok",
        title="Task assigned",
        body="Stage setup",
        deep_link="/tasks/2",
        collapse_key="task:2",
    )
    assert captured[0]["message"]["data"] == {"deep_link": "/tasks/2"}  # type: ignore[index]
