"""Disposable synthetic testing environment tests (Slice C)."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from backend.__main__ import main
from backend.api import create_app
from backend.config import (
    ASEC_DEV_LOGIN_ENABLED_KEY,
    ASEC_DEV_LOGIN_SECRET_KEY,
    ASEC_PUSH_PROVIDER_KEY,
    FCM_SERVICE_ACCOUNT_JSON_KEY,
    PRODUCTION_FLAG_KEY,
)
from backend.db.connection import connect
from backend.db.identity import read_identity
from backend.db.migrations import schema_is_current
from backend.deployment import (
    PROFILE_MANAGED_KEYS,
    load_deployment_profile,
    run_doctor,
)
from backend.fcm_sender import PushProviderNotConfigured
from backend.lifecycle import LifecycleError, init_database
from backend.notification_delivery import RecordingOtpSender
from backend.simulated_push import SimulatedPushSender
from backend.testing_env import TestSetupError, run_test_setup
from tests.api_fixtures import Clock, api_config, call, seed_database
from tests.deployment_fixtures import write_profile

HEX_64 = re.compile(r"^[0-9a-f]{64}$")
LOOPBACK = ("127.0.0.1", 54321)


@pytest.fixture(autouse=True)
def _no_ambient_managed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in PROFILE_MANAGED_KEYS:
        monkeypatch.delenv(key, raising=False)


def _secrets(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        values[key] = value
    return values


def _db_rows(
    database: Path, sql: str, parameters: tuple[Any, ...] = ()
) -> list[sqlite3.Row]:
    connection = connect(database)
    try:
        return list(connection.execute(sql, parameters).fetchall())
    finally:
        connection.close()


def _person_id(database: Path, roll_number: str) -> int:
    rows = _db_rows(
        database, "SELECT id FROM person WHERE roll_number = ?", (roll_number,)
    )
    assert len(rows) == 1
    return int(rows[0]["id"])


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sidecars(database: Path) -> list[Path]:
    return [
        Path(f"{database}-wal"),
        Path(f"{database}-shm"),
    ]


def _assert_no_sidecars(database: Path) -> None:
    assert [path for path in _sidecars(database) if path.exists()] == []


def _assert_no_secrets(text: str, values: list[str]) -> None:
    for value in values:
        assert value not in text


def _setup_clean_root(tmp_path: Path) -> Path:
    root = tmp_path / "testing"
    assert main(["test-setup", "--root", str(root)]) == 0
    return root


def _build_profile_app(profile: Any) -> Any:
    database = profile.database_path
    return create_app(
        connection_factory=lambda: connect(database),
        now=Clock(),
        config=profile.config,
        otp_sender=RecordingOtpSender(),
    )


class _Workflow:
    """Drive the real API over one setup database with cached dev-login tokens."""

    def __init__(self, app: Any, secret: str) -> None:
        self.app = app
        self.secret = secret
        self.tokens: dict[str, str] = {}
        self.people: dict[str, int] = {}

    def login(self, roll_number: str) -> str:
        if roll_number not in self.tokens:
            response = call(
                self.app,
                "POST",
                "/auth/dev-login",
                json_body={"roll_number": roll_number, "secret": self.secret},
                client=LOOPBACK,
            )
            assert response.status == 200, response.body
            body = response.json()
            self.tokens[roll_number] = str(body["token"])
            self.people[roll_number] = int(body["person"]["id"])
        return self.tokens[roll_number]

    def call(
        self, roll_number: str, method: str, path: str, **kwargs: Any
    ) -> Any:
        headers = dict(kwargs.pop("headers", {}) or {})
        headers["authorization"] = f"Bearer {self.login(roll_number)}"
        return call(self.app, method, path, headers=headers, **kwargs)

    def json(
        self,
        roll_number: str,
        method: str,
        path: str,
        *,
        expected: int = 200,
        **kwargs: Any,
    ) -> Any:
        response = self.call(roll_number, method, path, **kwargs)
        assert response.status == expected, response.body
        return response.json()


def test_test_setup_creates_complete_disposable_synthetic_environment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "testing"
    capsys.readouterr()
    assert main(["test-setup", "--root", str(root)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""

    profile_path = root / "deployment.toml"
    secrets_path = root / "secrets.env"
    database = root / "data" / "test.db"
    assert profile_path.is_file()
    assert secrets_path.is_file()
    assert database.is_file()
    assert (root / "backups").is_dir()
    assert (root / "logs").is_dir()

    secrets = _secrets(secrets_path)
    assert set(secrets) == {
        "API_RATE_LIMIT_HMAC_KEY",
        "ASEC_DEV_LOGIN_SECRET",
    }
    assert all(HEX_64.fullmatch(value) for value in secrets.values())
    assert secrets["API_RATE_LIMIT_HMAC_KEY"] != secrets["ASEC_DEV_LOGIN_SECRET"]
    _assert_no_secrets(captured.out, list(secrets.values()))
    _assert_no_secrets(captured.err, list(secrets.values()))

    profile = load_deployment_profile(profile_path, environ={})
    assert profile.environment == "testing"
    assert re.fullmatch(r"asec-testing-[0-9a-f]{16}", profile.festival_id)
    assert profile.festival_name == "ASEC Synthetic Testing"
    assert profile.notifications == "simulated"
    assert profile.dev_login is True
    assert profile.config.get(ASEC_DEV_LOGIN_ENABLED_KEY) == "true"
    assert profile.config.get(ASEC_DEV_LOGIN_SECRET_KEY) == secrets[
        "ASEC_DEV_LOGIN_SECRET"
    ]
    assert profile.config.get(ASEC_PUSH_PROVIDER_KEY) == "simulated"
    assert profile.config.get(FCM_SERVICE_ACCOUNT_JSON_KEY) is None
    assert profile.config.get("FIREBASE_PROJECT_ID") is None

    # Doctor runs before any read/write connection and leaves no DB sidecars.
    assert run_doctor(str(profile_path), environ={}) == 0
    doctor_out = capsys.readouterr().out
    assert "0 failed" in doctor_out
    _assert_no_secrets(doctor_out, list(secrets.values()))
    _assert_no_sidecars(database)

    connection = connect(database)
    try:
        identity = read_identity(connection)
        assert identity is not None
        assert identity.edition_id == profile.festival_id
        assert identity.environment == "testing"
        assert identity.provenance == "synthetic"
        assert schema_is_current(connection)

        def count(sql: str, parameters: tuple[Any, ...] = ()) -> int:
            row = connection.execute(sql, parameters).fetchone()
            return 0 if row is None else int(row[0])

        assert count("SELECT COUNT(*) FROM person") == 34
        roles = dict(
            connection.execute(
                "SELECT role, COUNT(*) FROM person GROUP BY role"
            ).fetchall()
        )
        assert roles == {
            "Admin": 1,
            "FC": 1,
            "FCO": 2,
            "Head": 4,
            "AH": 9,
            "Volunteer": 17,
        }
        assert count("SELECT COUNT(*) FROM vertical") == 4
        verticals = {
            int(row[0]): str(row[1])
            for row in connection.execute(
                "SELECT id, name FROM vertical ORDER BY id"
            ).fetchall()
        }
        assert verticals == {1: "PR", 2: "ATS", 3: "Security", 4: "Logistics"}

        shared_ah = _person_id(database, "fake-FULL-AH-SHARED")
        shared_ah_memberships = connection.execute(
            "SELECT pv.vertical_id, pv.reports_to, m.roll_number, m.role"
            " FROM person_vertical AS pv"
            " LEFT JOIN person AS m ON m.id = pv.reports_to"
            " WHERE pv.person_id = ? ORDER BY pv.vertical_id",
            (shared_ah,),
        ).fetchall()
        assert [
            (int(row[0]), str(row[2]), str(row[3]))
            for row in shared_ah_memberships
        ] == [
            (1, "fake-FULL-HEAD-PR", "Head"),
            (4, "fake-FULL-HEAD-LOG", "Head"),
        ]

        shared_vol = _person_id(database, "fake-FULL-VOL-SHARED")
        shared_vol_memberships = connection.execute(
            "SELECT pv.vertical_id, m.roll_number, m.role"
            " FROM person_vertical AS pv"
            " LEFT JOIN person AS m ON m.id = pv.reports_to"
            " WHERE pv.person_id = ? ORDER BY pv.vertical_id",
            (shared_vol,),
        ).fetchall()
        assert [
            (int(row[0]), str(row[1]), str(row[2]))
            for row in shared_vol_memberships
        ] == [
            (1, "fake-FULL-AH-SHARED", "AH"),
            (4, "fake-FULL-AH-SHARED", "AH"),
        ]

        unlinked = connection.execute(
            "SELECT discord_user_id FROM person WHERE roll_number = ?",
            ("fake-FULL-VOL-PR-02-02",),
        ).fetchone()
        assert unlinked is not None and unlinked[0] is None
        no_phone = connection.execute(
            "SELECT phone FROM person WHERE roll_number = ?",
            ("fake-FULL-VOL-ATS-01-02",),
        ).fetchone()
        assert no_phone is not None and no_phone[0] is None
        missing_manager = count(
            "SELECT COUNT(*) FROM person_vertical AS pv"
            " JOIN person AS p ON p.id = pv.person_id"
            " WHERE p.role IN ('AH', 'Volunteer') AND pv.reports_to IS NULL"
        )
        assert missing_manager == 0
    finally:
        connection.close()

    capsys.readouterr()
    assert main(["--profile", str(profile_path), "db-status"]) == 0
    status = capsys.readouterr()
    assert (
        f"edition_id={profile.festival_id} environment=testing provenance=synthetic"
        in status.out
    )
    assert "matches_profile=yes" in status.out
    _assert_no_secrets(status.out + status.err, list(secrets.values()))


def test_setup_refuses_overwrite_and_reset_preserves_profile_and_secrets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _setup_clean_root(tmp_path)
    profile_path = root / "deployment.toml"
    secrets_path = root / "secrets.env"
    database = root / "data" / "test.db"
    secrets = _secrets(secrets_path)
    secret_values = list(secrets.values())
    profile_hash = _sha256(profile_path)
    secrets_hash = _sha256(secrets_path)
    connection = connect(database)
    try:
        identity = read_identity(connection)
        assert identity is not None
        first_instance = identity.instance_id
        connection.execute("CREATE TABLE sentinel (value TEXT)")
        connection.execute("INSERT INTO sentinel (value) VALUES ('must disappear')")
    finally:
        connection.close()
    database_hash = _sha256(database)
    capsys.readouterr()

    assert main(["test-setup", "--root", str(root)]) == 2
    refused = capsys.readouterr()
    assert "already exists" in refused.err
    _assert_no_secrets(refused.out + refused.err, secret_values)
    assert _sha256(profile_path) == profile_hash
    assert _sha256(secrets_path) == secrets_hash
    assert _sha256(database) == database_hash

    capsys.readouterr()
    assert main(["test-setup", "--root", str(root), "--reset"]) == 0
    reset_out = capsys.readouterr()
    _assert_no_secrets(reset_out.out + reset_out.err, secret_values)
    assert _sha256(profile_path) == profile_hash
    assert _sha256(secrets_path) == secrets_hash
    assert _secrets(secrets_path) == secrets

    connection = connect(database)
    try:
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'sentinel'"
            ).fetchone()
            is None
        )
        identity = read_identity(connection)
        assert identity is not None
        assert identity.instance_id != first_instance
        assert connection.execute("SELECT COUNT(*) FROM person").fetchone()[0] == 34
    finally:
        connection.close()


def test_reset_safety_refusals_and_failed_setup_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(TestSetupError, match="outside the repository"):
        run_test_setup(str(Path(__file__).resolve().parent.parent / "not-a-testing-root"))

    production_root = tmp_path / "production"
    write_profile(
        production_root,
        environment="production",
        festival_id="asec-prod-2026",
        dev_login=False,
    )
    with pytest.raises(TestSetupError, match="non-testing or production"):
        run_test_setup(str(production_root), reset=True)

    inconsistent = tmp_path / "inconsistent"
    (inconsistent / "data").mkdir(parents=True)
    (inconsistent / "data" / "test.db").write_bytes(b"not a database")
    with pytest.raises(TestSetupError, match="inconsistent state"):
        run_test_setup(str(inconsistent), reset=True)

    missing_secrets = tmp_path / "missing-secrets"
    write_profile(missing_secrets, write_secrets=False)
    with pytest.raises(TestSetupError, match="no secrets.env"):
        run_test_setup(str(missing_secrets), reset=True)

    foreign_db = tmp_path / "foreign-db"
    write_profile(foreign_db, database_path="data/test.db")
    foreign_database = foreign_db / "data" / "test.db"
    foreign_database.parent.mkdir(parents=True, exist_ok=True)
    seed_database(foreign_database)
    with pytest.raises(
        TestSetupError,
        match="refusing to replace a database that is not synthetic testing",
    ):
        run_test_setup(str(foreign_db), reset=True)

    import backend.testing_env as testing_env

    def _fail(
        profile: Any,
        *,
        replace_existing: bool = False,
        now: str | None = None,
    ) -> Any:
        raise LifecycleError("synthetic database setup failed")

    monkeypatch.setattr(testing_env, "create_testing_database", _fail)
    cleanup_root = tmp_path / "cleanup"
    cleanup_root.mkdir()
    unrelated = cleanup_root / "unrelated.txt"
    unrelated.write_text("keep me", encoding="utf-8")
    with pytest.raises(TestSetupError, match="synthetic database setup failed") as error:
        run_test_setup(str(cleanup_root))
    assert not (cleanup_root / "deployment.toml").exists()
    assert not (cleanup_root / "secrets.env").exists()
    assert unrelated.read_text(encoding="utf-8") == "keep me"
    assert "keep me" not in str(error.value)


def test_restricted_dev_login_guards(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _setup_clean_root(tmp_path)
    profile = load_deployment_profile(root / "deployment.toml", environ={})
    secret = profile.config.get(ASEC_DEV_LOGIN_SECRET_KEY)
    assert secret is not None and secret.strip() != ""
    app = _build_profile_app(profile)

    def dev_login(
        body: dict[str, str],
        *,
        client: tuple[str, int] = LOOPBACK,
        headers: dict[str, str] | None = None,
        target: Any = app,
    ) -> Any:
        return call(
            target,
            "POST",
            "/auth/dev-login",
            json_body=body,
            client=client,
            headers=headers,
        )

    ok = dev_login({"roll_number": "fake-FULL-ADMIN", "secret": secret})
    assert ok.status == 200
    token = str(ok.json()["token"])
    me = call(app, "GET", "/me", headers={"authorization": f"Bearer {token}"})
    assert me.status == 200
    assert me.json()["person"]["role"] == "Admin"

    wrong = dev_login({"roll_number": "fake-FULL-ADMIN", "secret": "wrong-secret"})
    assert wrong.status == 401
    assert wrong.json()["error"]["code"] == "UNAUTHENTICATED"

    unknown = dev_login({"roll_number": "fake-FULL-NOBODY", "secret": secret})
    assert unknown.status == 403
    assert unknown.json()["error"]["code"] == "UNKNOWN_PERSON"

    remote = dev_login(
        {"roll_number": "fake-FULL-ADMIN", "secret": secret},
        client=("203.0.113.5", 50000),
    )
    assert remote.status == 403
    assert remote.json()["error"]["code"] == "FORBIDDEN"

    forwarded = dev_login(
        {"roll_number": "fake-FULL-ADMIN", "secret": secret},
        headers={"x-forwarded-for": "203.0.113.5"},
    )
    assert forwarded.status == 403
    assert forwarded.json()["error"]["code"] == "FORBIDDEN"

    forwarded_port = dev_login(
        {"roll_number": "fake-FULL-ADMIN", "secret": secret},
        headers={"x-forwarded-port": "8765"},
    )
    assert forwarded_port.status == 403

    disabled_config = api_config({ASEC_DEV_LOGIN_ENABLED_KEY: "false"})
    disabled_app = create_app(
        connection_factory=lambda: connect(profile.database_path),
        now=Clock(),
        config=disabled_config,
        otp_sender=RecordingOtpSender(),
    )
    disabled = dev_login(
        {"roll_number": "fake-FULL-ADMIN", "secret": secret},
        target=disabled_app,
    )
    assert disabled.status == 403
    assert disabled.json()["error"]["code"] == "FORBIDDEN"

    production_config = api_config({PRODUCTION_FLAG_KEY: "true"})
    assert production_config.get(ASEC_DEV_LOGIN_ENABLED_KEY) is None
    production_app = create_app(
        connection_factory=lambda: connect(profile.database_path),
        now=Clock(),
        config=production_config,
        otp_sender=RecordingOtpSender(),
    )
    production = dev_login(
        {"roll_number": "fake-FULL-ADMIN", "secret": secret},
        target=production_app,
    )
    assert production.status == 403
    assert production.json()["error"]["code"] == "FORBIDDEN"

    captured = capsys.readouterr()
    _assert_no_secrets(captured.out + captured.err, [secret])


def test_independent_testing_setups_reject_each_others_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = _setup_clean_root(tmp_path / "first")
    second = _setup_clean_root(tmp_path / "second")
    first_profile = load_deployment_profile(first / "deployment.toml", environ={})
    second_profile = load_deployment_profile(second / "deployment.toml", environ={})
    assert first_profile.festival_id != second_profile.festival_id

    app = create_app(
        connection_factory=lambda: connect(second_profile.database_path),
        now=Clock(),
        config=first_profile.config,
    )
    result = call(
        app,
        "POST",
        "/auth/dev-login",
        client=LOOPBACK,
        json_body={
            "roll_number": "fake-FULL-ADMIN",
            "secret": first_profile.config.get(ASEC_DEV_LOGIN_SECRET_KEY),
        },
    )
    assert result.status == 403

    with connect(second_profile.database_path) as connection:
        connection.execute("INSERT INTO vertical (name) VALUES ('Second sandbox only')")
    second_state = _db_rows(
        second_profile.database_path, "SELECT name FROM vertical ORDER BY id"
    )
    assert "Second sandbox only" not in {
        row[0] for row in _db_rows(first_profile.database_path, "SELECT name FROM vertical")
    }
    first_app = _build_profile_app(first_profile)
    token = call(
        first_app, "POST", "/auth/dev-login", client=LOOPBACK,
        json_body={
            "roll_number": "fake-FULL-ADMIN",
            "secret": first_profile.config.get(ASEC_DEV_LOGIN_SECRET_KEY),
        },
    ).json()["token"]
    args = ["--profile", str(first_profile.path)]
    assert main([*args, "backup", "--dest", "backups"]) == 0
    backup, = first_profile.backup_directory.glob("*.sqlite3")
    restored = first / "imported" / "restored.db"
    assert main([*args, "db-import", "--from", str(backup), "--to", str(restored)]) == 0
    assert "sessions_revoked=1" in capsys.readouterr().out
    restored_app = create_app(
        connection_factory=lambda: connect(restored), now=Clock(), config=first_profile.config,
    )
    revoked = call(restored_app, "GET", "/me", headers={"authorization": f"Bearer {token}"})
    assert revoked.status == 401
    controls = _db_rows(restored, "SELECT paused FROM system_control WHERE name = 'DELIVERY'")
    assert [row[0] for row in controls] == [1]
    assert main([*args, "db-reset", "--confirm", first_profile.festival_id]) == 0
    after_reset = _db_rows(second_profile.database_path, "SELECT name FROM vertical ORDER BY id")
    assert after_reset == second_state


def test_testing_serve_api_refuses_explicit_lan_override(tmp_path: Path) -> None:
    root = _setup_clean_root(tmp_path)
    calls: list[object] = []
    assert main(
        ["--profile", str(root / "deployment.toml"), "serve-api", "--host", "0.0.0.0"],
        serve_api=lambda *args: calls.append(args),
    ) == 2
    assert calls == []


def test_full_fest_role_workflow_on_one_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _setup_clean_root(tmp_path)
    profile = load_deployment_profile(root / "deployment.toml", environ={})
    database = profile.database_path
    secret = profile.config.get(ASEC_DEV_LOGIN_SECRET_KEY)
    assert secret is not None
    app = _build_profile_app(profile)
    flow = _Workflow(app, secret)
    capsys.readouterr()

    # Every role signs in through the restricted dev-login route and sees /me.
    for roll, role in (
        ("fake-FULL-ADMIN", "Admin"),
        ("fake-FULL-FC", "FC"),
        ("fake-FULL-FCO-01", "FCO"),
        ("fake-FULL-HEAD-PR", "Head"),
        ("fake-FULL-AH-PR-01", "AH"),
        ("fake-FULL-VOL-PR-01-01", "Volunteer"),
    ):
        me = flow.json(roll, "GET", "/me")
        assert me["person"]["role"] == role

    # Role dashboards and read surfaces.
    assert flow.call("fake-FULL-ADMIN", "GET", "/dashboard/admin").status == 200
    assert flow.call("fake-FULL-HEAD-PR", "GET", "/dashboard/head").status == 200
    assert flow.call("fake-FULL-AH-PR-01", "GET", "/dashboard/ah").status == 200
    assignees = flow.json("fake-FULL-FC", "GET", "/festival-tasks/assignees")
    assert isinstance(assignees["assignees"], list) and assignees["assignees"]
    approvals = flow.json("fake-FULL-FCO-01", "GET", "/approvals")
    assert isinstance(approvals["approvals"], list)

    # Phone onboarding is enforced for a volunteer with no phone yet.
    no_phone_roll = "fake-FULL-VOL-ATS-01-02"
    denied = flow.call(no_phone_roll, "GET", "/dashboard/volunteer")
    assert denied.status == 403
    assert denied.json()["error"]["code"] == "FORBIDDEN"
    denials = _db_rows(
        database,
        "SELECT reason FROM authorization_denial"
        " WHERE actor_person_id = ? AND operation = 'DASHBOARD_VOLUNTEER'"
        " ORDER BY id DESC LIMIT 1",
        (_person_id(database, no_phone_roll),),
    )
    assert denials and denials[0]["reason"] == "PHONE_REQUIRED"
    updated = flow.json(
        no_phone_roll,
        "POST",
        "/me/phone",
        json_body={"phone": "9876543210"},
    )
    assert updated == {"phone": "+919876543210"}
    assert flow.json(no_phone_roll, "GET", "/me")["person"]["phone"] == "+919876543210"
    assert flow.call(no_phone_roll, "GET", "/dashboard/volunteer").status == 200

    # FC festival task assigned to a Head, then advanced by that Head.
    head_pr_id = _person_id(database, "fake-FULL-HEAD-PR")
    fc_id = _person_id(database, "fake-FULL-FC")
    created = flow.json(
        "fake-FULL-FC",
        "POST",
        "/festival-tasks",
        expected=201,
        json_body={
            "assignee_person_id": head_pr_id,
            "description": "Synthetic festival task workflow",
        },
    )
    festival_task = created["festival_task"]
    festival_task_id = int(festival_task["id"])
    assert festival_task["status"] == "NOT_STARTED"
    assigned_to_me = flow.json("fake-FULL-HEAD-PR", "GET", "/festival-tasks/assigned-to-me")
    assert festival_task_id in {
        int(item["id"]) for item in assigned_to_me["festival_tasks"]
    }
    assigned_by_me = flow.json("fake-FULL-FC", "GET", "/festival-tasks/assigned-by-me")
    assert festival_task_id in {
        int(item["id"]) for item in assigned_by_me["festival_tasks"]
    }
    in_progress = flow.json(
        "fake-FULL-HEAD-PR",
        "POST",
        f"/festival-tasks/{festival_task_id}/status",
        json_body={"status": "IN_PROGRESS"},
    )
    assert in_progress["festival_task"]["status"] == "IN_PROGRESS"
    completed = flow.json(
        "fake-FULL-HEAD-PR",
        "POST",
        f"/festival-tasks/{festival_task_id}/status",
        json_body={"status": "COMPLETED"},
    )
    assert completed["festival_task"]["status"] == "COMPLETED"
    staged = _db_rows(
        database,
        "SELECT event_type, recipient_person_id FROM notification"
        " WHERE task_id = ? ORDER BY id",
        (festival_task_id,),
    )
    event_recipients = {(str(row["event_type"]), int(row["recipient_person_id"])) for row in staged}
    assert ("FESTIVAL_TASK_ASSIGNED", head_pr_id) in event_recipients
    assert ("FESTIVAL_TASK_STATUS_CHANGED", fc_id) in event_recipients

    # FC all-verticals announcement fans out to all 30 vertical members.
    published = flow.json(
        "fake-FULL-FC",
        "POST",
        "/festival-announcements",
        expected=201,
        json_body={
            "content": "Synthetic all-vertical announcement",
            "all_verticals": True,
        },
    )
    assert published["notification_count"] == 30
    announcement_id = int(published["announcement"]["id"])
    for roll in ("fake-FULL-VOL-PR-01-01", "fake-FULL-AH-SHARED"):
        feed = flow.json(roll, "GET", "/festival-announcements/feed")
        assert announcement_id in {
            int(item["id"]) for item in feed["announcements"]
        }
    rows = _db_rows(
        database,
        "SELECT id, recipient_person_id, delivery_state FROM notification"
        " WHERE event_type = 'ANNOUNCEMENT' AND announcement_id = ?",
        (announcement_id,),
    )
    assert len(rows) == 30
    volunteer_id = _person_id(database, "fake-FULL-VOL-PR-01-01")
    volunteer_notification = next(
        int(row["id"]) for row in rows if int(row["recipient_person_id"]) == volunteer_id
    )
    inbox = flow.json("fake-FULL-VOL-PR-01-01", "GET", "/notifications")
    assert any(
        int(item["notification_id"]) == volunteer_notification
        and item["event_type"] == "ANNOUNCEMENT"
        for item in inbox["notifications"]
    )
    first_read = flow.json(
        "fake-FULL-VOL-PR-01-01",
        "POST",
        f"/notifications/{volunteer_notification}/read",
    )
    assert first_read == {
        "notification_id": volunteer_notification,
        "read": True,
    }
    repeat_read = flow.json(
        "fake-FULL-VOL-PR-01-01",
        "POST",
        f"/notifications/{volunteer_notification}/read",
    )
    assert repeat_read == {
        "notification_id": volunteer_notification,
        "read": False,
    }
    other_read = flow.call(
        "fake-FULL-AH-SHARED",
        "POST",
        f"/notifications/{volunteer_notification}/read",
    )
    assert other_read.status == 403
    assert other_read.json()["error"]["code"] == "FORBIDDEN"
    denial_rows = _db_rows(
        database,
        "SELECT operation, subject_type, subject_id, reason"
        " FROM authorization_denial"
        " WHERE actor_person_id = ? ORDER BY id DESC LIMIT 1",
        (_person_id(database, "fake-FULL-AH-SHARED"),),
    )
    assert denial_rows
    assert str(denial_rows[0]["operation"]) == "NOTIFICATION_READ"
    assert str(denial_rows[0]["subject_type"]) == "NOTIFICATION"
    assert int(denial_rows[0]["subject_id"]) == volunteer_notification
    assert str(denial_rows[0]["reason"]) == "NOT_RECIPIENT"
    delivery_row = _db_rows(
        database,
        "SELECT delivery_state FROM notification WHERE id = ?",
        (volunteer_notification,),
    )
    assert delivery_row[0]["delivery_state"] == "PENDING"

    # AH PR creates an internal manual task for a PR volunteer.
    pr_volunteer_id = _person_id(database, "fake-FULL-VOL-PR-01-01")
    manual = flow.json(
        "fake-FULL-AH-PR-01",
        "POST",
        "/tasks",
        expected=201,
        json_body={
            "source_vertical_id": 1,
            "task_type": "INTERNAL",
            "assignment_mode": "EXPLICIT",
            "description": "Synthetic internal manual task",
            "assignee_person_ids": [pr_volunteer_id],
        },
    )
    assert manual["approval_state"] == "NOT_REQUIRED"
    manual_task = manual["task"]
    assert manual_task["origin"] == "MANUAL"
    manual_task_id = int(manual_task["id"])
    agreement = flow.json(
        "fake-FULL-VOL-PR-01-01",
        "POST",
        f"/tasks/{manual_task_id}/agreement",
        json_body={"agreement": "ACCEPTED"},
    )
    assert agreement["agreement"] == "ACCEPTED"
    flow.json(
        "fake-FULL-VOL-PR-01-01",
        "POST",
        f"/tasks/{manual_task_id}/status",
        json_body={"status": "IN_PROGRESS"},
    )
    flow.json(
        "fake-FULL-VOL-PR-01-01",
        "POST",
        f"/tasks/{manual_task_id}/status",
        json_body={"status": "COMPLETED"},
    )
    manual_view = flow.json(
        "fake-FULL-VOL-PR-01-01", "GET", f"/tasks/{manual_task_id}"
    )
    assert manual_view["task"]["my_assignment"]["agreement"] == "ACCEPTED"
    assert manual_view["task"]["my_assignment"]["work_status"] == "COMPLETED"

    # AH PR raises a cross-vertical task for an ATS AH; FCO decides it.
    ats_ah_id = _person_id(database, "fake-FULL-AH-ATS-01")
    cross = flow.json(
        "fake-FULL-AH-PR-01",
        "POST",
        "/tasks",
        expected=201,
        json_body={
            "source_vertical_id": 1,
            "task_type": "CROSS_VERTICAL",
            "responsible_vertical_id": 2,
            "assignment_mode": "EXPLICIT",
            "description": "Synthetic cross-vertical task",
            "assignee_person_ids": [ats_ah_id],
            "request_message": "Please approve the cross-vertical task",
        },
    )
    assert cross["approval_state"] == "PENDING"
    cross_task_id = int(cross["task"]["id"])
    assert flow.json("fake-FULL-FCO-01", "GET", "/approvals")["approvals"] == []
    pending = flow.json("fake-FULL-AH-ATS-01", "GET", "/approvals")
    request = next(
        (
            item
            for item in pending["approvals"]
            if int(item["task_id"]) == cross_task_id
        ),
        None,
    )
    assert request is not None
    request_id = int(request["request_id"])
    refused = flow.call(
        "fake-FULL-FCO-01", "POST", f"/approvals/{request_id}/decision",
        json_body={"decision": "APPROVED"},
    )
    assert refused.status == 403
    flow.json(
        "fake-FULL-AH-PR-01", "POST", "/coordination/escalations", expected=201,
        json_body={"item_type": "APPROVAL_REQUEST", "item_id": request_id,
                   "title": "Synthetic explicit escalation"},
    )
    decided = flow.json(
        "fake-FULL-FCO-01",
        "POST",
        f"/approvals/{request_id}/decision",
        json_body={
            "decision": "APPROVED",
            "message": "Synthetic FCO approval",
        },
    )
    assert decided["decision"] == "APPROVED"
    assert decided["changed"] is True
    approval_state = _db_rows(
        database,
        "SELECT approval_state FROM task WHERE id = ?",
        (cross_task_id,),
    )
    assert approval_state[0]["approval_state"] == "APPROVED"

    captured = capsys.readouterr()
    _assert_no_secrets(captured.out + captured.err, [secret])


def test_simulated_delivery_and_provider_refusals(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import backend.__main__ as backend_main

    root = _setup_clean_root(tmp_path)
    profile_path = root / "deployment.toml"
    profile = load_deployment_profile(profile_path, environ={})
    database = profile.database_path
    secret = profile.config.get(ASEC_DEV_LOGIN_SECRET_KEY)
    assert secret is not None
    app = _build_profile_app(profile)
    flow = _Workflow(app, secret)

    endpoint = flow.json(
        "fake-FULL-VOL-PR-01-01",
        "POST",
        "/push-endpoints",
        expected=201,
        json_body={"token": "synthetic-push-token-never-real", "provider": "FCM"},
    )
    assert endpoint["active"] is True
    published = flow.json(
        "fake-FULL-FC",
        "POST",
        "/festival-announcements",
        expected=201,
        json_body={
            "content": "Synthetic announcement for simulated delivery",
            "all_verticals": True,
        },
    )
    assert published["notification_count"] == 30
    volunteer_id = _person_id(database, "fake-FULL-VOL-PR-01-01")
    pending_rows = _db_rows(
        database,
        "SELECT id FROM notification"
        " WHERE recipient_person_id = ? AND delivery_state = 'PENDING'",
        (volunteer_id,),
    )
    assert pending_rows
    capsys.readouterr()

    def _forbid_fcm(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("FcmPushSender must not be constructed for simulated delivery")

    monkeypatch.setattr(backend_main, "FcmPushSender", _forbid_fcm)
    assert main(["--profile", str(profile_path), "deliver", "--once"]) == 0
    delivered_out = capsys.readouterr().out
    assert "attempted=" in delivered_out and "sent=" in delivered_out
    states = [
        str(row["delivery_state"])
        for row in _db_rows(
            database,
            "SELECT delivery_state FROM notification WHERE recipient_person_id = ?",
            (volunteer_id,),
        )
    ]
    assert states and set(states) == {"SENT"}

    # provider = off is a clean no-op without touching any FCM secret.
    off_root = tmp_path / "off"
    off_path = write_profile(
        off_root,
        environment="testing",
        festival_id="asec-off",
        notifications="off",
        firebase=False,
        database_path="data/off.db",
    )
    off_profile = load_deployment_profile(off_path, environ={})
    init_database(off_profile)
    capsys.readouterr()
    assert main(["--profile", str(off_path), "deliver", "--once"]) == 0
    assert "delivery disabled (provider=off)" in capsys.readouterr().out

    # Simulated sender refuses production construction.
    with pytest.raises(PushProviderNotConfigured):
        SimulatedPushSender(production=True)

    # Legacy simulated config against a database without synthetic identity.
    legacy_root = tmp_path / "legacy"
    legacy_root.mkdir(parents=True, exist_ok=True)
    legacy_db = legacy_root / "legacy.db"
    seed_database(legacy_db)
    legacy_config = api_config({ASEC_PUSH_PROVIDER_KEY: "simulated"})
    capsys.readouterr()
    code = main(
        ["deliver", "--db", str(legacy_db), "--once"],
        config=legacy_config,
        now=lambda: "2026-11-13T09:00:00+00:00",
    )
    assert code == 2
    assert "simulated delivery requires a synthetic testing database" in capsys.readouterr().err

    production_simulated = api_config(
        {
            ASEC_PUSH_PROVIDER_KEY: "simulated",
            PRODUCTION_FLAG_KEY: "true",
        }
    )
    capsys.readouterr()
    code = main(
        ["deliver", "--db", str(legacy_db), "--once"],
        config=production_simulated,
        now=lambda: "2026-11-13T09:00:00+00:00",
    )
    assert code == 2
    assert (
        "simulated push delivery is disabled when ASEC_PRODUCTION is true"
        in capsys.readouterr().err
    )

    # A testing profile pointing at a mismatched database identity is refused.
    mismatch_root = tmp_path / "mismatch"
    first_path = write_profile(
        mismatch_root,
        environment="testing",
        festival_id="asec-first",
        database_path="data/shared.db",
    )
    first_profile = load_deployment_profile(first_path, environ={})
    init_database(first_profile)
    write_profile(
        mismatch_root,
        environment="testing",
        festival_id="asec-second",
        database_path="data/shared.db",
    )
    capsys.readouterr()
    assert main(["--profile", str(first_path), "deliver", "--once"]) == 2
    assert "deliver refused" in capsys.readouterr().err
