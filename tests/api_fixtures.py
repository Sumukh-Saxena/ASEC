"""Shared stdlib ASGI caller and synthetic API harness.

There is no ``httpx``: the app is driven by handing it a plain ASGI scope and
collecting the ``http.response.start`` / ``http.response.body`` messages, which
is all the framework's own test client does at the bottom. The one real-socket
check lives in ``tests/test_api_server_smoke.py`` and uses uvicorn plus
``urllib``.

Every identity, Firebase token claim and login secret here is synthetic.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from backend.api import create_app
from backend.auth import GoogleTokenVerifier
from backend.config import Config
from backend.db.connection import connect, transaction
from backend.db.migrations import apply_migrations
from backend.notification_delivery import RecordingOtpSender

#: One fixed instant; tests move it explicitly and nothing sleeps.
NOW = "2026-11-13T09:00:00+00:00"

ADMIN_ROLL = "R-ADMIN"
HEAD_ROLL = "R-HEAD"
AH_ROLL = "R-AH"
VOLUNTEER_ROLL = "R-VOL"
VOLUNTEER2_ROLL = "R-VOL2"
INACTIVE_ROLL = "R-INACTIVE"
NO_DISCORD_ROLL = "R-NODIS"
UNKNOWN_ROLL = "R-NOBODY"

VOLUNTEER_DISCORD = "100000000000000004"
TEST_API_RATE_LIMIT_HMAC_KEY = "synthetic-api-test-hmac-key-never-for-production-123456"

#: The second vertical's people, added by :func:`seed_team` on top of the
#: fixed roster (W5/W6 tests only; ``seed_database`` is unchanged).
HEAD2_ROLL = "R-HEAD2"
AH2_ROLL = "R-AH2"
VOL3_ROLL = "R-VOL3"
VOL4_ROLL = "R-VOL4"

#: A roll number that never exists in the fixture roster.
NOBODY = UNKNOWN_ROLL


@dataclass(frozen=True)
class ApiResponse:
    """One collected ASGI response, plus any exception raised after it."""

    status: int
    headers: tuple[tuple[str, str], ...] = ()
    body: bytes = b""
    raised: BaseException | None = None

    def header(self, name: str) -> str | None:
        """Return the first header value with this name, case-insensitively."""
        lowered = name.lower()
        for key, value in self.headers:
            if key.lower() == lowered:
                return value
        return None

    def json(self) -> Any:
        """Decode the body as JSON; the caller asserted the status first."""
        return json.loads(self.body.decode("utf-8"))


@dataclass
class Clock:
    """The injected clock: one value, moved by the test when it means to."""

    value: str = NOW

    def __call__(self) -> str:
        return self.value

    def advance(self, seconds: float) -> None:
        instant = datetime.fromisoformat(self.value)
        self.value = (instant + timedelta(seconds=seconds)).astimezone(UTC).isoformat()


def call(
    app: Any,
    method: str,
    path: str,
    *,
    headers: Mapping[str, str] | None = None,
    json_body: Any = None,
    body: bytes | None = None,
    query: str = "",
    content_length: int | None = None,
    omit_content_length: bool = False,
    client: tuple[str, int] = ("127.0.0.1", 54321),
) -> ApiResponse:
    """Drive one request through the ASGI app without a network socket."""
    if "?" in path:
        base, _, inline_query = path.partition("?")
        path = base
        if query == "":
            query = inline_query
    payload = body
    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
    raw: dict[str, str] = {"accept": "application/json"}
    if payload is not None:
        raw["content-type"] = "application/json"
    if headers is not None:
        raw.update({key.lower(): value for key, value in headers.items()})
    if content_length is not None:
        raw["content-length"] = str(content_length)
    elif payload is not None and not omit_content_length:
        raw["content-length"] = str(len(payload))

    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": query.encode("utf-8"),
        "root_path": "",
        "headers": [
            (key.encode("latin-1"), value.encode("latin-1"))
            for key, value in raw.items()
        ],
        "client": client,
        "server": ("testserver", 80),
    }
    return asyncio.run(_asgi_call(app, scope, b"" if payload is None else payload))


async def _asgi_call(
    app: Any, scope: dict[str, Any], payload: bytes
) -> ApiResponse:
    messages: list[dict[str, Any]] = []
    delivered = False

    async def receive() -> dict[str, Any]:
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    raised: BaseException | None = None
    try:
        await app(scope, receive, send)
    except BaseException as error:
        # ``ServerErrorMiddleware`` sends the handler's response and then
        # re-raises, so the response is collected and the error is kept for the
        # test that expects it.
        raised = error

    status = 0
    headers: list[tuple[str, str]] = []
    chunks: list[bytes] = []
    for message in messages:
        if message["type"] == "http.response.start":
            status = int(message["status"])
            headers = [
                (key.decode("latin-1"), value.decode("latin-1"))
                for key, value in message.get("headers", [])
            ]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    if status == 0 and raised is None:
        raise AssertionError("the ASGI app sent no response at all")
    return ApiResponse(
        status=status,
        headers=tuple(headers),
        body=b"".join(chunks),
        raised=raised,
    )


def seed_database(database: Path) -> None:
    """Create one migrated database with a small synthetic reporting tree."""
    connection = connect(database)
    try:
        apply_migrations(connection)
        connection.execute("INSERT INTO vertical (id, name) VALUES (1, 'Logistics')")
        connection.execute("INSERT INTO vertical (id, name) VALUES (2, 'Decor')")
        _add_person(
            connection, 1, "Admin One", "Admin", ADMIN_ROLL, "100000000000000001", 2
        )
        _add_person(
            connection, 2, "Head One", "Head", HEAD_ROLL, "100000000000000002", 1
        )
        _add_person(
            connection,
            3,
            "AH One",
            "AH",
            AH_ROLL,
            "100000000000000003",
            1,
            reports_to=2,
        )
        _add_person(
            connection,
            4,
            "Volunteer One",
            "Volunteer",
            VOLUNTEER_ROLL,
            VOLUNTEER_DISCORD,
            1,
            reports_to=3,
        )
        _add_person(
            connection,
            5,
            "Inactive One",
            "Volunteer",
            INACTIVE_ROLL,
            "100000000000000005",
            1,
            reports_to=3,
            active=0,
        )
        _add_person(
            connection, 6, "No Discord", "Volunteer", NO_DISCORD_ROLL, None, 1
        )
        _add_person(
            connection,
            7,
            "Volunteer Two",
            "Volunteer",
            VOLUNTEER2_ROLL,
            "100000000000000007",
            1,
            reports_to=3,
        )
    finally:
        connection.close()


def _add_person(
    connection: sqlite3.Connection,
    person_id: int,
    name: str,
    role: str,
    roll_number: str,
    discord_id: str | None,
    vertical_id: int,
    *,
    reports_to: int | None = None,
    active: int = 1,
) -> None:
    connection.execute(
        "INSERT INTO person"
        " (id, name, discord_user_id, phone, role, active, roll_number)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            person_id,
            name,
            discord_id,
            f"ph-{person_id}",
            role,
            active,
            roll_number,
        ),
    )
    connection.execute(
        "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
        " VALUES (?, ?, ?)",
        (person_id, vertical_id, reports_to),
    )


def add_person(
    database: Path,
    *,
    person_id: int,
    name: str,
    role: str,
    roll_number: str,
    discord_id: str | None,
    vertical_id: int,
    reports_to: int | None = None,
    active: int = 1,
    phone: str | None = None,
) -> None:
    """Add one extra roster person to an already-seeded fixture database.

    ``seed_database`` stays the small fixed roster the earlier tests rely on;
    the matrix and visibility tests need a second vertical's people without
    changing those existing counts. Values are synthetic.
    """
    connection = _connection(database)
    try:
        with transaction(connection):
            connection.execute(
                "INSERT INTO person"
                " (id, name, discord_user_id, phone, role, active,"
                " roll_number)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    person_id,
                    name,
                    discord_id,
                    f"ph-{person_id}" if phone is None else phone,
                    role,
                    active,
                    roll_number,
                ),
            )
            connection.execute(
                "INSERT INTO person_vertical (person_id, vertical_id, reports_to)"
                " VALUES (?, ?, ?)",
                (person_id, vertical_id, reports_to),
            )
    finally:
        connection.close()


def seed_team(database: Path) -> None:
    """Add a second vertical's Head and the AH/volunteer hierarchy below it.

    Ids 8-11, all synthetic: Head Two (vertical 2), AH Two (vertical 1, reports
    to Head One), Volunteer Three (vertical 2, reports to Head Two) and
    Volunteer Four (vertical 1, reports to AH Two). ``seed_database`` and
    therefore every earlier count stay untouched.
    """
    add_person(
        database,
        person_id=8,
        name="Head Two",
        role="Head",
        roll_number=HEAD2_ROLL,
        discord_id="100000000000000008",
        vertical_id=2,
    )
    add_person(
        database,
        person_id=9,
        name="AH Two",
        role="AH",
        roll_number=AH2_ROLL,
        discord_id="100000000000000009",
        vertical_id=1,
        reports_to=2,
    )
    add_person(
        database,
        person_id=10,
        name="Volunteer Three",
        role="Volunteer",
        roll_number=VOL3_ROLL,
        discord_id="100000000000000010",
        vertical_id=2,
        reports_to=None,
    )
    add_person(
        database,
        person_id=11,
        name="Volunteer Four",
        role="Volunteer",
        roll_number=VOL4_ROLL,
        discord_id="100000000000000011",
        vertical_id=1,
        reports_to=9,
    )


def build_app(
    database: Path,
    *,
    clock: Clock,
    sender: RecordingOtpSender,
    config: Config | None = None,
    connection_factory: Callable[[], sqlite3.Connection] | None = None,
    google_token_verifier: GoogleTokenVerifier | None = None,
) -> Any:
    """Build one app over ``database`` with synthetic auth dependencies."""
    factory = (
        connection_factory
        if connection_factory is not None
        else (lambda: connect(database))
    )
    return create_app(
        connection_factory=factory,
        now=clock,
        config=(
            api_config()
            if config is None
            else config
        ),
        otp_sender=sender,
        google_token_verifier=(
            _test_google_token_verifier
            if google_token_verifier is None
            else google_token_verifier
        ),
    )


TEST_DEV_LOGIN_SECRET = "test-dev-login-secret"
TEST_ALLOWED_EMAIL_DOMAIN = "asec.test"
TEST_FIREBASE_PROJECT_ID = "synthetic-asec-project"
TEST_GOOGLE_TOKEN_PREFIX = "synthetic-google:"


def google_id_token_for(roll_number: str) -> str:
    """Return a synthetic Firebase token label for one roster roll number."""
    return f"{TEST_GOOGLE_TOKEN_PREFIX}{roll_number}"


def _test_google_token_verifier(
    id_token: str, *, project_id: str
) -> Mapping[str, object]:
    """Translate synthetic token labels into verified Google claims."""
    if project_id != TEST_FIREBASE_PROJECT_ID:
        raise AssertionError("unexpected Firebase project in API test")
    if not id_token.startswith(TEST_GOOGLE_TOKEN_PREFIX):
        return {}
    roll_number = id_token[len(TEST_GOOGLE_TOKEN_PREFIX) :].strip().lower()
    email = f"{roll_number}@{TEST_ALLOWED_EMAIL_DOMAIN}"
    return {
        "sub": f"synthetic-uid:{roll_number}",
        "email": email,
        "email_verified": True,
        "name": f"Synthetic {roll_number}",
        "firebase": {"sign_in_provider": "google.com"},
    }


def api_config(values: Mapping[str, str] | None = None) -> Config:
    """Build synthetic API config with its required stable test HMAC key."""
    merged = {
        "API_RATE_LIMIT_HMAC_KEY": TEST_API_RATE_LIMIT_HMAC_KEY,
        "ASEC_DEV_LOGIN_ENABLED": "true",
        "ASEC_DEV_LOGIN_SECRET": TEST_DEV_LOGIN_SECRET,
        "ALLOWED_EMAIL_DOMAIN": TEST_ALLOWED_EMAIL_DOMAIN,
        "FIREBASE_PROJECT_ID": TEST_FIREBASE_PROJECT_ID,
    }
    if values is not None:
        merged.update(values)
    if merged.get("ASEC_PRODUCTION", "").strip().lower() in {"1", "true", "yes", "on"}:
        merged.pop("ASEC_DEV_LOGIN_ENABLED", None)
        merged.pop("ASEC_DEV_LOGIN_SECRET", None)
    return Config(merged)


@dataclass
class ApiHarness:
    """A migrated database, one app and the pieces a test needs to drive it."""

    app: Any
    clock: Clock
    sender: RecordingOtpSender
    database: Path

    def call(self, method: str, path: str, **kwargs: Any) -> ApiResponse:
        return call(self.app, method, path, **kwargs)

    def google_sign_in(
        self,
        roll_number: str = VOLUNTEER_ROLL,
        *,
        client: tuple[str, int] = ("127.0.0.1", 54321),
    ) -> ApiResponse:
        """Exchange synthetic Google identity claims for an ASEC session."""
        return self.call(
            "POST",
            "/auth/google",
            json_body={"id_token": google_id_token_for(roll_number)},
            client=client,
        )

    def sign_in(self, roll_number: str = VOLUNTEER_ROLL) -> str:
        """Sign in through the guarded local-only dev-login route."""
        response = self.call(
            "POST",
            "/auth/dev-login",
            json_body={
                "roll_number": roll_number,
                "secret": TEST_DEV_LOGIN_SECRET,
            },
            client=("127.0.0.1", 54321),
        )
        if response.status != 200:
            raise AssertionError(f"unexpected dev-login status {response.status}")
        return str(response.json()["token"])

    def me(self, token: str) -> ApiResponse:
        return self.call("GET", "/me", headers={"authorization": f"Bearer {token}"})

    def logout(self, token: str) -> ApiResponse:
        return self.call(
            "POST",
            "/auth/logout",
            headers={"authorization": f"Bearer {token}"},
        )


def build_harness(
    tmp_path: Path,
    *,
    sender: RecordingOtpSender | None = None,
    config: Config | None = None,
    database_name: str = "api.db",
) -> ApiHarness:
    """Seed a database and build the app over it."""
    database = tmp_path / database_name
    seed_database(database)
    clock = Clock()
    recording = RecordingOtpSender() if sender is None else sender
    app = build_app(database, clock=clock, sender=recording, config=config)
    return ApiHarness(app=app, clock=clock, sender=recording, database=database)


# --- business fixtures for the W3/W4 route tests --------------------------

#: Fixed instants for the synthetic task/proposal rows.
WORLD_AT = "2026-11-01T09:58:00+00:00"
GENERATED_AT = "2026-11-01T09:59:00+00:00"


def seed_world(database: Path) -> None:
    """Add the groups and buckets a proposal/task chain needs.

    ``seed_database`` stays the roster-only fixture the W2 tests rely on; this
    adds the processing rows on top without changing any existing row.
    """
    connection = connect(database)
    try:
        connection.execute(
            "INSERT INTO source_group (id, discord_channel_id, vertical_id)"
            " VALUES (1, 'chan-1', 1)"
        )
        connection.execute(
            "INSERT INTO source_group (id, discord_channel_id, vertical_id)"
            " VALUES (2, 'chan-2', 2)"
        )
        for bucket_id, group_id in ((1, 1), (2, 2)):
            connection.execute(
                "INSERT INTO bucket (id, group_id, start_event_timestamp,"
                " end_event_timestamp) VALUES (?, ?, ?, ?)",
                (bucket_id, group_id, WORLD_AT, WORLD_AT),
            )
    finally:
        connection.close()


def _connection(database: Path) -> sqlite3.Connection:
    return connect(database)


def make_proposal(
    database: Path,
    *,
    sender_person_id: int = 3,
    ptype: str = "TASK",
    description: str | None = "Arrange the generator",
    assignment_mode: str = "EXPLICIT",
    task_type: str = "INTERNAL",
    responsible_vertical_id: int | None = None,
    people_needed: int | None = None,
    people_needed_unlimited: int = 0,
    assignees: tuple[tuple[str, str, int | None, str | None], ...] = (),
) -> int:
    """Insert one primary message and its generated proposal; return its id."""
    connection = _connection(database)
    try:
        with connection:
            message_id = int(
                connection.execute(
                    "SELECT COALESCE(MAX(id), 0) + 1 AS n FROM source_message"
                ).fetchone()["n"]
            )
            connection.execute(
                "INSERT INTO source_message (id, source, source_message_id,"
                " group_id, sender_person_id, event_timestamp, received_at,"
                " content) VALUES (?, 'discord', ?, 1, ?, ?, ?, ?)",
                (
                    message_id,
                    f"primary-{message_id}",
                    sender_person_id,
                    GENERATED_AT,
                    GENERATED_AT,
                    "primary line",
                ),
            )
            connection.execute(
                "INSERT INTO bucket_message (bucket_id, message_id, group_id)"
                " VALUES (1, ?, 1)",
                (message_id,),
            )
            attempt_id = int(
                connection.execute(
                    "INSERT INTO processing_attempt (stage, bucket_id,"
                    " started_at, outcome, model_id, model_version,"
                    " config_version) VALUES ('proposal_generation', 1, ?,"
                    " 'SUCCEEDED', 'model-p', '1.0.0', 'prompt-1')",
                    (GENERATED_AT,),
                ).lastrowid
                or 0
            )
            assignees_text = ", ".join(row[0] for row in assignees) or None
            proposal_id = int(
                connection.execute(
                    "INSERT INTO proposal (attempt_id, bucket_id,"
                    " primary_message_id, ptype, description, assignment_mode,"
                    " proposed_assignees_text, people_needed,"
                    " people_needed_unlimited, task_type, source_vertical_id,"
                    " suggested_responsible_vertical_id, structurally_valid,"
                    " generated_at, model_id, model_version, prompt_version)"
                    " VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 1, ?,"
                    " 'model-p', '1.0.0', 'prompt-1')",
                    (
                        attempt_id,
                        message_id,
                        ptype,
                        description,
                        assignment_mode,
                        assignees_text,
                        people_needed,
                        people_needed_unlimited,
                        task_type,
                        responsible_vertical_id,
                        GENERATED_AT,
                    ),
                ).lastrowid
                or 0
            )
            for text, resolution, person_id, resolved_via in assignees:
                connection.execute(
                    "INSERT INTO proposal_assignee (proposal_id, assignee_text,"
                    " resolution, person_id, resolved_via)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (proposal_id, text, resolution, person_id, resolved_via),
                )
            return proposal_id
    finally:
        connection.close()


def make_task(
    database: Path,
    *,
    creator_id: int = 3,
    source_vertical_id: int = 1,
    responsible_vertical_id: int | None = None,
    assignment_mode: str = "EXPLICIT",
    people_needed: int | None = None,
    people_needed_unlimited: int = 0,
    approval_state: str = "NOT_REQUIRED",
    cancellation: str = "ACTIVE",
    description: str = "Arrange the generator",
) -> int:
    """Insert one message/attempt/proposal/task chain; return the task id."""
    if responsible_vertical_id is None:
        responsible_vertical_id = source_vertical_id
    task_type = (
        "INTERNAL" if source_vertical_id == responsible_vertical_id
        else "CROSS_VERTICAL"
    )
    connection = _connection(database)
    try:
        with connection:
            message_id = int(
                connection.execute(
                    "SELECT COALESCE(MAX(id), 0) + 1 AS n FROM source_message"
                ).fetchone()["n"]
            )
            connection.execute(
                "INSERT INTO source_message (id, source, source_message_id,"
                " group_id, sender_person_id, event_timestamp, received_at,"
                " content) VALUES (?, 'discord', ?, 1, ?, ?, ?, 'primary line')",
                (message_id, f"task-{message_id}", creator_id, WORLD_AT, WORLD_AT),
            )
            connection.execute(
                "INSERT INTO bucket_message (bucket_id, message_id, group_id)"
                " VALUES (1, ?, 1)",
                (message_id,),
            )
            attempt_id = int(
                connection.execute(
                    "INSERT INTO processing_attempt (stage, bucket_id,"
                    " started_at, outcome) VALUES ('proposal_generation', 1, ?,"
                    " 'SUCCEEDED')",
                    (GENERATED_AT,),
                ).lastrowid
                or 0
            )
            proposal_id = int(
                connection.execute(
                    "INSERT INTO proposal (attempt_id, bucket_id,"
                    " primary_message_id, source_vertical_id, ptype,"
                    " assignment_mode, task_type, people_needed,"
                    " people_needed_unlimited, structurally_valid, generated_at,"
                    " model_id, model_version, prompt_version)"
                    " VALUES (?, 1, ?, ?, 'TASK', ?, ?, ?, ?, 1, ?, 'model-p',"
                    " '1.0.0', 'prompt-1')",
                    (
                        attempt_id,
                        message_id,
                        source_vertical_id,
                        assignment_mode,
                        task_type,
                        people_needed,
                        people_needed_unlimited,
                        GENERATED_AT,
                    ),
                ).lastrowid
                or 0
            )
            return int(
                connection.execute(
                    "INSERT INTO task (proposal_id, task_type,"
                    " source_vertical_id, responsible_vertical_id, creator_id,"
                    " description, assignment_mode, people_needed,"
                    " people_needed_unlimited, approval_state, cancellation,"
                    " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        proposal_id,
                        task_type,
                        source_vertical_id,
                        responsible_vertical_id,
                        creator_id,
                        description,
                        assignment_mode,
                        people_needed,
                        people_needed_unlimited,
                        approval_state,
                        cancellation,
                        WORLD_AT,
                    ),
                ).lastrowid
                or 0
            )
    finally:
        connection.close()


def assign(
    database: Path,
    task_id: int,
    person_id: int,
    *,
    agreement: str = "ACCEPTED",
    work_status: str = "NOT_STARTED",
    cancelled: int = 0,
) -> int:
    """Insert one task assignment row and return its id."""
    connection = _connection(database)
    try:
        with connection:
            return int(
                connection.execute(
                    "INSERT INTO task_assignee (task_id, person_id, agreement,"
                    " agreed_at, work_status, cancelled, added_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        task_id,
                        person_id,
                        agreement,
                        None if agreement == "AWAITING" else WORLD_AT,
                        work_status,
                        cancelled,
                        WORLD_AT,
                    ),
                ).lastrowid
                or 0
            )
    finally:
        connection.close()


def make_approval(
    database: Path,
    task_id: int,
    *,
    requested_by: int = 3,
    recipients: tuple[int, ...] = (2, 3),
    message: str | None = "Please approve the cross-vertical task",
) -> int:
    """Insert one approval request and its recipients; return its id."""
    connection = _connection(database)
    try:
        with connection:
            request_id = int(
                connection.execute(
                    "INSERT INTO approval_request (task_id, requested_by,"
                    " request_message, created_at) VALUES (?, ?, ?, ?)",
                    (task_id, requested_by, message, WORLD_AT),
                ).lastrowid
                or 0
            )
            for person_id in recipients:
                connection.execute(
                    "INSERT INTO approval_recipient (request_id, person_id)"
                    " VALUES (?, ?)",
                    (request_id, person_id),
                )
            return request_id
    finally:
        connection.close()


def make_notification(
    database: Path,
    *,
    recipient_person_id: int = 4,
    event_type: str = "WORK_COMPLETED",
    task_id: int,
    dedupe_key: str | None = None,
) -> int:
    """Insert one notification row for a task; return its id."""
    connection = _connection(database)
    try:
        with connection:
            return int(
                connection.execute(
                    "INSERT INTO notification (event_type,"
                    " recipient_person_id, dedupe_key, task_id, delivery_state,"
                    " created_at) VALUES (?, ?, ?, ?, 'PENDING', ?)",
                    (
                        event_type,
                        recipient_person_id,
                        dedupe_key or f"{event_type}:{task_id}:{recipient_person_id}",
                        task_id,
                        WORLD_AT,
                    ),
                ).lastrowid
                or 0
            )
    finally:
        connection.close()


def query(
    database: Path, sql: str, parameters: tuple[object, ...] = ()
) -> list[sqlite3.Row]:
    """Read rows from the fixture database; tests only, never the API."""
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(sql, parameters).fetchall()
    finally:
        connection.close()


def count(database: Path, table: str, where: str = "", parameters: tuple[object, ...] = ()) -> int:
    """Count rows in one table, optionally filtered."""
    suffix = "" if where == "" else f" WHERE {where}"
    row = query(database, f"SELECT COUNT(*) AS n FROM {table}{suffix}", parameters)[0]
    return int(row["n"])
