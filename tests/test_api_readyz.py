"""S9 public readiness is read-only and exposes only fixed reason codes."""

import sqlite3
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from backend.config import (  # noqa: E402
    Config,
    ConfigError,
    load_readiness_settings,
)
from backend.heartbeat import get_heartbeat_path, write_heartbeat  # noqa: E402
from tests.api_fixtures import (  # noqa: E402
    NOW,
    RecordingOtpSender,
    api_config,
    build_app,
    build_harness,
    call,
    seed_database,
)


def _config(database: Path, **values: str) -> Config:
    return api_config({"ASEC_DB_PATH": str(database), **values})


def _harness(tmp_path: Path, **values: str):
    return build_harness(
        tmp_path,
        config=api_config({"ASEC_DB_PATH": str(tmp_path / "api.db"), **values}),
    )


def test_readiness_process_expectations_default_off_and_multiplier_defaults_three() -> None:
    settings = load_readiness_settings(Config({}))
    assert settings.expect_worker is False
    assert settings.expect_delivery is False
    assert settings.stale_multiplier == 3


def test_readiness_settings_reject_invalid_expected_flag_and_multiplier() -> None:
    with pytest.raises(ConfigError):
        load_readiness_settings(Config({"READYZ_EXPECT_WORKER": "sometimes"}))
    with pytest.raises(ConfigError):
        load_readiness_settings(Config({"READYZ_HEARTBEAT_STALE_MULTIPLIER": "0"}))


def test_readyz_is_public_ready_and_leaves_healthz_unchanged(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    response = harness.call("GET", "/readyz")

    assert response.status == 200
    assert response.json() == {"status": "ready"}
    assert harness.call("GET", "/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("expected", "reason"),
    [
        ("READYZ_EXPECT_WORKER", "WORKER_HEARTBEAT_STALE"),
        ("READYZ_EXPECT_DELIVERY", "DELIVERY_HEARTBEAT_STALE"),
    ],
)
def test_expected_missing_process_heartbeat_is_not_ready(
    tmp_path: Path, expected: str, reason: str
) -> None:
    database = tmp_path / "ready.db"
    seed_database(database)
    app = build_app(
        database,
        clock=lambda: NOW,
        sender=RecordingOtpSender(),
        config=_config(database, **{expected: "true"}),
    )

    response = call(app, "GET", "/readyz")

    assert response.status == 503
    assert response.json() == {"status": "not_ready", "reasons": [reason]}


def test_fresh_and_stale_expected_heartbeats_are_classified(tmp_path: Path) -> None:
    harness = _harness(
        tmp_path,
        READYZ_EXPECT_WORKER="true",
        READYZ_HEARTBEAT_STALE_MULTIPLIER="3",
    )
    write_heartbeat(harness.database, process="worker", timestamp=NOW, interval_seconds=4)
    assert harness.call("GET", "/readyz").status == 200

    write_heartbeat(
        harness.database,
        process="worker",
        timestamp="2026-11-13T08:59:47+00:00",
        interval_seconds=4,
    )
    response = harness.call("GET", "/readyz")
    assert response.status == 503
    assert response.json()["reasons"] == ["WORKER_HEARTBEAT_STALE"]


def test_optional_missing_or_stale_heartbeat_does_not_block_readiness(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    write_heartbeat(
        harness.database,
        process="worker",
        timestamp="2020-01-01T00:00:00+00:00",
        interval_seconds=2,
    )
    assert harness.call("GET", "/readyz").status == 200


def test_database_failure_is_fixed_and_does_not_leak_error_or_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "private-database-path.db"
    seed_database(database)
    app = build_app(
        database,
        clock=lambda: NOW,
        sender=RecordingOtpSender(),
        config=_config(database),
    )
    from backend.api import handlers

    def fail_readonly(_path: Path):
        raise sqlite3.OperationalError("private sqlite diagnostic")

    monkeypatch.setattr(handlers, "connect_readonly", fail_readonly)

    response = call(app, "GET", "/readyz")

    assert response.status == 503
    assert response.json() == {
        "status": "not_ready",
        "reasons": ["DATABASE_UNREACHABLE"],
    }
    body = response.body.decode()
    assert str(database) not in body
    assert "private sqlite diagnostic" not in body


def test_missing_database_does_not_create_a_file(tmp_path: Path) -> None:
    database = tmp_path / "missing.db"
    app = build_app(
        database,
        clock=lambda: NOW,
        sender=RecordingOtpSender(),
        config=_config(database),
    )

    response = call(app, "GET", "/readyz")

    assert response.status == 503
    assert response.json() == {
        "status": "not_ready",
        "reasons": ["DATABASE_UNREACHABLE"],
    }
    assert not database.exists()


def test_unmigrated_database_is_not_ready_and_check_does_not_migrate(
    tmp_path: Path,
) -> None:
    database = tmp_path / "unmigrated.db"
    sqlite3.connect(database).close()
    app = build_app(
        database,
        clock=lambda: NOW,
        sender=RecordingOtpSender(),
        config=_config(database),
    )

    response = call(app, "GET", "/readyz")

    assert response.status == 503
    assert response.json() == {"status": "not_ready", "reasons": ["SCHEMA_NOT_MIGRATED"]}
    connection = sqlite3.connect(database)
    try:
        assert connection.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()[0] == 0
    finally:
        connection.close()


@pytest.mark.parametrize("payload", ["bad-json", '{"timestamp":"bad"}'])
def test_malformed_heartbeat_is_not_ready_without_details(
    tmp_path: Path, payload: str
) -> None:
    harness = _harness(tmp_path, READYZ_EXPECT_WORKER="true")
    get_heartbeat_path(harness.database, process="worker").write_text(
        payload, encoding="utf-8"
    )
    response = harness.call("GET", "/readyz")
    assert response.status == 503
    assert response.json()["reasons"] == ["WORKER_HEARTBEAT_STALE"]
    assert payload not in response.body.decode()


def test_unreadable_heartbeat_is_not_ready_with_fixed_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = _harness(tmp_path, READYZ_EXPECT_WORKER="true")
    write_heartbeat(harness.database, process="worker", timestamp=NOW, interval_seconds=2)
    path_type = type(get_heartbeat_path(harness.database, process="worker"))
    real_read_text = path_type.read_text
    target = str(get_heartbeat_path(harness.database, process="worker"))

    def read_text(path: Path, *args: object, **kwargs: object) -> str:
        if str(path) == target:
            raise PermissionError("private read error and path")
        return real_read_text(path, *args, **kwargs)

    monkeypatch.setattr(path_type, "read_text", read_text)
    response = harness.call("GET", "/readyz")
    assert response.status == 503
    assert response.json() == {"status": "not_ready", "reasons": ["WORKER_HEARTBEAT_STALE"]}
    body = response.body.decode()
    assert target not in body
    assert "private read error" not in body
