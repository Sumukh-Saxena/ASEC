"""Admin read routes (W4; FR-AUT-01/04, FR-UI-05, NFR-REL-06).

These routes are Admin-only at the matrix level, record a denial before the 403,
and return read-model payloads only: no configuration value, no message content
and no roster personal data. ``/admin/config`` is the redacted public view.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.db.connection import connect  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    ADMIN_ROLL,
    AH_ROLL,
    HEAD_ROLL,
    NOW,
    VOLUNTEER_ROLL,
    ApiHarness,
    api_config,
    build_harness,
    make_proposal,
    make_task,
    query,
    seed_world,
)

SECRET_VALUE = "not-a-real-discord-token-0000"


@pytest.fixture()
def harness(tmp_path: Path) -> ApiHarness:
    built = build_harness(tmp_path)
    seed_world(built.database)
    return built


def _headers(harness: ApiHarness, roll: str) -> dict[str, str]:
    return {"authorization": f"Bearer {harness.sign_in(roll)}"}


def _eval_harness(tmp_path: Path) -> ApiHarness:
    """A harness with an active privacy notice and consented concerned people."""
    notice = tmp_path / "notice.txt"
    notice.write_text("Synthetic evaluation notice\n", encoding="utf-8")
    built = build_harness(
        tmp_path,
        config=api_config(
            {
                "PRIVACY_NOTICE_VERSION": "notice-v1",
                "PRIVACY_NOTICE_FILE": str(notice),
            }
        ),
    )
    seed_world(built.database)
    digest = hashlib.sha256(notice.read_bytes()).hexdigest()
    connection = connect(built.database)
    try:
        with connection:
            for person_id in (3, 4):
                connection.execute(
                    "INSERT INTO consent_record (person_id, festival_id,"
                    " notice_version, accepted_at, text_sha256)"
                    " VALUES (?, 'default', 'notice-v1', ?, ?)",
                    (person_id, NOW, digest),
                )
    finally:
        connection.close()
    return built


@pytest.mark.parametrize(
    "path",
    [
        "/admin/denials",
        "/admin/attempts",
        "/admin/config",
        "/admin/evaluation/export",
        "/admin/otp-deliveries",
    ],
)
def test_a_non_admin_is_a_recorded_403(harness: ApiHarness, path: str) -> None:
    headers = _headers(harness, AH_ROLL)

    response = harness.call("GET", path, headers=headers)

    assert response.status == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    rows = query(
        harness.database,
        "SELECT * FROM authorization_denial WHERE actor_person_id = 3"
        " AND reason = 'NOT_ROLE'",
    )
    assert len(rows) == 1


def test_an_admin_reads_the_denial_ledger(harness: ApiHarness) -> None:
    # Cause one recorded denial through a real route first.
    harness.call("GET", "/approvals", headers=_headers(harness, VOLUNTEER_ROLL))

    response = harness.call(
        "GET", "/admin/denials", headers=_headers(harness, ADMIN_ROLL)
    )

    assert response.status == 200
    body = response.json()
    assert body["limit"] >= 1
    operations = [row["operation"] for row in body["denials"]]
    assert "APPROVAL_LIST" in operations
    first = body["denials"][0]
    assert set(first) == {
        "id",
        "actor_person_id",
        "operation",
        "subject_type",
        "subject_id",
        "reason",
        "attempted_at",
    }


def test_an_admin_reads_the_processing_attempts(harness: ApiHarness) -> None:
    make_task(harness.database)

    response = harness.call(
        "GET", "/admin/attempts", headers=_headers(harness, ADMIN_ROLL)
    )

    assert response.status == 200
    body = response.json()
    stages = [row["stage"] for row in body["attempts"]]
    assert "proposal_generation" in stages
    assert set(body["attempts"][0]) == {
        "id",
        "stage",
        "bucket_id",
        "model_id",
        "model_version",
        "config_version",
        "started_at",
        "finished_at",
        "outcome",
        "has_error",
    }


def test_config_is_redacted_and_never_leaks_a_value(tmp_path: Path) -> None:
    built = build_harness(
        tmp_path, config=api_config({"DISCORD_BOT_TOKEN": SECRET_VALUE})
    )
    seed_world(built.database)

    response = built.call(
        "GET", "/admin/config", headers=_headers(built, ADMIN_ROLL)
    )

    assert response.status == 200
    payload = response.json()["config"]
    assert payload["DISCORD_BOT_TOKEN"] == "<redacted>"
    assert set(payload.values()) == {"<redacted>"}
    assert SECRET_VALUE not in response.body.decode("utf-8")


def test_a_bad_admin_page_is_a_422(harness: ApiHarness) -> None:
    headers = _headers(harness, ADMIN_ROLL)
    for query_string in ("limit=0", "limit=-1", "limit=99999"):
        response = harness.call(
            "GET", f"/admin/denials?{query_string}", headers=headers
        )
        assert response.status == 422
        assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_the_evaluation_export_carries_a_rejected_proposal(
    tmp_path: Path,
) -> None:
    harness = _eval_harness(tmp_path)
    proposal_id = make_proposal(
        harness.database,
        sender_person_id=3,
        assignees=(("Volunteer One", "RESOLVED", 4, "MENTION"),),
    )
    rejected = harness.call(
        "POST",
        f"/proposals/{proposal_id}/reject",
        headers=_headers(harness, AH_ROLL),
        json_body={"note": "Not needed"},
    )
    assert rejected.status == 200

    response = harness.call(
        "GET", "/admin/evaluation/export", headers=_headers(harness, ADMIN_ROLL)
    )

    assert response.status == 200
    proposals = response.json()["proposals"]
    exported = next(
        item for item in proposals if item["proposal_id"] == proposal_id
    )
    assert exported["review_state"] == "REJECTED"
    assert exported["decision"] == "REJECTED"
    assert set(exported) == {
        "proposal_id",
        "ptype",
        "review_state",
        "decision",
        "decided_by",
        "decided_at",
        "note",
        "revisions",
        "generated_final_delta",
    }


def test_evaluation_export_masks_personal_data_in_labels(
    tmp_path: Path,
) -> None:
    """FR-REV-08 / NFR-SEC-04: exported notes and deltas never carry raw PII."""
    harness = _eval_harness(tmp_path)
    phone = "+919876543210"
    email = "synthetic.person@example.com"
    roll = "B25CS1044"
    proposal_id = make_proposal(
        harness.database,
        sender_person_id=3,
        description=f"Call {phone}",
    )
    headers = _headers(harness, AH_ROLL)
    edited = harness.call(
        "POST",
        f"/proposals/{proposal_id}/edits",
        headers=headers,
        json_body={"expected_revision_number": 0, "description": f"Email {email}"},
    )
    assert edited.status == 200
    rejected = harness.call(
        "POST",
        f"/proposals/{proposal_id}/reject",
        headers=headers,
        json_body={"note": f"Reach {roll} at {phone}"},
    )
    assert rejected.status == 200

    response = harness.call(
        "GET", "/admin/evaluation/export", headers=_headers(harness, ADMIN_ROLL)
    )

    assert response.status == 200
    exported = next(
        item for item in response.json()["proposals"] if item["proposal_id"] == proposal_id
    )
    assert exported["note"] == "Reach [ROLL_NO] at [PHONE]"
    delta = {item["field"]: item for item in exported["generated_final_delta"]}
    assert delta["description"]["generated"] == "Call [PHONE]"
    assert delta["description"]["final"] == "Email [EMAIL]"
    raw = response.body.decode("utf-8")
    for secret in (phone, email, roll):
        assert secret not in raw


def test_identity_headers_never_grant_admin(harness: ApiHarness) -> None:
    token = harness.sign_in(VOLUNTEER_ROLL)
    response = harness.call(
        "GET",
        "/admin/denials",
        headers={
            "authorization": f"Bearer {token}",
            "x-person": "1",
            "x-role": "Admin",
        },
    )
    assert response.status == 403


def _insert_otp_delivery(
    harness: ApiHarness,
    roll_number: str,
    outcome: str,
    *,
    attempted_at: str = NOW,
) -> None:
    """Write one private OTP delivery attempt the way auth does (hash only)."""
    canonical = roll_number.strip().casefold()
    roll_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    connection = harness.app.state.connection_factory()
    try:
        with connection:
            connection.execute(
                "INSERT INTO auth_attempt (roll_number_hash, kind, attempted_at,"
                " succeeded, reason) VALUES (?, 'OTP_DELIVERY', ?, ?, ?)",
                (roll_hash, attempted_at, 1 if outcome == "SENT" else 0, outcome),
            )
    finally:
        connection.close()


@pytest.mark.parametrize("roll", [HEAD_ROLL, AH_ROLL, VOLUNTEER_ROLL])
def test_every_other_role_is_refused_the_otp_outcomes(
    harness: ApiHarness, roll: str
) -> None:
    response = harness.call(
        "GET", "/admin/otp-deliveries", headers=_headers(harness, roll)
    )

    assert response.status == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_an_admin_reads_sanitised_otp_outcomes_newest_first(
    harness: ApiHarness,
) -> None:
    headers = _headers(harness, ADMIN_ROLL)
    _insert_otp_delivery(harness, AH_ROLL, "DM_CLOSED")
    _insert_otp_delivery(harness, VOLUNTEER_ROLL, "SENT")
    _insert_otp_delivery(harness, "R-NOT-ON-ROSTER", "USER_NOT_FOUND")

    response = harness.call("GET", "/admin/otp-deliveries", headers=headers)

    assert response.status == 200
    deliveries = response.json()["deliveries"]
    assert [row["outcome"] for row in deliveries[:3]] == [
        "USER_NOT_FOUND",
        "SENT",
        "DM_CLOSED",
    ]
    assert deliveries[0]["person_id"] is None
    assert deliveries[1]["person_id"] == 4
    assert deliveries[2]["person_id"] == 3
    assert set(deliveries[0]) == {
        "id",
        "person_id",
        "outcome",
        "attempted_at",
    }
    assert "roll_number" not in response.body.decode("utf-8")
    assert VOLUNTEER_ROLL not in response.body.decode("utf-8")
    assert "code" not in response.body.decode("utf-8")


def test_the_admin_dashboard_counts_failed_otp_sends_in_the_last_24h(
    harness: ApiHarness,
) -> None:
    _insert_otp_delivery(harness, AH_ROLL, "DM_CLOSED")
    _insert_otp_delivery(harness, AH_ROLL, "RATE_LIMITED")
    _insert_otp_delivery(
        harness, AH_ROLL, "SENT", attempted_at="2026-11-13T09:00:00+00:00"
    )
    _insert_otp_delivery(
        harness, AH_ROLL, "TRANSPORT_ERROR", attempted_at="2026-11-01T09:00:00+00:00"
    )

    response = harness.call(
        "GET", "/dashboard/admin", headers=_headers(harness, ADMIN_ROLL)
    )

    assert response.status == 200
    body = response.json()
    assert body["otp"] == {"failed_last_24h": 2}
    assert body["messages"]["unknown_sender_last_24h"] >= 0

