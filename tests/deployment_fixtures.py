"""Synthetic deployment-profile fixtures (no real credentials or configs)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SYNTHETIC_PROJECT_ID = "synthetic-asec-project"
SYNTHETIC_WEB_CLIENT_ID = "1234567890-synthetic-web.apps.googleusercontent.com"
SYNTHETIC_ANDROID_PACKAGE = "com.asec.app"
SYNTHETIC_HMAC_KEY = "synthetic-profile-hmac-key-0123456789abcdef"
SYNTHETIC_DEV_LOGIN_SECRET = "synthetic-profile-dev-login-secret-0123456789"
SYNTHETIC_DISCORD_BOT_TOKEN = "synthetic-discord-bot-token-never-printed"
SYNTHETIC_DISCORD_CLIENT_SECRET = "synthetic-discord-client-secret-never-printed"


def write_google_services(
    path: Path,
    *,
    project_id: str = SYNTHETIC_PROJECT_ID,
    web_client_id: str = SYNTHETIC_WEB_CLIENT_ID,
    package_name: str | None = SYNTHETIC_ANDROID_PACKAGE,
    include_web_client: bool = True,
) -> Path:
    """Write a synthetic public Android Firebase config JSON file."""
    oauth = [{"client_id": web_client_id, "client_type": 3}] if include_web_client else []
    client_info: dict[str, Any] = {
        "mobilesdk_app_id": "1:1234567890:android:synthetic"
    }
    if package_name is not None:
        client_info["android_client_info"] = {"package_name": package_name}
    data = {
        "project_info": {
            "project_number": "1234567890",
            "project_id": project_id,
            "storage_bucket": f"{project_id}.appspot.com",
        },
        "client": [
            {
                "client_info": client_info,
                "oauth_client": oauth,
                "api_key": [{"current_key": "synthetic-public-android-api-key"}],
            }
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def write_service_account(
    path: Path, *, project_id: str = SYNTHETIC_PROJECT_ID
) -> Path:
    """Write a synthetic service-account-shaped JSON file (not a real key)."""
    data = {
        "type": "service_account",
        "project_id": project_id,
        "private_key_id": "synthetic-key-id",
        "private_key": (
            "-----BEGIN PRIVATE KEY-----\n"
            "SYNTHETIC-NOT-A-REAL-KEY\n"
            "-----END PRIVATE KEY-----\n"
        ),
        "client_email": f"synthetic@{project_id}.iam.gserviceaccount.com",
        "client_id": "1234567890",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def _toml_string(value: str) -> str:
    return json.dumps(value)


def write_profile(
    root: Path,
    *,
    environment: str = "testing",
    festival_id: str = "asec-testing",
    festival_name: str | None = None,
    timezone: str = "Asia/Kolkata",
    allowed_email_domain: str = "example.edu.in",
    host: str = "127.0.0.1",
    port: int = 8765,
    public_url: str | None = ...,
    allow_non_loopback: bool = False,
    database_path: str = "data/test.db",
    backup_directory: str = "backups",
    logging_directory: str = "logs",
    log_level: str = "INFO",
    notifications: str | None = None,
    dev_login: bool | None = None,
    firebase: bool | None = None,
    firebase_project_id: str = SYNTHETIC_PROJECT_ID,
    web_client_id: str = SYNTHETIC_WEB_CLIENT_ID,
    client_config: str = "firebase/google-services.json",
    service_account: str = "firebase/service-account.json",
    discord_enabled: bool = False,
    discord_guild_id: str = "123456789012345678",
    discord_client_id: str = "123456789012345679",
    discord_public_key: str = "a" * 64,
    ai: bool = False,
    secrets: dict[str, str] | None = None,
    write_secrets: bool = True,
    client_config_file_project_id: str = SYNTHETIC_PROJECT_ID,
    client_config_web_client_id: str = SYNTHETIC_WEB_CLIENT_ID,
    client_config_package: str | None = SYNTHETIC_ANDROID_PACKAGE,
    service_account_file_project_id: str = SYNTHETIC_PROJECT_ID,
    extra_sections: str = "",
) -> Path:
    """Create a synthetic deployment profile under ``root`` and return its path."""
    root.mkdir(parents=True, exist_ok=True)
    production = environment in {"production", "staging"}
    if festival_name is None:
        festival_name = f"Synthetic Festival {festival_id}"
    if public_url is ...:
        public_url = "https://festival.example.edu" if production else None
    if notifications is None:
        notifications = "fcm" if production else "simulated"
    if dev_login is None:
        dev_login = not production
    if firebase is None:
        firebase = production or notifications == "fcm"

    lines = [
        "[festival]",
        f"id = {_toml_string(festival_id)}",
        f"name = {_toml_string(festival_name)}",
        f"environment = {_toml_string(environment)}",
        f"timezone = {_toml_string(timezone)}",
        f"allowed_email_domain = {_toml_string(allowed_email_domain)}",
        "",
        "[backend]",
        f"host = {_toml_string(host)}",
        f"port = {port}",
    ]
    if public_url is not None:
        lines.append(f"public_url = {_toml_string(public_url)}")
    if allow_non_loopback:
        lines.append("allow_non_loopback = true")
    lines.extend(
        [
            "",
            "[database]",
            f"path = {_toml_string(database_path)}",
            f"backup_directory = {_toml_string(backup_directory)}",
            "",
        ]
    )
    if firebase:
        cfg_path = root / client_config
        if not cfg_path.exists():
            write_google_services(
                cfg_path,
                project_id=client_config_file_project_id,
                web_client_id=client_config_web_client_id,
                package_name=client_config_package,
                include_web_client=client_config_web_client_id != "",
            )
        sa_path = root / service_account
        if not sa_path.exists():
            write_service_account(
                sa_path, project_id=service_account_file_project_id
            )
        lines.extend(
            [
                "[firebase]",
                f"project_id = {_toml_string(firebase_project_id)}",
                f"google_web_client_id = {_toml_string(web_client_id)}",
                f"client_config = {_toml_string(client_config)}",
                f"service_account = {_toml_string(service_account)}",
                "",
            ]
        )
    lines.extend(
        [
            "[discord]",
            f"enabled = {'true' if discord_enabled else 'false'}",
        ]
    )
    if discord_enabled:
        lines.extend(
            [
                f"guild_id = {_toml_string(discord_guild_id)}",
                f"client_id = {_toml_string(discord_client_id)}",
                f"public_key = {_toml_string(discord_public_key)}",
            ]
        )
    lines.extend(
        [
            "",
            "[modules]",
            f"ai = {'true' if ai else 'false'}",
            f"notifications = {_toml_string(notifications)}",
            f"dev_login = {'true' if dev_login else 'false'}",
            "",
            "[logging]",
            f"directory = {_toml_string(logging_directory)}",
            f"level = {_toml_string(log_level)}",
        ]
    )
    if extra_sections:
        lines.extend(["", extra_sections])
    profile_path = root / "deployment.toml"
    profile_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if write_secrets:
        secret_values: dict[str, str] = {"API_RATE_LIMIT_HMAC_KEY": SYNTHETIC_HMAC_KEY}
        if dev_login:
            secret_values["ASEC_DEV_LOGIN_SECRET"] = SYNTHETIC_DEV_LOGIN_SECRET
        if discord_enabled:
            secret_values["DISCORD_BOT_TOKEN"] = SYNTHETIC_DISCORD_BOT_TOKEN
            secret_values["DISCORD_CLIENT_SECRET"] = SYNTHETIC_DISCORD_CLIENT_SECRET
        if secrets is not None:
            secret_values.update(secrets)
        lines_secret = []
        for key, value in secret_values.items():
            if value == "":
                lines_secret.append(f"# {key}=")
            else:
                lines_secret.append(f"{key}={value}")
        (root / "secrets.env").write_text(
            "\n".join(lines_secret) + "\n", encoding="utf-8"
        )
    return profile_path
