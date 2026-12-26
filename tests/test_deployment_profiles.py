"""Deployment profile, doctor and CLI tests (Slice A)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from backend.__main__ import main
from backend.config import (
    ASEC_DEV_LOGIN_ENABLED_KEY,
    ASEC_DEV_LOGIN_SECRET_KEY,
    ASEC_PROFILE_PATH_KEY,
    ASEC_PUSH_PROVIDER_KEY,
    DISCORD_BOT_TOKEN_KEY,
    DISCORD_CLIENT_SECRET_KEY,
    FCM_SERVICE_ACCOUNT_JSON_KEY,
    load_ai_settings,
    load_push_provider,
)
from backend.db.connection import connect
from backend.db.migrations import apply_migrations, schema_is_current
from backend.delivery_lock import ServiceAlreadyRunning, service_lock
from backend.deployment import (
    PROFILE_MANAGED_KEYS,
    DeploymentError,
    firebase_verifier_available,
    init_deployment,
    load_deployment_profile,
    require_firebase_verifier,
    run_doctor,
)
from backend.lifecycle import init_database
from tests.deployment_fixtures import (
    SYNTHETIC_DEV_LOGIN_SECRET,
    SYNTHETIC_DISCORD_BOT_TOKEN,
    SYNTHETIC_DISCORD_CLIENT_SECRET,
    SYNTHETIC_HMAC_KEY,
    SYNTHETIC_PROJECT_ID,
    SYNTHETIC_WEB_CLIENT_ID,
    write_google_services,
    write_profile,
    write_service_account,
)


@pytest.fixture(autouse=True)
def _no_ambient_managed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Profile tests never inherit managed settings from the test runner."""
    for key in PROFILE_MANAGED_KEYS:
        monkeypatch.delenv(key, raising=False)


def _production_profile(root: Path, **kwargs: Any) -> Path:
    return write_profile(root, environment="production", **kwargs)


def _testing_profile(root: Path, **kwargs: Any) -> Path:
    return write_profile(root, environment="testing", **kwargs)


def test_profile_resolves_relative_paths_from_its_directory_not_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "external" / "edition"
    collected = tmp_path / "backups"
    logdir = tmp_path / "logs"
    profile_path = _testing_profile(
        root,
        database_path="../collected/data/fest.db",
        backup_directory="../../backups",
        logging_directory="../../logs",
        secrets={"API_RATE_LIMIT_HMAC_KEY": SYNTHETIC_HMAC_KEY},
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    profile = load_deployment_profile(profile_path, environ={})

    assert profile.database_path == (root / "../collected/data/fest.db").resolve()
    assert profile.backup_directory == collected.resolve()
    assert profile.logging_directory == logdir.resolve()
    assert profile.config.get(ASEC_PROFILE_PATH_KEY) == str(profile_path.resolve())
    assert profile.config.get("LOG_FILE") == str((logdir / "asec.log").resolve())
    assert profile.config.get(ASEC_DEV_LOGIN_SECRET_KEY) == SYNTHETIC_DEV_LOGIN_SECRET
    assert profile.config.get(ASEC_PUSH_PROVIDER_KEY) == "simulated"
    assert profile.config.get(ASEC_DEV_LOGIN_ENABLED_KEY) == "true"
    assert profile.festival_id == "asec-testing"
    assert profile.festival_name == "Synthetic Festival asec-testing"
    assert profile.environment == "testing"
    assert profile.provenance == "synthetic"
    assert load_ai_settings(profile.config).mode == "OFF"
    assert load_push_provider(profile.config) == "simulated"


def test_testing_profile_needs_no_firebase_and_has_no_fcm_secret(
    tmp_path: Path,
) -> None:
    profile_path = _testing_profile(tmp_path)
    profile = load_deployment_profile(profile_path, environ={})
    assert profile.notifications == "simulated"
    assert profile.config.get(FCM_SERVICE_ACCOUNT_JSON_KEY) is None
    assert profile.config.get("FIREBASE_PROJECT_ID") is None


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({"host": "0.0.0.0", "allow_non_loopback": True}, "loopback"),
        ({"public_url": "http://10.0.2.2:8765"}, "localhost:8765"),
        ({"public_url": "http://localhost:8765", "dev_login": False}, "dev_login"),
        ({"notifications": "fcm"}, "FCM"),
        ({"discord_enabled": True}, "Discord"),
        ({"firebase": True}, "Firebase"),
    ],
)
def test_testing_profiles_refuse_external_access_and_providers(
    tmp_path: Path, options: dict[str, Any], reason: str
) -> None:
    path = _testing_profile(tmp_path, **options)
    with pytest.raises(DeploymentError, match=reason):
        load_deployment_profile(path, environ={})


def test_staging_requires_https_and_refuses_dev_login(tmp_path: Path) -> None:
    path = write_profile(tmp_path / "valid", environment="staging")
    profile = load_deployment_profile(path, environ={})
    assert profile.environment == "staging"
    assert profile.provenance == "real"
    assert not profile.dev_login

    insecure = write_profile(
        tmp_path / "http", environment="staging", public_url="http://localhost:8765"
    )
    with pytest.raises(DeploymentError, match="https"):
        load_deployment_profile(insecure, environ={})

    bypass = write_profile(tmp_path / "dev", environment="staging", dev_login=True)
    with pytest.raises(DeploymentError, match="dev_login"):
        load_deployment_profile(bypass, environ={})


def test_android_config_exports_only_public_settings(tmp_path: Path) -> None:
    root = tmp_path / "release"
    profile = _production_profile(root, discord_enabled=True)
    output = tmp_path / "release settings.json"
    args = ["--profile", str(profile), "android-config", "--to", str(output)]
    assert main(args) == 0
    exported = output.read_text(encoding="utf-8")
    settings = json.loads(exported)
    assert settings["apiBaseUrl"] == "https://festival.example.edu"
    assert settings["googleWebClientId"] == SYNTHETIC_WEB_CLIENT_ID
    assert settings["testing"] is False
    assert "identities" not in settings
    assert SYNTHETIC_HMAC_KEY not in exported
    assert SYNTHETIC_DISCORD_CLIENT_SECRET not in exported
    assert "service-account" not in exported
    assert main(args) != 0
    assert output.read_text(encoding="utf-8") == exported


def test_android_sandbox_export_requires_verified_testing_database(tmp_path: Path) -> None:
    root = tmp_path / "sandbox"
    profile = _testing_profile(root)
    output = tmp_path / "debug settings.json"
    args = ["--profile", str(profile), "android-config", "--to", str(output)]
    assert main(args) != 0
    assert not output.exists()
    assert main(["test-setup", "--root", str(tmp_path / "ready")]) == 0
    args[1] = str(tmp_path / "ready" / "deployment.toml")
    assert main(args) == 0
    exported = output.read_text(encoding="utf-8")
    settings = json.loads(exported)
    assert settings["apiBaseUrl"] == "http://localhost:8765"
    assert settings["testing"] is True
    assert len(settings["identities"]) == 34
    assert set(settings["identities"][0]) == {"rollNumber", "name", "role", "verticals"}
    assert "SECRET" not in exported


def test_production_profile_requires_https_public_url(tmp_path: Path) -> None:
    path = _production_profile(tmp_path, public_url="http://festival.example.edu")
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "PUBLIC_BASE_URL" in str(error.value)
    assert "https" in str(error.value)


def test_production_profile_requires_public_url(tmp_path: Path) -> None:
    path = _production_profile(tmp_path, public_url=None)
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "public_url is required in production" in str(error.value)


def test_production_profile_refuses_dev_login_and_simulated_delivery(
    tmp_path: Path,
) -> None:
    dev = _production_profile(tmp_path / "dev", dev_login=True)
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(dev, environ={})
    assert "dev_login" in str(error.value)

    simulated = _production_profile(
        tmp_path / "sim",
        notifications="simulated",
        firebase=False,
        dev_login=False,
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(simulated, environ={})
    assert "simulated" in str(error.value)


def test_production_profile_refuses_off_notifications(tmp_path: Path) -> None:
    path = _production_profile(
        tmp_path, notifications="off", firebase=False, dev_login=False
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "fcm" in str(error.value)


def test_unknown_sections_keys_and_types_are_rejected(tmp_path: Path) -> None:
    base = _testing_profile(tmp_path / "unknown-section")
    base.write_text(
        base.read_text(encoding="utf-8") + "\n[extra]\nenabled = true\n",
        encoding="utf-8",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(base, environ={})
    assert "unknown deployment profile section" in str(error.value)

    key = _testing_profile(tmp_path / "unknown-key")
    key.write_text(
        key.read_text(encoding="utf-8").replace(
            "port = 8765", "port = 8765\nsecretish = true"
        ),
        encoding="utf-8",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(key, environ={})
    assert "unknown key 'secretish'" in str(error.value)

    bad_type = _testing_profile(tmp_path / "bad-type")
    bad_type.write_text(
        bad_type.read_text(encoding="utf-8").replace("port = 8765", 'port = "8765"'),
        encoding="utf-8",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(bad_type, environ={})
    assert "port must be an integer" in str(error.value)

    bool_type = _testing_profile(tmp_path / "bool-type")
    bool_type.write_text(
        bool_type.read_text(encoding="utf-8").replace("port = 8765", "port = true"),
        encoding="utf-8",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(bool_type, environ={})
    assert "port must be an integer" in str(error.value)


def test_profile_rejects_ambient_managed_environment_conflicts(
    tmp_path: Path,
) -> None:
    path = _testing_profile(tmp_path)
    for key, value in (
        ("API_PORT", "9999"),
        ("ASEC_PRODUCTION", "true"),
        ("AI_API_KEY", "synthetic-key"),
        ("ASEC_DEV_LOGIN_SECRET", "another"),
    ):
        with pytest.raises(DeploymentError) as error:
            load_deployment_profile(path, environ={key: value})
        assert key in str(error.value)

    # Unrelated harness/operating-system variables are not ASEC settings.
    profile = load_deployment_profile(
        path, environ={"AI_AGENT": "opencode", "UNRELATED": "value", "PATH": "x"}
    )
    assert profile.environment == "testing"


def test_profile_rejects_ai_mode_in_toml(tmp_path: Path) -> None:
    path = _testing_profile(tmp_path, ai=True)
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "ai" in str(error.value)


def test_secrets_file_is_plain_literal_key_value_without_shell_evaluation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "should-not-exist"
    token = "$(touch " + str(marker) + ") `echo bad` ; & |"
    path = _production_profile(tmp_path / "shell", discord_enabled=True)
    secrets = tmp_path / "shell" / "secrets.env"
    secrets.write_text(
        f"API_RATE_LIMIT_HMAC_KEY={SYNTHETIC_HMAC_KEY}\n"
        "ASEC_DEV_LOGIN_SECRET=\"synthetic-dev-secret\"\n"
        f"DISCORD_BOT_TOKEN={token}\n"
        f"DISCORD_CLIENT_SECRET={SYNTHETIC_DISCORD_CLIENT_SECRET}\n",
        encoding="utf-8",
    )
    profile = load_deployment_profile(path, environ={})
    assert profile.config.get(DISCORD_BOT_TOKEN_KEY) == token
    assert profile.config.get(DISCORD_CLIENT_SECRET_KEY) == SYNTHETIC_DISCORD_CLIENT_SECRET
    assert not marker.exists()


def test_secrets_errors_never_echo_secret_values(tmp_path: Path) -> None:
    sentinel = "SENTINEL-SECRET-VALUE-9f8e7d6c"
    path = _testing_profile(tmp_path / "unsupported")
    secrets = tmp_path / "unsupported" / "secrets.env"
    secrets.write_text(
        "API_RATE_LIMIT_HMAC_KEY=" + SYNTHETIC_HMAC_KEY + "\n"
        "ASEC_DEV_LOGIN_SECRET=" + SYNTHETIC_DEV_LOGIN_SECRET + "\n"
        f"UNRELATED_SECRET={sentinel}\n",
        encoding="utf-8",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert sentinel not in str(error.value)
    assert "UNRELATED_SECRET" in str(error.value)

    duplicate = _testing_profile(tmp_path / "duplicate")
    secrets = tmp_path / "duplicate" / "secrets.env"
    secrets.write_text(
        f"API_RATE_LIMIT_HMAC_KEY={SYNTHETIC_HMAC_KEY}\n"
        f"API_RATE_LIMIT_HMAC_KEY={sentinel}\n"
        f"ASEC_DEV_LOGIN_SECRET={SYNTHETIC_DEV_LOGIN_SECRET}\n",
        encoding="utf-8",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(duplicate, environ={})
    assert sentinel not in str(error.value)

    repr_path = _testing_profile(tmp_path / "repr")
    profile = load_deployment_profile(repr_path, environ={})
    rendered = repr(profile) + str(profile)
    assert SYNTHETIC_HMAC_KEY not in rendered
    assert SYNTHETIC_DEV_LOGIN_SECRET not in rendered


def test_profile_repr_and_errors_do_not_disclose_discord_or_firebase_secrets(
    tmp_path: Path,
) -> None:
    path = _production_profile(
        tmp_path,
        discord_enabled=True,
    )
    profile = load_deployment_profile(path, environ={})
    rendered = repr(profile) + str(profile)
    for secret in (
        SYNTHETIC_DISCORD_BOT_TOKEN,
        SYNTHETIC_DISCORD_CLIENT_SECRET,
        SYNTHETIC_HMAC_KEY,
        "synthetic@",
        "PRIVATE KEY",
    ):
        assert secret not in rendered

    broken = _production_profile(
        tmp_path / "broken",
        discord_enabled=True,
        service_account_file_project_id="different-project",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(broken, environ={})
    message = str(error.value)
    for secret in (
        SYNTHETIC_DISCORD_BOT_TOKEN,
        SYNTHETIC_DISCORD_CLIENT_SECRET,
        SYNTHETIC_HMAC_KEY,
        "PRIVATE KEY",
    ):
        assert secret not in message


def test_production_profile_validates_firebase_files_match_profile(
    tmp_path: Path,
) -> None:
    valid = _production_profile(tmp_path / "valid", dev_login=False)
    profile = load_deployment_profile(valid, environ={})
    assert profile.is_production
    assert profile.provenance == "real"
    assert profile.config.get("FIREBASE_PROJECT_ID") == SYNTHETIC_PROJECT_ID
    assert profile.config.get("FCM_PROJECT_ID") == SYNTHETIC_PROJECT_ID
    assert profile.config.get(FCM_SERVICE_ACCOUNT_JSON_KEY) is not None

    cfg = tmp_path / "mismatch-project" / "firebase" / "google-services.json"
    write_google_services(cfg, project_id="other-project")
    path = _production_profile(
        tmp_path / "mismatch-project", dev_login=False
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "project_id does not match" in str(error.value)

    cfg = tmp_path / "mismatch-web" / "firebase" / "google-services.json"
    write_google_services(cfg, web_client_id="different-web-client")
    path = _production_profile(tmp_path / "mismatch-web", dev_login=False)
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "google_web_client_id" in str(error.value)

    cfg = tmp_path / "no-android" / "firebase" / "google-services.json"
    write_google_services(cfg, package_name=None)
    path = _production_profile(tmp_path / "no-android", dev_login=False)
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "Android client package" in str(error.value)

    cfg = tmp_path / "other-app" / "firebase" / "google-services.json"
    write_google_services(cfg, package_name="in.iitj.anotherapp")
    path = _production_profile(tmp_path / "other-app")
    with pytest.raises(DeploymentError, match="Android client package"):
        load_deployment_profile(path, environ={})

    sa = tmp_path / "mismatch-sa" / "firebase" / "service-account.json"
    write_service_account(sa, project_id="different-project")
    path = _production_profile(tmp_path / "mismatch-sa", dev_login=False)
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "service account project_id does not match" in str(error.value)


def test_firebase_configuration_requires_all_four_fields(tmp_path: Path) -> None:
    path = _production_profile(tmp_path)
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace('google_web_client_id = "' + SYNTHETIC_WEB_CLIENT_ID + '"\n', ""),
        encoding="utf-8",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "together" in str(error.value)


def test_discord_enabled_requires_fields_and_secrets_and_valid_shapes(
    tmp_path: Path,
) -> None:
    valid = _production_profile(tmp_path / "valid", discord_enabled=True)
    profile = load_deployment_profile(valid, environ={})
    assert profile.config.get("DISCORD_GUILD_ID") == "123456789012345678"
    assert profile.config.get(DISCORD_BOT_TOKEN_KEY) == SYNTHETIC_DISCORD_BOT_TOKEN

    missing_secret = _production_profile(
        tmp_path / "missing-secret",
        discord_enabled=True,
        secrets={"DISCORD_BOT_TOKEN": ""},
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(missing_secret, environ={})
    assert "DISCORD_BOT_TOKEN" in str(error.value)

    missing_field = _production_profile(
        tmp_path / "missing-field",
        discord_enabled=True,
        discord_guild_id="",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(missing_field, environ={})
    assert "guild_id" in str(error.value)

    bad_shape = _production_profile(
        tmp_path / "bad-shape",
        discord_enabled=True,
        discord_guild_id="not-digits",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(bad_shape, environ={})
    assert "digits only" in str(error.value)

    bad_public_key = _production_profile(
        tmp_path / "bad-public-key",
        discord_enabled=True,
        discord_public_key="abc",
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(bad_public_key, environ={})
    assert "DISCORD_PUBLIC_KEY" in str(error.value)

    disabled = _testing_profile(tmp_path / "disabled", discord_enabled=False)
    profile = load_deployment_profile(disabled, environ={})
    assert profile.config.get("DISCORD_GUILD_ID") is None


def test_production_requires_google_auth_verifier_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _production_profile(tmp_path, dev_login=False)
    profile = load_deployment_profile(path, environ={})
    init_database(profile)
    calls: list[tuple[Any, str, int]] = []

    def recorder(app: Any, host: str, port: int) -> None:
        calls.append((app, host, port))

    monkeypatch.setattr(
        "backend.deployment.firebase_verifier_available", lambda: False
    )
    with pytest.raises(DeploymentError):
        require_firebase_verifier()
    code = run_doctor(path, environ={})
    captured = capsys.readouterr()
    assert code == 1
    assert "firebase-verifier" in captured.out
    assert "FAIL" in captured.out

    code = main(["--profile", str(path), "serve-api"], serve_api=recorder)
    captured = capsys.readouterr()
    assert code == 2
    assert calls == []
    assert "Firebase Google token verifier" in captured.err
    assert firebase_verifier_available() in (True, False)


def test_doctor_read_only_passes_for_initialized_testing_profile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _testing_profile(tmp_path)
    profile = load_deployment_profile(path, environ={})
    profile.backup_directory.mkdir(parents=True, exist_ok=True)
    profile.logging_directory.mkdir(parents=True, exist_ok=True)
    init_database(profile)
    database = profile.database_path
    digest_before = hashlib.sha256(database.read_bytes()).hexdigest()
    siblings_before = sorted(
        (item.name, item.stat().st_size) for item in database.parent.iterdir()
    )

    code = run_doctor(path, environ={})
    output = capsys.readouterr()
    assert code == 0
    assert "0 failed" in output.out
    for check in (
        "database-file", "festival-edition", "firebase-auth", "fcm",
        "android-config", "discord", "environment", "dependencies",
    ):
        assert check in output.out
    assert str(database) in output.out
    for line in output.out.splitlines():
        if "FAIL" in line:
            raise AssertionError(line)
    rendered = output.out + output.err
    assert SYNTHETIC_HMAC_KEY not in rendered
    assert SYNTHETIC_DEV_LOGIN_SECRET not in rendered
    assert hashlib.sha256(database.read_bytes()).hexdigest() == digest_before
    assert sorted(
        (item.name, item.stat().st_size) for item in database.parent.iterdir()
    ) == siblings_before


def test_doctor_fails_without_database_and_without_secrets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing_db = _testing_profile(tmp_path / "missing-db")
    code = run_doctor(missing_db, environ={})
    output = capsys.readouterr()
    assert code == 1
    assert "database-file" in output.out
    assert "FAIL" in output.out

    no_secret = _production_profile(tmp_path / "no-secrets", dev_login=False)
    (tmp_path / "no-secrets" / "secrets.env").write_text(
        "# intentionally empty\n", encoding="utf-8"
    )
    code = run_doctor(no_secret, environ={})
    output = capsys.readouterr()
    assert code == 1
    assert "secrets" in output.out
    assert "FAIL" in output.out
    assert SYNTHETIC_HMAC_KEY not in output.out + output.err


def test_profile_preserves_existing_policy_settings(tmp_path: Path) -> None:
    path = _production_profile(tmp_path, extra_sections="""
[policy]
privacy_notice_version = "synthetic-v1"
privacy_notice_file = "notice.md"
trusted_proxy_cidrs = "127.0.0.1/32"
festival_end_date = "2027-02-01"
retention_months = 3
""")
    profile = load_deployment_profile(path, environ={})
    assert profile.config.get("PRIVACY_NOTICE_FILE") == str(tmp_path / "notice.md")
    assert profile.config.get("PRIVACY_NOTICE_VERSION") == "synthetic-v1"
    assert profile.config.get("API_TRUSTED_PROXY_CIDRS") == "127.0.0.1/32"
    assert profile.config.get("FESTIVAL_END_DATE") == "2027-02-01"
    assert profile.config.get("RETENTION_MONTHS") == "3"
    assert profile.config.get("READYZ_EXPECT_WORKER") in {None, "false"}


def test_doctor_reports_profile_database_identity_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = _testing_profile(tmp_path / "first", festival_id="festival-one")
    second = _testing_profile(tmp_path / "second", festival_id="festival-two")
    first_profile = load_deployment_profile(first, environ={})
    init_database(first_profile)
    # Point the second profile at the first database while keeping its identity.
    text = second.read_text(encoding="utf-8").replace(
        'path = "data/test.db"',
        "path = " + json.dumps(str(first_profile.database_path)),
    )
    second.write_text(text, encoding="utf-8")
    second_profile = load_deployment_profile(second, environ={})
    from backend.lifecycle import database_status

    ok, details = database_status(second_profile)
    assert ok is False
    assert details["mismatch"] == "DATABASE_EDITION_MISMATCH"
    code = run_doctor(second, environ={})
    output = capsys.readouterr()
    assert code == 1
    assert "database-identity" in output.out
    assert "FAIL" in output.out


def test_cli_profile_serve_api_runs_only_with_matching_initialized_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "prod"
    path = _production_profile(root, dev_login=False, port=8765)
    profile = load_deployment_profile(path, environ={})
    init_database(profile)
    calls: list[tuple[Any, str, int]] = []

    def recorder(app: Any, host: str, port: int) -> None:
        calls.append((app, host, port))
        # The service lock is held while serving; a concurrent reset refuses.
        with pytest.raises(ServiceAlreadyRunning):
            with service_lock(profile.database_path):
                pass

    code = main(["--profile", str(path), "serve-api"], serve_api=recorder)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert len(calls) == 1
    assert calls[0][1:] == ("127.0.0.1", 8765)
    assert SYNTHETIC_HMAC_KEY not in captured.out + captured.err
    # The service lock is released after serving returns.
    with service_lock(profile.database_path):
        pass

    empty = tmp_path / "empty"
    empty.mkdir()
    other = _production_profile(empty / "other", festival_id="other-edition", dev_login=False)
    calls.clear()
    code = main(["--profile", str(other), "serve-api"], serve_api=recorder)
    captured = capsys.readouterr()
    assert code == 2
    assert calls == []
    assert "database does not exist" in captured.err


def test_testing_api_and_delivery_can_use_the_same_database(tmp_path: Path) -> None:
    path = _testing_profile(tmp_path)
    profile = load_deployment_profile(path, environ={})
    init_database(profile)
    calls: list[int] = []

    def run_delivery(*_: Any) -> None:
        calls.append(main(["--profile", str(path), "deliver", "--once"]))

    assert main(["--profile", str(path), "serve-api"], serve_api=run_delivery) == 0
    assert calls == [0]


def test_cli_profile_refuses_live_ai_and_mismatched_database_on_deliver(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _testing_profile(tmp_path)
    code = main(["--profile", str(path), "run-live"])
    captured = capsys.readouterr()
    assert code == 2
    assert "run-live is disabled" in captured.err

    profile = load_deployment_profile(path, environ={})
    factory_calls: list[Any] = []

    def factory(config: Any) -> Any:
        factory_calls.append(config)
        raise AssertionError("sender factory must not be called before DB check")

    code = main(
        ["--profile", str(path), "deliver", "--once"],
        push_sender_factory=factory,
        sleep=lambda _seconds: None,
    )
    captured = capsys.readouterr()
    assert code == 2
    assert factory_calls == []
    assert "database does not exist" in captured.err

    # Initialize a synthetic DB, then point a second testing profile at it.
    init_database(profile)
    second_root = tmp_path / "second"
    second = _testing_profile(second_root, festival_id="other-testing")
    text = second.read_text(encoding="utf-8").replace(
        'path = "data/test.db"',
        "path = " + json.dumps(str(profile.database_path)),
    )
    second.write_text(text, encoding="utf-8")
    code = main(
        ["--profile", str(second), "deliver", "--once"],
        push_sender_factory=factory,
        sleep=lambda _seconds: None,
    )
    captured = capsys.readouterr()
    assert code == 2
    assert factory_calls == []
    assert "DATABASE_EDITION_MISMATCH" in captured.err


def test_deployment_init_scaffolds_external_root_without_overwriting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "ASEC-Local"
    code = main(["deployment-init", "--root", str(root), "--id", "edition-2027"])
    output = capsys.readouterr()
    assert code == 0, output.err
    deployment = root / "deployments" / "edition-2027"
    assert (root / "shared" / "firebase").is_dir()
    for name in ("data", "backups", "logs"):
        assert (deployment / name).is_dir()
    profile_text = (deployment / "deployment.toml").read_text(encoding="utf-8")
    secrets_text = (deployment / "secrets.env").read_text(encoding="utf-8")
    assert 'id = "edition-2027"' in profile_text
    assert "API_RATE_LIMIT_HMAC_KEY=" in secrets_text
    hmac_line = next(
        line for line in secrets_text.splitlines()
        if line.startswith("API_RATE_LIMIT_HMAC_KEY=")
    )
    generated_hmac = hmac_line.split("=", 1)[1]
    assert len(generated_hmac) == 64
    assert generated_hmac not in output.out + output.err

    before = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    code = main(["deployment-init", "--root", str(root), "--id", "edition-2027"])
    captured = capsys.readouterr()
    assert code == 2
    assert "refusing to overwrite" in captured.err
    after = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    assert after == before

    code = main(["deployment-init", "--root", str(root), "--id", "Bad ID"])
    captured = capsys.readouterr()
    assert code == 2
    assert "lowercase identifier" in captured.err

    repo = Path(__file__).resolve().parents[1]
    code = main(["deployment-init", "--root", str(repo), "--id", "edition-2027"])
    captured = capsys.readouterr()
    assert code == 2
    assert "outside the repository" in captured.err
    with pytest.raises(DeploymentError):
        init_deployment(repo / "tmp-deployment-inside", "edition-2027")
    assert not (repo / "tmp-deployment-inside").exists()


def test_cli_profile_usage_errors_and_doctor_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--profile"]) == 2
    assert main(["--profile", str(tmp_path / "missing.toml"), "serve-api"]) == 2
    assert main(["db-init"]) == 2
    assert main(["db-status"]) == 2
    assert main(["db-reset", "--confirm", "x"]) == 2
    assert main(["--profile", str(tmp_path / "x.toml")]) == 2

    path = _testing_profile(tmp_path / "doctor")
    assert main(["doctor", "--profile", str(path)]) == 1
    assert main(["--profile", str(path), "doctor"]) == 1

    with pytest.raises(DeploymentError):
        load_deployment_profile(tmp_path / "missing.toml", environ={})
    with pytest.raises(DeploymentError):
        load_deployment_profile(Path(__file__), environ={})


def test_profile_database_refuses_uninitialized_schema_even_if_migrated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _testing_profile(tmp_path)
    profile = load_deployment_profile(path, environ={})
    profile.database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = connect(profile.database_path)
    try:
        apply_migrations(connection)
        assert schema_is_current(connection)
    finally:
        connection.close()
    code = run_doctor(path, environ={})
    output = capsys.readouterr()
    assert code == 1
    assert "identity" in output.out
    assert "FAIL" in output.out

    calls: list[Any] = []
    code = main(["--profile", str(path), "serve-api"], serve_api=lambda *a: calls.append(a))
    captured = capsys.readouterr()
    assert code == 2
    assert calls == []
    assert "DATABASE_IDENTITY_MISSING" in captured.err


def test_profile_validate_rejects_symlinked_or_missing_profile_and_bad_secrets(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "profile-dir"
    directory.mkdir()
    with pytest.raises(DeploymentError):
        load_deployment_profile(directory, environ={})

    path = _testing_profile(tmp_path / "bad-line")
    (tmp_path / "bad-line" / "secrets.env").write_text(
        "THIS IS NOT KEY VALUE\n", encoding="utf-8"
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "KEY=VALUE" in str(error.value)

    path = _testing_profile(tmp_path / "unterminated")
    (tmp_path / "unterminated" / "secrets.env").write_text(
        'API_RATE_LIMIT_HMAC_KEY="unterminated\n', encoding="utf-8"
    )
    with pytest.raises(DeploymentError) as error:
        load_deployment_profile(path, environ={})
    assert "unterminated" in str(error.value)

    path = _testing_profile(tmp_path / "missing-hmac")
    (tmp_path / "missing-hmac" / "secrets.env").write_text(
        f"ASEC_DEV_LOGIN_SECRET={SYNTHETIC_DEV_LOGIN_SECRET}\n",
        encoding="utf-8",
    )
    profile = load_deployment_profile(path, environ={})
    assert profile.environment == "testing"
    code = run_doctor(path, environ={})
    assert code == 1
