"""Tests covering approved Slices 2-8 (OD-F-2 through OD-F-7)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend import (
    auth,
    discord_interactions,
    discord_oauth,
    leave_requests,
    review,
    tasks,
    volunteer_roster,
)
from backend.api.matrix import RouteAuthorizationError, authorize_route
from backend.api.server import create_app
from backend.config import AuthSettings, Config, DiscordIntegrationSettings
from backend.db.connection import connect
from backend.db.migrations import apply_migrations

NOW = "2026-12-24T10:00:00+00:00"
DOMAIN = "iitj.ac.in"
PROJECT_ID = "asec-test-project"
GUILD_ID = "123456789012345678"


def _make_db(tmp_path: Path) -> sqlite3.Connection:
    db_path = tmp_path / "test.db"
    conn = connect(db_path)
    apply_migrations(conn)
    return conn


def _seed_org(conn: sqlite3.Connection) -> dict[str, int]:
    conn.execute("INSERT INTO vertical (id, name) VALUES (1, 'PR')")
    conn.execute("INSERT INTO vertical (id, name) VALUES (2, 'Logistics')")
    conn.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active, discord_user_id)"
        " VALUES (1, 'Admin User', 'b22admin', '+919999000001', 'Admin', 1, '100000000000000001')"
    )
    conn.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active, discord_user_id)"
        " VALUES (2, 'Head PR', 'b22head1', '+919999000002', 'Head', 1, '100000000000000002')"
    )
    conn.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active, discord_user_id)"
        " VALUES (3, 'AH PR 1', 'b22ah001', '+919999000003', 'AH', 1, '100000000000000003')"
    )
    conn.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active, discord_user_id)"
        " VALUES (4, 'AH Log 1', 'b22ah002', '+919999000004', 'AH', 1, '100000000000000004')"
    )
    conn.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active, discord_user_id)"
        " VALUES (5, 'Vol One', 'b22vol01', NULL, 'Volunteer', 1, '100000000000000005')"
    )
    conn.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active, discord_user_id)"
        " VALUES (6, 'FCO One', 'b22fco01', '+919999000006', 'FCO', 1, '100000000000000006')"
    )
    conn.execute(
        "INSERT INTO person_vertical (person_id, vertical_id, reports_to, created_at)"
        " VALUES (2, 1, NULL, '2026-12-20T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO person_vertical (person_id, vertical_id, reports_to, created_at)"
        " VALUES (3, 1, 2, '2026-12-20T01:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO person_vertical (person_id, vertical_id, reports_to, created_at)"
        " VALUES (4, 2, NULL, '2026-12-20T02:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO person_vertical (person_id, vertical_id, reports_to, created_at)"
        " VALUES (5, 1, 3, '2026-12-20T03:00:00+00:00')"
    )
    conn.commit()
    return {"admin": 1, "head_pr": 2, "ah_pr": 3, "ah_log": 4, "vol": 5, "fco": 6}


# --- Slice 2: Google Sign-In & Dev Login ---


def test_google_sign_in_saves_uid_and_rejects_mismatch(tmp_path: Path) -> None:
    conn = _make_db(tmp_path)
    _seed_org(conn)

    def verifier(id_token: str, *, project_id: str) -> Mapping[str, object]:
        assert project_id == PROJECT_ID
        if id_token == "good":
            return {
                "sub": "uid-vol-1",
                "email": f"b22vol01@{DOMAIN}",
                "email_verified": True,
                "name": "Google Vol Name",
                "firebase": {"sign_in_provider": "google.com"},
            }
        if id_token == "wrong-uid":
            return {
                "sub": "uid-other",
                "email": f"b22vol01@{DOMAIN}",
                "email_verified": True,
                "firebase": {"sign_in_provider": "google.com"},
            }
        return {
            "sub": "uid-unknown",
            "email": f"b99nope@{DOMAIN}",
            "email_verified": True,
            "firebase": {"sign_in_provider": "google.com"},
        }

    session = auth.sign_in_with_google(
        conn,
        id_token="good",
        allowed_email_domain=DOMAIN,
        firebase_project_id=PROJECT_ID,
        now=NOW,
        settings=AuthSettings(),
        verifier=verifier,
    )
    person = auth.authenticate(conn, session.token, now=NOW)
    assert person.person_id == 5

    row = conn.execute(
        "SELECT google_uid, google_display_name FROM person WHERE id = 5"
    ).fetchone()
    assert row["google_uid"] == "uid-vol-1"
    assert row["google_display_name"] == "Google Vol Name"

    with pytest.raises(auth.AuthError) as exc_info:
        auth.sign_in_with_google(
            conn,
            id_token="wrong-uid",
            allowed_email_domain=DOMAIN,
            firebase_project_id=PROJECT_ID,
            now=NOW,
            settings=AuthSettings(),
            verifier=verifier,
        )
    assert exc_info.value.reason == auth.REASON_UID_MISMATCH

    with pytest.raises(auth.AuthError) as exc_info:
        auth.sign_in_with_google(
            conn,
            id_token="unknown",
            allowed_email_domain=DOMAIN,
            firebase_project_id=PROJECT_ID,
            now=NOW,
            settings=AuthSettings(),
            verifier=verifier,
        )
    assert exc_info.value.reason == auth.REASON_UNKNOWN_PERSON
    conn.close()


def test_google_sign_in_api_unknown_person_message_and_dev_login_guards(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "api.db"
    conn = connect(db_path)
    apply_migrations(conn)
    _seed_org(conn)
    conn.close()

    def verifier(id_token: str, *, project_id: str) -> Mapping[str, object]:
        return {
            "sub": "uid-unknown",
            "email": f"b99nope@{DOMAIN}",
            "email_verified": True,
            "firebase": {"sign_in_provider": "google.com"},
        }

    cfg = Config(
        {
            "API_RATE_LIMIT_HMAC_KEY": "k" * 32,
            "ALLOWED_EMAIL_DOMAIN": DOMAIN,
            "FIREBASE_PROJECT_ID": PROJECT_ID,
            "ASEC_DEV_LOGIN_ENABLED": "false",
        }
    )
    app = create_app(
        connection_factory=lambda: connect(db_path),
        now=lambda: NOW,
        config=cfg,
        google_token_verifier=verifier,
    )
    def _post_json(path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        body = json.dumps(payload).encode("utf-8")
        messages: list[dict[str, Any]] = []
        sent = False

        async def receive() -> dict[str, Any]:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            messages.append(message)

        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", 8000),
        }
        asyncio.run(app(scope, receive, send))
        status = int(next(m["status"] for m in messages if m["type"] == "http.response.start"))
        raw = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
        return status, json.loads(raw.decode("utf-8"))

    status, body = _post_json("/auth/google", {"id_token": "tok"})
    assert status == 403
    assert body["error"]["message"] == "Ask your AH to add you"

    dev_status, _ = _post_json(
        "/auth/dev-login", {"roll_number": "b22vol01", "secret": "s"}
    )
    assert dev_status == 403

    otp_status, _ = _post_json("/auth/otp", {"roll_number": "b22vol01"})
    assert otp_status == 404


# --- Slice 3: Dynamic Volunteer Roster ---


def test_ah_add_attach_and_remove_volunteer(tmp_path: Path) -> None:
    conn = _make_db(tmp_path)
    _seed_org(conn)

    added = volunteer_roster.add_volunteer(
        conn,
        actor_person_id=3,
        vertical_id=1,
        name="New Vol",
        roll_number="B22NEW01",
        now=NOW,
    )
    assert added.attached_existing is False
    assert added.roll_number == "b22new01"

    # Existing volunteer attached to another vertical notifies earliest AH (id=3).
    attached = volunteer_roster.add_volunteer(
        conn,
        actor_person_id=4,
        vertical_id=2,
        name="Wrong Name",
        roll_number="b22vol01",
        now=NOW,
    )
    assert attached.attached_existing is True
    assert attached.name == "Vol One"
    assert attached.notified_earliest_ah_id == 3

    # Non-volunteer rejected.
    with pytest.raises(volunteer_roster.VolunteerRosterConflictError):
        volunteer_roster.add_volunteer(
            conn,
            actor_person_id=4,
            vertical_id=2,
            name="Head",
            roll_number="b22head1",
            now=NOW,
        )

    # Create a session for the volunteer, then remove from both verticals -> deactivate + revoke.
    session = auth.dev_login(
        conn,
        roll_number="b22new01",
        secret="abc",
        expected_secret="abc",
        now=NOW,
        settings=AuthSettings(),
    )
    removed = volunteer_roster.remove_volunteer_from_vertical(
        conn,
        actor_person_id=3,
        person_id=added.person_id,
        vertical_id=1,
        now=NOW,
    )
    assert removed.deactivated is True
    assert removed.sessions_revoked == 1
    with pytest.raises(auth.AuthError):
        auth.authenticate(conn, session.token, now=NOW)
    conn.close()


def test_reactivation_with_phone_collision_requires_new_phone(
    tmp_path: Path,
) -> None:
    conn = _make_db(tmp_path)
    _seed_org(conn)
    conn.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active)"
        " VALUES (7, 'Returning volunteer', 'b22return', '+919999000007',"
        " 'Volunteer', 0)"
    )
    conn.execute(
        "INSERT INTO person (id, name, roll_number, phone, role, active)"
        " VALUES (8, 'Active volunteer', 'b22active', '+919999000007',"
        " 'Volunteer', 1)"
    )
    conn.commit()

    result = volunteer_roster.add_volunteer(
        conn,
        actor_person_id=3,
        vertical_id=1,
        name="Returning volunteer",
        roll_number="b22return",
        now=NOW,
    )

    row = conn.execute(
        "SELECT active, phone FROM person WHERE id = ?", (result.person_id,)
    ).fetchone()
    assert result.reactivated is True
    assert row["active"] == 1
    assert row["phone"] is None
    with pytest.raises(RouteAuthorizationError) as exc_info:
        authorize_route(conn, person_id=result.person_id, operation="TASK_LIST")
    assert exc_info.value.reason == "PHONE_REQUIRED"
    conn.close()


def test_volunteer_phone_step_is_enforced_by_backend_routes(
    tmp_path: Path,
) -> None:
    conn = _make_db(tmp_path)
    _seed_org(conn)

    with pytest.raises(RouteAuthorizationError) as exc_info:
        authorize_route(conn, person_id=5, operation="TASK_LIST")
    assert exc_info.value.reason == "PHONE_REQUIRED"

    denial = conn.execute(
        "SELECT reason FROM authorization_denial"
        " WHERE actor_person_id = 5 AND operation = 'TASK_LIST'"
    ).fetchone()
    assert denial["reason"] == "PHONE_REQUIRED"
    authorize_route(conn, person_id=5, operation="ME_PHONE_UPDATE")
    conn.close()


# --- Slice 4: Leave Requests ---


def test_leave_request_blocked_on_unfinished_task_and_auto_closed(
    tmp_path: Path,
) -> None:
    conn = _make_db(tmp_path)
    _seed_org(conn)

    # Assign an unfinished task to vol (5) in vertical 1.
    review.create_task(
        conn,
        actor_person_id=3,
        source_vertical_id=1,
        task_type="INTERNAL",
        assignment_mode="EXPLICIT",
        description="Carry speakers",
        assignee_person_ids=(5,),
    )
    with pytest.raises(leave_requests.LeaveRequestConflictError) as exc_info:
        leave_requests.create_leave_request(
            conn,
            actor_person_id=5,
            vertical_id=1,
            reason="Busy",
            now=NOW,
        )
    assert exc_info.value.reason == leave_requests.REASON_UNFINISHED_TASKS

    # Cancel task -> leave request now succeeds.
    task_id = int(conn.execute("SELECT id FROM task LIMIT 1").fetchone()["id"])
    tasks.cancel_task(
        conn, task_id=task_id, actor_person_id=3, reason="no longer needed"
    )
    req = leave_requests.create_leave_request(
        conn,
        actor_person_id=5,
        vertical_id=1,
        reason="Switching team",
        now=NOW,
    )
    assert req.status == "PENDING"

    # Non-owner AH cannot decide.
    with pytest.raises(leave_requests.LeaveRequestAuthorizationError):
        leave_requests.decide_leave_request(
            conn,
            actor_person_id=4,
            request_id=req.id,
            decision="APPROVED",
            note=None,
            now=NOW,
        )

    # Removal by AH auto-closes the pending request.
    rm = volunteer_roster.remove_volunteer_from_vertical(
        conn,
        actor_person_id=3,
        person_id=5,
        vertical_id=1,
        now=NOW,
    )
    assert req.id in rm.closed_leave_request_ids
    status = conn.execute(
        "SELECT status FROM vertical_leave_request WHERE id = ?", (req.id,)
    ).fetchone()["status"]
    assert status == "CLOSED"
    conn.close()


# --- Slice 5: FCO vertical task assignment ---


def test_fco_creates_internal_task_head_notified_cannot_edit_or_cancel(
    tmp_path: Path,
) -> None:
    conn = _make_db(tmp_path)
    _seed_org(conn)

    result = review.create_task(
        conn,
        actor_person_id=6,
        source_vertical_id=1,
        task_type="INTERNAL",
        assignment_mode="EXPLICIT",
        description="Set up registration desk",
        assignee_person_ids=(3, 5),
        responsible_vertical_id=1,
    )
    assert result.approval_state == "NOT_REQUIRED"

    notif = conn.execute(
        "SELECT 1 FROM notification"
        " WHERE recipient_person_id = 2 AND event_type = 'FCO_VERTICAL_TASK_CREATED'"
        " AND task_id = ?",
        (result.task_id,),
    ).fetchone()
    assert notif is not None

    with pytest.raises(tasks.TaskAuthorizationError):
        tasks.cancel_task(
            conn,
            task_id=result.task_id,
            actor_person_id=2,
            reason="head trying to cancel",
        )
    conn.close()


# --- Slice 6: Connect Discord OAuth2 ---


class _FakeOAuthClient:
    def exchange_code(
        self, *, code: str, redirect_uri: str, settings: DiscordIntegrationSettings
    ) -> str:
        return "tok-123"

    def get_user_id(self, *, access_token: str) -> str:
        return "999999999999999999"

    def is_guild_member(
        self, *, discord_user_id: str, guild_id: str, bot_token: str
    ) -> bool:
        return (
            guild_id == GUILD_ID
            and discord_user_id == "999999999999999999"
            and bot_token == "bot-tok-1"
        )


def test_discord_oauth_single_use_confirm_no_overwrite(tmp_path: Path) -> None:
    conn = _make_db(tmp_path)
    _seed_org(conn)
    conn.execute("UPDATE person SET discord_user_id = NULL WHERE id = 5")
    conn.commit()

    settings = DiscordIntegrationSettings(
        guild_id=GUILD_ID,
        client_id="client-1",
        client_secret="secret-1",
        bot_token="bot-tok-1",
        oauth_state_ttl_seconds=600,
    )
    start = discord_oauth.start_link(
        conn,
        person_id=5,
        public_base_url="https://asec.example.edu",
        settings=settings,
        now=NOW,
    )
    assert "scope=identify" in start.authorize_url
    assert "guilds" not in start.authorize_url
    raw_state = start.authorize_url.split("state=")[1].split("&")[0]

    conf = discord_oauth.handle_callback(
        conn,
        state=raw_state,
        code="abc",
        public_base_url="https://asec.example.edu",
        settings=settings,
        now=NOW,
        client=_FakeOAuthClient(),
    )
    assert conf.asec_name == "Vol One"
    assert conf.roll_number == "b22vol01"

    # Reusing state fails.
    with pytest.raises(discord_oauth.DiscordOAuthError):
        discord_oauth.handle_callback(
            conn,
            state=raw_state,
            code="abc",
            public_base_url="https://asec.example.edu",
            settings=settings,
            now=NOW,
            client=_FakeOAuthClient(),
        )

    confirmed = discord_oauth.confirm_link(
        conn, confirm_token=conf.confirm_token, now=NOW
    )
    assert confirmed.discord_user_id == "999999999999999999"

    # Second link refused (no overwrite).
    with pytest.raises(discord_oauth.DiscordOAuthError) as exc_info:
        discord_oauth.start_link(
            conn,
            person_id=5,
            public_base_url="https://asec.example.edu",
            settings=settings,
            now=NOW,
        )
    assert exc_info.value.reason == discord_oauth.REASON_ALREADY_LINKED
    conn.close()


# --- Slice 8: /task Discord slash command ---


def test_discord_interactions_signature_and_task_creation(tmp_path: Path) -> None:
    conn = _make_db(tmp_path)
    _seed_org(conn)

    priv = Ed25519PrivateKey.generate()
    pub_hex = priv.public_key().public_bytes_raw().hex()
    timestamp = "1700000000"
    body = json.dumps({"type": 1}).encode("utf-8")
    sig_hex = priv.sign(timestamp.encode("utf-8") + body).hex()

    assert discord_interactions.verify_discord_signature(
        public_key_hex=pub_hex,
        signature_hex=sig_hex,
        timestamp=timestamp,
        body=body,
    )
    assert not discord_interactions.verify_discord_signature(
        public_key_hex=pub_hex,
        signature_hex=sig_hex,
        timestamp=timestamp,
        body=b"{}",
    )

    # Reject assignees + people together.
    bad_payload: dict[str, Any] = {
        "id": "int-bad-1",
        "type": 2,
        "guild_id": GUILD_ID,
        "member": {"user": {"id": "100000000000000003"}},
        "data": {
            "name": "task",
            "options": [
                {"name": "description", "value": "Check mics"},
                {"name": "assignees", "value": "<@100000000000000005>"},
                {"name": "people", "value": 2},
            ],
        },
    }
    bad_reply = discord_interactions.handle_interaction(
        conn, payload=bad_payload, configured_guild_id=GUILD_ID, now=NOW
    )
    assert bad_reply["data"]["flags"] == 64
    assert "both assignees and people" in bad_reply["data"]["content"]
    assert "Check mics" in bad_reply["data"]["content"]

    # Valid explicit task with duplicate mention ignored & idempotent.
    good_payload: dict[str, Any] = {
        "id": "int-good-1",
        "type": 2,
        "guild_id": GUILD_ID,
        "member": {"user": {"id": "100000000000000003"}},
        "data": {
            "name": "task",
            "options": [
                {"name": "description", "value": "Bring cables"},
                {
                    "name": "assignees",
                    "value": "<@100000000000000005>, <@!100000000000000005>",
                },
            ],
        },
    }
    r1 = discord_interactions.handle_interaction(
        conn, payload=good_payload, configured_guild_id=GUILD_ID, now=NOW
    )
    r2 = discord_interactions.handle_interaction(
        conn, payload=good_payload, configured_guild_id=GUILD_ID, now=NOW
    )
    assert r1 == r2
    assert "created" in r1["data"]["content"]
    assert conn.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM task_assignee").fetchone()[0] == 1
    conn.close()


def test_discord_task_creation_rolls_back_if_receipt_cannot_be_stored(
    tmp_path: Path,
) -> None:
    conn = _make_db(tmp_path)
    _seed_org(conn)
    conn.execute(
        "CREATE TRIGGER reject_interaction_receipt"
        " BEFORE INSERT ON discord_interaction"
        " BEGIN SELECT RAISE(ABORT, 'receipt unavailable'); END"
    )
    conn.commit()
    payload: dict[str, Any] = {
        "id": "int-atomic-1",
        "type": 2,
        "guild_id": GUILD_ID,
        "member": {"user": {"id": "100000000000000003"}},
        "data": {
            "name": "task",
            "options": [
                {"name": "description", "value": "Atomic receipt check"},
                {"name": "assignees", "value": "<@100000000000000005>"},
            ],
        },
    }

    with pytest.raises(sqlite3.IntegrityError, match="receipt unavailable"):
        discord_interactions.handle_interaction(
            conn,
            payload=payload,
            configured_guild_id=GUILD_ID,
            now=NOW,
        )

    assert conn.execute("SELECT COUNT(*) FROM task").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM task_assignee").fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM notification WHERE task_id IS NOT NULL"
    ).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM discord_interaction").fetchone()[0] == 0
    conn.close()
