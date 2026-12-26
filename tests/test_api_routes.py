"""The authenticated API routes: sign-in, session use and sign-out.

Covers FR-ROS-03 (verified Google sign-in), FR-AUT-01 (the service authorizes),
FR-AUT-05 (current role and verticals from the roster on every request) and
FR-AUT-07 (deactivation ends the session on the next request).

Every identity and token claim here is synthetic.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from backend.notification_delivery import RecordingOtpSender  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    NO_DISCORD_ROLL,
    UNKNOWN_ROLL,
    VOLUNTEER_ROLL,
    ApiHarness,
    Clock,
    build_app,
    build_harness,
    call,
    google_id_token_for,
    seed_database,
)

BASE = "/auth"


@pytest.fixture()
def harness(tmp_path: Path) -> ApiHarness:
    return build_harness(tmp_path)


def _attempts(database: Path, kind: str) -> list[str]:
    connection = sqlite3.connect(database)
    try:
        rows = connection.execute(
            "SELECT reason FROM auth_attempt WHERE kind = ? ORDER BY id", (kind,)
        ).fetchall()
        return [str(row[0]) for row in rows]
    finally:
        connection.close()


def _schema_routes(app: Any) -> dict[str, tuple[str, ...]]:
    """The route table as the app itself describes it (no private internals)."""
    schema = app.openapi()
    return {
        str(path): tuple(sorted(str(name) for name in operations))
        for path, operations in schema.get("paths", {}).items()
    }


def test_route_table_is_exactly_the_classified_routes(
    harness: ApiHarness,
) -> None:
    """No docs, no OpenAPI, no debug route: every path has a matrix row."""
    schema = _schema_routes(harness.app)
    assert {
        "/admin/attempts": ("get",),
        "/admin/backlog": ("get",),
        "/admin/config": ("get",),
        "/admin/denials": ("get",),
        "/admin/evaluation/export": ("get",),
        "/admin/otp-deliveries": ("get",),
        "/admin/system": ("get",),
        "/admin/system/pause": ("post",),
        "/admin/system/resume": ("post",),
        "/approvals": ("get",),
        "/approvals/{request_id}": ("get",),
        "/approvals/{request_id}/decision": ("post",),
        "/approvals/{request_id}/override": ("post",),
        f"{BASE}/dev-login": ("post",),
        f"{BASE}/discord/callback": ("get",),
        f"{BASE}/discord/confirm": ("post",),
        f"{BASE}/discord/start": ("get",),
        f"{BASE}/google": ("post",),
        f"{BASE}/logout": ("post",),
        "/coordination/escalations": ("get", "post"),
        "/coordination/escalations/{escalation_id}": ("get",),
        "/coordination/escalations/{escalation_id}/actions": ("post",),
        "/coordination/escalations/{escalation_id}/status": ("post",),
        "/coordination/nudges": ("post",),
        "/coordination/tasks/{task_id}": ("get",),
        "/coordination/tracking": ("get",),
        "/dashboard/admin": ("get",),
        "/dashboard/ah": ("get",),
        "/dashboard/head": ("get",),
        "/dashboard/volunteer": ("get",),
        "/discord/interactions": ("post",),
        "/festival-announcements": ("post",),
        "/festival-announcements/feed": ("get",),
        "/festival-announcements/sent": ("get",),
        "/festival-tasks": ("post",),
        "/festival-tasks/assigned-by-me": ("get",),
        "/festival-tasks/assigned-to-me": ("get",),
        "/festival-tasks/assignees": ("get",),
        "/festival-tasks/{task_id}/cancel": ("post",),
        "/festival-tasks/{task_id}/status": ("post",),
        "/festival/heads": ("get",),
        "/festival/overview": ("get",),
        "/healthz": ("get",),
        "/leave-requests": ("get", "post"),
        "/leave-requests/{request_id}/decision": ("post",),
        "/me": ("get",),
        "/me/consent": ("get", "post"),
        "/me/manager": ("get",),
        "/me/phone": ("post",),
        "/notifications": ("get",),
        "/notifications/{notification_id}/read": ("post",),
        "/privacy-notice": ("get",),
        "/proposals/{proposal_id}": ("get",),
        "/proposals/{proposal_id}/accept": ("post",),
        "/proposals/{proposal_id}/edits": ("post",),
        "/proposals/{proposal_id}/reject": ("post",),
        "/push-endpoints": ("post",),
        "/push-endpoints/{endpoint_id}": ("delete",),
        "/readyz": ("get",),
        "/tasks": ("get", "post"),
        "/tasks/{task_id}": ("get", "patch"),
        "/tasks/{task_id}/agreement": ("post",),
        "/tasks/{task_id}/cancel": ("post",),
        "/tasks/{task_id}/claims": ("post",),
        "/tasks/{task_id}/decline": ("post",),
        "/tasks/{task_id}/delegations": ("get", "post"),
        "/tasks/{task_id}/delegations/candidates": ("get",),
        "/tasks/{task_id}/history": ("get",),
        "/delegations": ("get",),
        "/delegations/{delegation_id}": ("get",),
        "/delegations/{delegation_id}/agreement": ("post",),
        "/delegations/{delegation_id}/status": ("post",),
        "/delegations/{delegation_id}/cancel": ("post",),
        "/delegations/{delegation_id}/reassign": ("post",),
        "/tasks/{task_id}/reassign": ("post",),
        "/tasks/{task_id}/status": ("post",),
        "/team": ("get",),
        "/team/volunteers": ("post",),
        "/team/volunteers/{person_id}": ("delete",),
        "/team/{person_id}/members": ("get",),
        "/team/{person_id}/tasks": ("get",),
        "/verticals": ("get",),
        "/verticals/{vertical_id}/ah-contacts": ("get",),
        "/verticals/{vertical_id}/ahs": ("get",),
        "/verticals/{vertical_id}/heads": ("get",),
        "/verticals/{vertical_id}/members": ("get",),
        "/verticals/{vertical_id}/volunteers": ("get",),
    } == schema


def test_docs_redoc_and_openapi_are_not_served(harness: ApiHarness) -> None:
    """No unclassified route exists, including the framework's own pages."""
    for path in ("/docs", "/redoc", "/openapi.json"):
        response = harness.call("GET", path)
        assert response.status == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"


def test_healthz_is_public_and_never_touches_the_database(
    tmp_path: Path,
) -> None:
    """Liveness stays green even when no connection can be opened."""
    database = tmp_path / "api.db"
    seed_database(database)

    def refuse() -> sqlite3.Connection:
        raise AssertionError("healthz must not open a connection")

    app = build_app(
        database,
        clock=Clock(),
        sender=RecordingOtpSender(),
        connection_factory=refuse,
    )
    response = call(app, "GET", "/healthz")
    assert response.status == 200
    assert response.json() == {"status": "ok"}
    assert response.header("x-request-id")


def test_google_sign_in_issues_a_session_and_uses_the_current_roster(
    harness: ApiHarness,
) -> None:
    response = harness.google_sign_in(VOLUNTEER_ROLL)

    assert response.status == 200
    payload = response.json()
    assert set(payload) == {"token", "expires_at", "person"}
    assert payload["expires_at"] == "2026-11-20T09:00:00+00:00"
    assert payload["person"] == {
        "id": 4,
        "role": "Volunteer",
        "vertical_ids": [1],
    }
    token = str(payload["token"])
    me = harness.me(token)
    assert me.status == 200
    assert me.json()["person"] == {
        **payload["person"],
        "name": "Volunteer One",
        "phone": "ph-4",
        "discord_linked": True,
    }


def test_google_sign_in_does_not_require_a_discord_id(harness: ApiHarness) -> None:
    response = harness.google_sign_in(NO_DISCORD_ROLL)

    assert response.status == 200
    assert response.json()["person"]["id"] == 6
    assert harness.sender.sent == ()


def test_unknown_google_identity_gets_the_approved_add_volunteer_message(
    harness: ApiHarness,
) -> None:
    response = harness.google_sign_in(UNKNOWN_ROLL)

    assert response.status == 403
    assert response.json()["error"]["code"] == "UNKNOWN_PERSON"
    assert response.json()["error"]["message"] == "Ask your AH to add you"
    assert "token" not in response.json()
    assert _attempts(harness.database, "GOOGLE_SIGN_IN") == ["UNKNOWN_PERSON"]


def test_legacy_otp_routes_are_removed(harness: ApiHarness) -> None:
    for path in (f"{BASE}/otp", f"{BASE}/verify"):
        response = harness.call("POST", path, json_body={})
        assert response.status == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"


def test_issued_token_is_stored_hashed_only(harness: ApiHarness) -> None:
    """The database holds a SHA-256 of the token, never the token itself."""
    token = harness.sign_in()
    connection = sqlite3.connect(harness.database)
    try:
        rows = connection.execute("SELECT token_hash FROM auth_session").fetchall()
    finally:
        connection.close()
    hashes = [str(row[0]) for row in rows]
    assert hashes == [hashlib.sha256(token.encode()).hexdigest()]
    assert token not in hashes


def test_me_returns_the_current_role_and_verticals(harness: ApiHarness) -> None:
    """FR-AUT-05: the roster is read again, not cached in the session."""
    token = harness.sign_in()
    connection = sqlite3.connect(harness.database)
    try:
        # OD-F-1: a role change must not leave an invalid manager edge; AH may
        # hold two verticals, so this also proves verticals are read afresh.
        connection.execute("DELETE FROM person_vertical WHERE person_id = 4")
        connection.execute("UPDATE person SET role = 'AH' WHERE id = 4")
        connection.execute(
            "INSERT INTO person_vertical (person_id, vertical_id) VALUES (4, 1)"
        )
        connection.execute(
            "INSERT INTO person_vertical (person_id, vertical_id) VALUES (4, 2)"
        )
        connection.commit()
    finally:
        connection.close()

    response = harness.me(token)
    assert response.status == 200
    assert response.json() == {
        "person": {
            "id": 4,
            "name": "Volunteer One",
            "role": "AH",
            "vertical_ids": [1, 2],
            "phone": "ph-4",
            "discord_linked": True,
        }
    }


def test_deactivation_ends_an_existing_session(harness: ApiHarness) -> None:
    """FR-AUT-07: a still-valid token for an inactive person is a 401."""
    token = harness.sign_in()
    assert harness.me(token).status == 200
    connection = sqlite3.connect(harness.database)
    try:
        connection.execute("UPDATE person SET active = 0 WHERE id = 4")
        connection.commit()
    finally:
        connection.close()
    response = harness.me(token)
    assert response.status == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_logout_revokes_the_session_and_a_second_logout_is_a_401(
    harness: ApiHarness,
) -> None:
    """Logout is 204 with no body; the token stops working immediately."""
    token = harness.sign_in()
    response = harness.logout(token)
    assert response.status == 204
    assert response.body == b""
    assert harness.me(token).status == 401
    assert harness.logout(token).status == 401


def test_an_expired_session_is_rejected(harness: ApiHarness) -> None:
    """The 7-day session lifetime is policy, so the clock moves again."""
    token = harness.sign_in()
    harness.clock.advance(7 * 24 * 60 * 60 + 1)
    assert harness.me(token).status == 401


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        "Basic abc",
        "Bearer one two",
        "Token abc",
    ],
)
def test_malformed_authorization_headers_are_a_401(
    harness: ApiHarness, header: str | None
) -> None:
    """Only exactly ``Bearer <token>`` is accepted; nothing is echoed."""
    headers = {} if header is None else {"authorization": header}
    response = harness.call("GET", "/me", headers=headers)
    assert response.status == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_google_id_token_never_appears_in_any_response(
    harness: ApiHarness,
) -> None:
    """The ID token is input only; a rejected identity receives no session."""
    id_token = google_id_token_for(VOLUNTEER_ROLL)
    accepted = harness.call(
        "POST", f"{BASE}/google", json_body={"id_token": id_token}
    )
    assert accepted.status == 200
    unknown = harness.google_sign_in(UNKNOWN_ROLL)
    assert unknown.status == 403
    session_token = str(accepted.json()["token"])
    responses = [
        accepted,
        unknown,
    ]
    for response in responses:
        assert id_token.encode() not in response.body
    assert "token" not in unknown.json()
    assert session_token.encode() not in unknown.body


def test_google_identity_or_roll_number_reaches_no_attempt_ledger(
    harness: ApiHarness,
) -> None:
    """The ledger keeps only a keyed roll hash, never IDs or token material."""
    id_token = google_id_token_for(VOLUNTEER_ROLL)
    assert harness.google_sign_in(VOLUNTEER_ROLL).status == 200
    connection = sqlite3.connect(harness.database)
    try:
        dump = "\n".join(
            str(value)
            for row in connection.execute("SELECT * FROM auth_attempt").fetchall()
            for value in row
        )
    finally:
        connection.close()
    assert id_token not in dump
    assert VOLUNTEER_ROLL not in dump


def test_a_request_is_logged_with_metadata_but_never_the_token(
    harness: ApiHarness, caplog: pytest.LogCaptureFixture
) -> None:
    """One access line: method, path, status, request id, actor, latency."""
    token = harness.sign_in()
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="asec.api"):
        response = harness.me(token)

    assert response.status == 200
    text = caplog.text
    assert "method=GET path=/me status=200" in text
    assert "request_id=" in text
    assert "actor=4" in text
    assert "duration_ms=" in text
    assert token not in text


def test_a_refused_request_logs_no_actor_and_no_token(
    harness: ApiHarness, caplog: pytest.LogCaptureFixture
) -> None:
    """An unauthenticated call logs ``actor=-`` and nothing from the header."""
    presented = "not-a-real-token-0000"
    with caplog.at_level(logging.INFO, logger="asec.api"):
        response = harness.call(
            "GET", "/me", headers={"authorization": f"Bearer {presented}"}
        )

    assert response.status == 401
    assert "status=401" in caplog.text
    assert "actor=-" in caplog.text
    assert presented not in caplog.text
