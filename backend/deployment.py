"""Managed deployment profiles for ASEC (Slice A).

A deployment profile is a TOML file (``deployment.toml``) plus a sibling
``secrets.env``. The TOML file is the canonical source for non-secret
deployment settings for one festival installation; the secrets file holds only
the operator-supplied secret values. This module is an adapter over the
existing configuration loaders in :mod:`backend.config`: it parses and
validates the profile, resolves relative paths from the profile's own
directory (never the current working directory), refuses ambient environment
overrides, and builds a :class:`backend.config.Config` for the existing
configuration system.

No secret value is ever included in an error message, diagnostic output or
``repr``. Parsing is plain TOML (``tomllib``) and a restricted ``KEY=VALUE``
line format; nothing is evaluated or sourced by a shell.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from backend.config import (
    AI_API_KEY_KEY,
    AI_BASE_URL_KEY,
    AI_MAX_ATTEMPTS_KEY,
    AI_MODEL_ID_KEY,
    AI_PROMPT_VERSION_KEY,
    AI_PROPOSAL_API_KEY_KEY,
    AI_PROPOSAL_BASE_URL_KEY,
    AI_PROPOSAL_MODEL_ID_KEY,
    AI_PROPOSAL_PATH_KEY,
    AI_RELEVANCE_API_KEY_KEY,
    AI_RELEVANCE_BASE_URL_KEY,
    AI_RELEVANCE_MODEL_ID_KEY,
    AI_RELEVANCE_PATH_KEY,
    AI_TIMEOUT_SECONDS_KEY,
    ALLOWED_EMAIL_DOMAIN_KEY,
    API_ALLOW_NON_LOOPBACK_KEY,
    API_HOST_KEY,
    API_PORT_KEY,
    API_RATE_LIMIT_HMAC_KEY,
    API_TRUSTED_PROXY_CIDRS,
    ASEC_BACKUP_DIRECTORY_KEY,
    ASEC_DEPLOYMENT_ENVIRONMENT_KEY,
    ASEC_DEV_LOGIN_ENABLED_KEY,
    ASEC_DEV_LOGIN_SECRET_KEY,
    ASEC_PROFILE_PATH_KEY,
    ASEC_PUSH_PROVIDER_KEY,
    DISCORD_BOT_TOKEN_KEY,
    DISCORD_CLIENT_ID_KEY,
    DISCORD_CLIENT_SECRET_KEY,
    DISCORD_GUILD_ID_KEY,
    DISCORD_PUBLIC_KEY_KEY,
    FCM_PROJECT_ID_KEY,
    FCM_SERVICE_ACCOUNT_JSON_KEY,
    FEST_NAME_KEY,
    FESTIVAL_END_DATE_KEY,
    FESTIVAL_ID_KEY,
    FIREBASE_PROJECT_ID_KEY,
    LOG_FILE_KEY,
    LOG_LEVEL_KEY,
    PRODUCTION_DB_PATH_KEY,
    PRODUCTION_FLAG_KEY,
    PUBLIC_BASE_URL_KEY,
    PUSH_PROVIDER_FCM,
    PUSH_PROVIDER_OFF,
    PUSH_PROVIDER_SIMULATED,
    RETENTION_MONTHS_KEY,
    Config,
    ConfigError,
    load_ai_settings,
    load_api_settings,
    load_dev_login_settings,
    load_discord_integration_settings,
    load_fest_settings,
    load_festival_id,
    load_logging_settings,
    load_push_provider,
    load_retention_settings,
    load_trusted_proxy_cidrs,
)
from backend.privacy import PRIVACY_NOTICE_FILE_KEY, PRIVACY_NOTICE_VERSION_KEY

PROFILE_FILENAME = "deployment.toml"
SECRETS_FILENAME = "secrets.env"
ENVIRONMENT_PRODUCTION = "production"
ENVIRONMENT_STAGING = "staging"
ENVIRONMENT_TESTING = "testing"
ENVIRONMENTS = (ENVIRONMENT_PRODUCTION, ENVIRONMENT_STAGING, ENVIRONMENT_TESTING)
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
ANDROID_TEST_API_URL = "http://localhost:8765"
ANDROID_PACKAGE = "com.asec.app"
PROVENANCE_REAL = "real"
PROVENANCE_SYNTHETIC = "synthetic"

#: The only keys accepted in ``secrets.env``. Profile settings live in TOML;
#: putting a non-secret setting in the secrets file is rejected rather than
#: silently creating a second source of truth.
SECRET_KEYS = frozenset(
    {
        DISCORD_BOT_TOKEN_KEY,
        DISCORD_CLIENT_SECRET_KEY,
        API_RATE_LIMIT_HMAC_KEY,
        ASEC_DEV_LOGIN_SECRET_KEY,
    }
)

#: Environment keys a managed profile owns. Ambient values for any of these
#: are refused so the profile stays the single deterministic source of truth.
PROFILE_MANAGED_KEYS = frozenset(
    {
        AI_API_KEY_KEY,
        AI_BASE_URL_KEY,
        AI_MAX_ATTEMPTS_KEY,
        AI_MODEL_ID_KEY,
        AI_PROPOSAL_API_KEY_KEY,
        AI_PROPOSAL_BASE_URL_KEY,
        AI_PROPOSAL_MODEL_ID_KEY,
        AI_PROPOSAL_PATH_KEY,
        AI_PROMPT_VERSION_KEY,
        AI_RELEVANCE_API_KEY_KEY,
        AI_RELEVANCE_BASE_URL_KEY,
        AI_RELEVANCE_MODEL_ID_KEY,
        AI_RELEVANCE_PATH_KEY,
        AI_TIMEOUT_SECONDS_KEY,
        PRODUCTION_FLAG_KEY,
        FESTIVAL_ID_KEY,
        FEST_NAME_KEY,
        ALLOWED_EMAIL_DOMAIN_KEY,
        PUBLIC_BASE_URL_KEY,
        FIREBASE_PROJECT_ID_KEY,
        FCM_PROJECT_ID_KEY,
        FCM_SERVICE_ACCOUNT_JSON_KEY,
        PRODUCTION_DB_PATH_KEY,
        API_HOST_KEY,
        API_PORT_KEY,
        API_ALLOW_NON_LOOPBACK_KEY,
        LOG_LEVEL_KEY,
        LOG_FILE_KEY,
        ASEC_DEV_LOGIN_ENABLED_KEY,
        ASEC_DEV_LOGIN_SECRET_KEY,
        ASEC_PUSH_PROVIDER_KEY,
        ASEC_DEPLOYMENT_ENVIRONMENT_KEY,
        ASEC_PROFILE_PATH_KEY,
        ASEC_BACKUP_DIRECTORY_KEY,
        API_RATE_LIMIT_HMAC_KEY,
        DISCORD_GUILD_ID_KEY,
        DISCORD_CLIENT_ID_KEY,
        DISCORD_CLIENT_SECRET_KEY,
        DISCORD_PUBLIC_KEY_KEY,
        DISCORD_BOT_TOKEN_KEY,
        API_TRUSTED_PROXY_CIDRS,
        FESTIVAL_END_DATE_KEY,
        RETENTION_MONTHS_KEY,
        PRIVACY_NOTICE_FILE_KEY,
        PRIVACY_NOTICE_VERSION_KEY,
        "READYZ_EXPECT_WORKER",
        "READYZ_EXPECT_DELIVERY",
    }
)

_EDITION_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_ENV_KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")
_SECTION_NAMES = frozenset({
    "festival", "backend", "database", "firebase", "discord", "modules", "logging", "policy"
})


class DeploymentError(Exception):
    """A deployment profile or secrets file is missing, invalid or unsafe."""


@dataclass(frozen=True)
class DeploymentProfile:
    """Validated, resolved deployment profile; never contains secret values."""

    path: Path
    root: Path
    environment: str
    festival_id: str
    festival_name: str
    database_path: Path
    backup_directory: Path
    logging_directory: Path
    notifications: str
    dev_login: bool
    config: Config
    google_web_client_id: str | None = None
    android_firebase_path: Path | None = None

    @property
    def is_production(self) -> bool:
        return self.environment == ENVIRONMENT_PRODUCTION

    @property
    def provenance(self) -> str:
        return (
            PROVENANCE_SYNTHETIC if self.environment == ENVIRONMENT_TESTING
            else PROVENANCE_REAL
        )

    def __repr__(self) -> str:
        # No config values (and therefore no secrets) appear here.
        return (
            f"DeploymentProfile(path={str(self.path)!r},"
            f" environment={self.environment!r}, festival_id={self.festival_id!r})"
        )

    __str__ = __repr__


def is_profile_config(config: Config) -> bool:
    """Return whether this Config was built from a managed deployment profile."""
    value = config.get(ASEC_PROFILE_PATH_KEY)
    return value is not None and value.strip() != ""


def profile_environment(config: Config) -> str | None:
    """Return the profile environment recorded in Config, or ``None``."""
    value = config.get(ASEC_DEPLOYMENT_ENVIRONMENT_KEY)
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped in ENVIRONMENTS else None


class _ProfileExpectation:
    """The profile fields a database identity must match (no settings/secrets)."""

    def __init__(self, *, festival_id: str, environment: str) -> None:
        self.festival_id = festival_id
        self.environment = environment
        self.provenance = (
            PROVENANCE_SYNTHETIC if environment == ENVIRONMENT_TESTING
            else PROVENANCE_REAL
        )


def profile_expectation(config: Config) -> _ProfileExpectation | None:
    """Build the identity expectation for a profile-derived Config, if any."""
    environment = profile_environment(config)
    if environment is None:
        return None
    return _ProfileExpectation(
        festival_id=load_festival_id(config), environment=environment
    )


def resolve_profile_path(value: str, *, base: Path) -> Path:
    """Resolve a possibly relative path from the profile directory, never CWD."""
    path = Path(value)
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def _check_ambient_environment(environ: Mapping[str, str]) -> None:
    conflicts: list[str] = []
    for key in sorted(environ):
        if key in PROFILE_MANAGED_KEYS:
            raw = environ.get(key)
            if raw is not None and raw.strip() != "":
                conflicts.append(key)
    if conflicts:
        raise DeploymentError(
            "ambient environment conflicts with managed profile: "
            + ", ".join(conflicts)
        )


def _load_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise DeploymentError("deployment profile file does not exist")
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise DeploymentError("deployment profile could not be read") from error
    if len(raw) > 256 * 1024:
        raise DeploymentError("deployment profile is too large")
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise DeploymentError("deployment profile is not valid TOML") from error
    if not isinstance(data, dict):
        raise DeploymentError("deployment profile must be a TOML table")
    for name in data:
        if name not in _SECTION_NAMES:
            raise DeploymentError(f"unknown deployment profile section: {name}")
    return data


def _table(data: dict[str, Any], name: str, *, required: bool) -> dict[str, Any]:
    value = data.get(name)
    if value is None:
        if required:
            raise DeploymentError(f"missing deployment profile section: [{name}]")
        return {}
    if not isinstance(value, dict):
        raise DeploymentError(f"deployment profile section [{name}] must be a table")
    return value


def _check_keys(table: dict[str, Any], section: str, allowed: set[str]) -> None:
    for key in table:
        if key not in allowed:
            raise DeploymentError(
                f"unknown key '{key}' in deployment profile section [{section}]"
            )


def _text(
    table: dict[str, Any],
    section: str,
    key: str,
    *,
    required: bool = False,
) -> str | None:
    value = table.get(key)
    if value is None:
        if required:
            raise DeploymentError(f"missing [{section}].{key} in deployment profile")
        return None
    if not isinstance(value, str):
        raise DeploymentError(f"[{section}].{key} must be a string")
    stripped = value.strip()
    if stripped == "":
        if required:
            raise DeploymentError(f"[{section}].{key} must not be empty")
        return None
    return stripped


def _boolean(table: dict[str, Any], section: str, key: str, default: bool) -> bool:
    value = table.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise DeploymentError(f"[{section}].{key} must be true or false")
    return value


def _integer(table: dict[str, Any], section: str, key: str, default: int) -> int:
    value = table.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeploymentError(f"[{section}].{key} must be an integer")
    return value


def _load_secrets(path: Path) -> dict[str, str]:
    """Parse ``KEY=VALUE`` lines without shell evaluation or value echoing."""
    if not path.exists():
        return {}
    if not path.is_file():
        raise DeploymentError("secrets file is not a regular file")
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise DeploymentError("secrets file could not be read") from error
    if len(raw) > 1024 * 1024:
        raise DeploymentError("secrets file is too large")
    values: dict[str, str] = {}
    for number, line in enumerate(raw.splitlines(), start=1):
        stripped = line.strip()
        if stripped == "" or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            raise DeploymentError(f"secrets file line {number} is not KEY=VALUE")
        key, value = stripped.split("=", 1)
        key_text = key.strip()
        if not _ENV_KEY.fullmatch(key_text):
            raise DeploymentError(
                f"secrets file line {number} has an invalid key name"
            )
        if key_text not in SECRET_KEYS:
            raise DeploymentError(
                f"secrets file contains unsupported key: {key_text}"
            )
        if key_text in values:
            raise DeploymentError(
                f"secrets file contains duplicate key: {key_text}"
            )
        text = value.strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
            text = text[1:-1]
        elif text[:1] in ("'", '"'):
            raise DeploymentError(
                f"secrets file line {number} has an unterminated quote"
            )
        if text == "":
            continue
        values[key_text] = text
    return values


def _read_bounded_text(path: Path, label: str) -> str:
    if not path.is_file():
        raise DeploymentError(f"{label} file does not exist")
    try:
        size = path.stat().st_size
    except OSError as error:
        raise DeploymentError(f"{label} file could not be read") from error
    if size <= 0 or size > 2 * 1024 * 1024:
        raise DeploymentError(f"{label} file is empty or too large")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise DeploymentError(f"{label} file could not be read") from error


def validate_google_services(
    path: Path,
    *,
    expected_project_id: str,
    expected_web_client_id: str,
) -> None:
    """Validate the public Android Firebase config against the profile.

    The error never includes file content, only a sanitized reason.
    """
    text = _read_bounded_text(path, "Firebase Android config")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise DeploymentError("Firebase Android config is not valid JSON") from error
    if not isinstance(data, dict):
        raise DeploymentError("Firebase Android config must be a JSON object")
    project_info = data.get("project_info")
    if not isinstance(project_info, dict):
        raise DeploymentError("Firebase Android config is missing project_info")
    if project_info.get("project_id") != expected_project_id:
        raise DeploymentError(
            "Firebase Android config project_id does not match [firebase].project_id"
        )
    clients = data.get("client")
    if not isinstance(clients, list) or not clients:
        raise DeploymentError("Firebase Android config is missing client entries")
    found_web_client = False
    found_android_package = False
    for client in clients:
        if not isinstance(client, dict):
            continue
        info = client.get("client_info")
        android = info.get("android_client_info") if isinstance(info, dict) else None
        if not isinstance(android, dict) or android.get("package_name") != ANDROID_PACKAGE:
            continue
        found_android_package = True
        oauth = client.get("oauth_client")
        if isinstance(oauth, list):
            for entry in oauth:
                if (
                    isinstance(entry, dict)
                    and entry.get("client_type") == 3
                    and entry.get("client_id") == expected_web_client_id
                ):
                    found_web_client = True
    if not found_android_package:
        raise DeploymentError(
            "Firebase Android config is missing an Android client package"
        )
    if not found_web_client:
        raise DeploymentError(
            "Firebase Android config does not contain [firebase].google_web_client_id"
        )


def validate_service_account_json(
    path: Path, *, expected_project_id: str
) -> str:
    """Validate a service-account JSON file shape and return its content.

    The returned content is a secret and must only flow into Config; it is
    never printed, logged or included in an exception.
    """
    text = _read_bounded_text(path, "Firebase service account")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise DeploymentError("Firebase service account is not valid JSON") from error
    if not isinstance(data, dict) or data.get("type") != "service_account":
        raise DeploymentError("Firebase service account must have type service_account")
    if data.get("project_id") != expected_project_id:
        raise DeploymentError(
            "Firebase service account project_id does not match"
            " [firebase].project_id"
        )
    for field_name in ("private_key", "client_email"):
        value = data.get(field_name)
        if not isinstance(value, str) or value.strip() == "":
            raise DeploymentError(
                f"Firebase service account is missing {field_name}"
            )
    return text


def load_deployment_profile(
    path: str | Path,
    *,
    environ: Mapping[str, str] | None = None,
) -> DeploymentProfile:
    """Load, validate and adapt one deployment profile (never prints secrets)."""
    source = os.environ if environ is None else environ
    _check_ambient_environment(source)
    profile_path = Path(path).resolve()
    root = profile_path.parent
    data = _load_toml(profile_path)

    festival = _table(data, "festival", required=True)
    _check_keys(
        festival,
        "festival",
        {"id", "name", "environment", "timezone", "allowed_email_domain"},
    )
    festival_id = _text(festival, "festival", "id", required=True) or ""
    if not _EDITION_ID.fullmatch(festival_id):
        raise DeploymentError(
            "[festival].id must be a lowercase identifier of 1-64 characters"
        )
    festival_name = _text(festival, "festival", "name", required=True) or ""
    environment = _text(festival, "festival", "environment", required=True) or ""
    if environment not in ENVIRONMENTS:
        raise DeploymentError(
            "[festival].environment must be 'production', 'staging' or 'testing'"
        )
    timezone_name = _text(festival, "festival", "timezone", required=True) or ""
    from backend.timezones import resolve_time_zone

    if resolve_time_zone(timezone_name) is None:
        raise DeploymentError("[festival].timezone is not a known time zone")
    allowed_domain = (
        _text(festival, "festival", "allowed_email_domain", required=True) or ""
    )
    if next((True for ch in allowed_domain if ch.isspace()), False):
        raise DeploymentError("[festival].allowed_email_domain must not contain spaces")

    testing = environment == ENVIRONMENT_TESTING

    backend_table = _table(data, "backend", required=False)
    _check_keys(
        backend_table,
        "backend",
        {"host", "port", "public_url", "allow_non_loopback"},
    )
    host = _text(backend_table, "backend", "host") or "127.0.0.1"
    port = _integer(backend_table, "backend", "port", 8765)
    if not 1 <= port <= 65535:
        raise DeploymentError("[backend].port must be between 1 and 65535")
    public_url = _text(backend_table, "backend", "public_url")
    if not testing and public_url is None:
        raise DeploymentError(f"[backend].public_url is required in {environment}")
    allow_non_loopback = _boolean(
        backend_table, "backend", "allow_non_loopback", False
    )
    if testing and (host not in LOOPBACK_HOSTS or allow_non_loopback):
        raise DeploymentError("testing profiles must bind exclusively to loopback")

    database_table = _table(data, "database", required=True)
    _check_keys(database_table, "database", {"path", "backup_directory"})
    database_text = _text(database_table, "database", "path", required=True) or ""
    backup_text = (
        _text(database_table, "database", "backup_directory", required=True) or ""
    )
    database_path = resolve_profile_path(database_text, base=root)
    backup_directory = resolve_profile_path(backup_text, base=root)

    modules = _table(data, "modules", required=True)
    _check_keys(modules, "modules", {"ai", "notifications", "dev_login"})
    if _boolean(modules, "modules", "ai", False):
        raise DeploymentError(
            "[modules].ai must be false: the AI layer is dormant in managed"
            " deployments"
        )
    default_notifications = PUSH_PROVIDER_SIMULATED if testing else PUSH_PROVIDER_FCM
    notifications = (
        _text(modules, "modules", "notifications") or default_notifications
    ).lower()
    if notifications not in (
        PUSH_PROVIDER_FCM,
        PUSH_PROVIDER_SIMULATED,
        PUSH_PROVIDER_OFF,
    ):
        raise DeploymentError(
            "[modules].notifications must be fcm, simulated or off"
        )
    if not testing and notifications != PUSH_PROVIDER_FCM:
        raise DeploymentError(
            f'{environment} profiles require [modules].notifications = "fcm";'
            " simulated delivery is refused"
        )
    dev_login = _boolean(modules, "modules", "dev_login", False)
    if not testing and dev_login:
        raise DeploymentError(
            f"{environment} profiles must not enable [modules].dev_login"
        )
    if testing and notifications == PUSH_PROVIDER_FCM:
        raise DeploymentError("testing profiles must not enable FCM")
    if testing and public_url is not None and not public_url.startswith("https://"):
        if public_url != ANDROID_TEST_API_URL or port != 8765:
            raise DeploymentError(f"testing HTTP must use {ANDROID_TEST_API_URL}")
        if not dev_login:
            raise DeploymentError("testing HTTP requires [modules].dev_login")

    logging_table = _table(data, "logging", required=False)
    _check_keys(logging_table, "logging", {"directory", "level"})
    logging_text = _text(logging_table, "logging", "directory") or "logs"
    log_level = _text(logging_table, "logging", "level") or "INFO"
    logging_directory = resolve_profile_path(logging_text, base=root)

    secrets_path = root / SECRETS_FILENAME
    secrets_values = _load_secrets(secrets_path)

    firebase = _table(data, "firebase", required=False)
    _check_keys(
        firebase,
        "firebase",
        {
            "project_id",
            "google_web_client_id",
            "client_config",
            "service_account",
        },
    )
    firebase_project = _text(firebase, "firebase", "project_id")
    web_client_id = _text(firebase, "firebase", "google_web_client_id")
    client_config_text = _text(firebase, "firebase", "client_config")
    service_account_text = _text(firebase, "firebase", "service_account")
    firebase_fields = (
        firebase_project,
        web_client_id,
        client_config_text,
        service_account_text,
    )
    any_firebase = any(value is not None for value in firebase_fields)
    if testing and any_firebase:
        raise DeploymentError("testing profiles must not configure Firebase")
    service_account_json: str | None = None
    client_config_path: Path | None = None
    if not testing:
        if not all(value is not None for value in firebase_fields):
            raise DeploymentError(
                "Firebase configuration requires project_id, google_web_client_id,"
                " client_config and service_account together"
            )
        firebase_project = firebase_project or ""
        web_client_id = web_client_id or ""
        client_config_path = resolve_profile_path(
            client_config_text or "", base=root
        )
        service_account_path = resolve_profile_path(
            service_account_text or "", base=root
        )
        validate_google_services(
            client_config_path,
            expected_project_id=firebase_project,
            expected_web_client_id=web_client_id,
        )
        service_account_json = validate_service_account_json(
            service_account_path, expected_project_id=firebase_project
        )

    discord = _table(data, "discord", required=False)
    _check_keys(
        discord,
        "discord",
        {"enabled", "guild_id", "client_id", "public_key"},
    )
    discord_enabled = _boolean(discord, "discord", "enabled", False)
    discord_guild = _text(discord, "discord", "guild_id")
    discord_client = _text(discord, "discord", "client_id")
    discord_public = _text(discord, "discord", "public_key")
    discord_bot = secrets_values.get(DISCORD_BOT_TOKEN_KEY)
    discord_secret = secrets_values.get(DISCORD_CLIENT_SECRET_KEY)
    if testing and (
        discord_enabled or discord_bot is not None or discord_secret is not None
    ):
        raise DeploymentError(
            "testing profiles must not configure Discord credentials or enable Discord"
        )
    if discord_enabled:
        if (
            discord_guild is None
            or discord_client is None
            or discord_public is None
        ):
            raise DeploymentError(
                "enabled Discord requires [discord].guild_id, client_id and"
                " public_key"
            )
        if not discord_guild.isdigit() or not discord_client.isdigit():
            raise DeploymentError(
                "[discord].guild_id and client_id must contain digits only"
            )
        if discord_bot is None or discord_secret is None:
            raise DeploymentError(
                "enabled Discord requires DISCORD_BOT_TOKEN and"
                " DISCORD_CLIENT_SECRET in secrets.env"
            )

    if dev_login:
        if ASEC_DEV_LOGIN_SECRET_KEY not in secrets_values:
            raise DeploymentError(
                "enabled dev login requires ASEC_DEV_LOGIN_SECRET in secrets.env"
            )

    policy = _table(data, "policy", required=False)
    _check_keys(policy, "policy", {
        "privacy_notice_file", "privacy_notice_version", "trusted_proxy_cidrs",
        "festival_end_date", "retention_months",
    })
    notice_file = _text(policy, "policy", "privacy_notice_file")
    notice_version = _text(policy, "policy", "privacy_notice_version")
    if (notice_file is None) != (notice_version is None):
        raise DeploymentError("privacy notice version and file must be configured together")

    values: dict[str, str] = {
        FESTIVAL_ID_KEY: festival_id,
        FEST_NAME_KEY: festival_name,
        ALLOWED_EMAIL_DOMAIN_KEY: allowed_domain,
        "ALERT_TIME_ZONE": timezone_name,
        PRODUCTION_FLAG_KEY: "false" if testing else "true",
        API_HOST_KEY: host,
        API_PORT_KEY: str(port),
        PRODUCTION_DB_PATH_KEY: str(database_path),
        ASEC_BACKUP_DIRECTORY_KEY: str(backup_directory),
        LOG_LEVEL_KEY: log_level,
        LOG_FILE_KEY: str((logging_directory / "asec.log").resolve()),
        ASEC_DEV_LOGIN_ENABLED_KEY: "true" if dev_login else "false",
        ASEC_PUSH_PROVIDER_KEY: notifications,
        ASEC_DEPLOYMENT_ENVIRONMENT_KEY: environment,
        ASEC_PROFILE_PATH_KEY: str(profile_path),
        "READYZ_EXPECT_DELIVERY": "false" if testing else "true",
    }
    if notice_file is not None and notice_version is not None:
        values[PRIVACY_NOTICE_FILE_KEY] = str(resolve_profile_path(notice_file, base=root))
        values[PRIVACY_NOTICE_VERSION_KEY] = notice_version
    trusted_proxies = _text(policy, "policy", "trusted_proxy_cidrs")
    if trusted_proxies is not None:
        if testing:
            raise DeploymentError("testing profiles must not configure trusted proxies")
        values[API_TRUSTED_PROXY_CIDRS] = trusted_proxies
    festival_end_date = _text(policy, "policy", "festival_end_date")
    if festival_end_date is not None:
        values[FESTIVAL_END_DATE_KEY] = festival_end_date
    if "retention_months" in policy:
        values[RETENTION_MONTHS_KEY] = str(_integer(policy, "policy", "retention_months", 3))
    if allow_non_loopback:
        values[API_ALLOW_NON_LOOPBACK_KEY] = "true"
    if public_url is not None:
        values[PUBLIC_BASE_URL_KEY] = public_url
    if firebase_project is not None:
        values[FIREBASE_PROJECT_ID_KEY] = firebase_project
        values[FCM_PROJECT_ID_KEY] = firebase_project
    if service_account_json is not None:
        values[FCM_SERVICE_ACCOUNT_JSON_KEY] = service_account_json
    if discord_enabled:
        values[DISCORD_GUILD_ID_KEY] = discord_guild or ""
        values[DISCORD_CLIENT_ID_KEY] = discord_client or ""
        values[DISCORD_PUBLIC_KEY_KEY] = discord_public or ""
        values[DISCORD_BOT_TOKEN_KEY] = discord_bot or ""
        values[DISCORD_CLIENT_SECRET_KEY] = discord_secret or ""
    for key, value in secrets_values.items():
        if key == API_RATE_LIMIT_HMAC_KEY:
            values[key] = value
        elif key == ASEC_DEV_LOGIN_SECRET_KEY and dev_login:
            values[key] = value

    config = Config(values)
    # Validate through the existing loaders so profile and env share one schema.
    try:
        load_fest_settings(config)
        load_festival_id(config)
        load_api_settings(config)
        load_logging_settings(config)
        load_discord_integration_settings(config)
        load_dev_login_settings(config)
        load_push_provider(config)
        load_retention_settings(config)
        load_trusted_proxy_cidrs(config)
        ai_settings = load_ai_settings(config)
        if ai_settings.mode != "OFF":
            raise DeploymentError("AI configuration is not allowed in profiles")
    except ConfigError as error:
        raise DeploymentError(str(error)) from error

    return DeploymentProfile(
        path=profile_path,
        root=root,
        environment=environment,
        festival_id=festival_id,
        festival_name=festival_name,
        database_path=database_path,
        backup_directory=backup_directory,
        logging_directory=logging_directory,
        notifications=notifications,
        dev_login=dev_login,
        config=config,
        google_web_client_id=web_client_id,
        android_firebase_path=client_config_path,
    )


def firebase_verifier_available() -> bool:
    """Return whether the Firebase Google token verifier can be imported."""
    try:
        import google.auth.transport.requests  # noqa: F401
        import google.oauth2.id_token  # noqa: F401
    except Exception:  # noqa: BLE001 - missing optional dependency is reported
        return False
    return True


def require_firebase_verifier() -> None:
    """Refuse a production profile when ``google-auth`` is not importable."""
    if not firebase_verifier_available():
        raise DeploymentError(
            "Firebase Google token verifier dependency is unavailable;"
            " install the api extra"
        )


def _doctor_checks(
    profile_path: Path, environ: Mapping[str, str]
) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []
    try:
        profile = load_deployment_profile(profile_path, environ=environ)
    except (DeploymentError, ConfigError) as error:
        checks.append(("profile", False, str(error)))
        return checks
    checks.append(("profile", True, "valid"))
    checks.extend((
        ("festival-edition", True, profile.festival_id),
        ("environment", True, f"{profile.environment} / {profile.provenance}"),
        ("firebase-auth", True, "configured" if profile.google_web_client_id else "offline"),
        ("fcm", True, profile.notifications),
        ("android-config", True,
         "Firebase matched" if profile.android_firebase_path else "offline"),
        ("discord", True,
         "configured" if profile.config.get(DISCORD_GUILD_ID_KEY) else "disabled"),
    ))
    missing = [name for name in ("fastapi", "uvicorn") if find_spec(name) is None]
    checks.append(("dependencies", not missing, ", ".join(missing) or "available"))

    try:
        from backend.config import load_source_rate_limit_settings

        load_source_rate_limit_settings(profile.config)
        checks.append(("secrets", True, "required settings present"))
    except ConfigError as error:
        checks.append(("secrets", False, str(error)))

    if profile.environment != ENVIRONMENT_TESTING:
        try:
            require_firebase_verifier()
            checks.append(("firebase-verifier", True, "available"))
        except DeploymentError as error:
            checks.append(("firebase-verifier", False, str(error)))
    else:
        checks.append(
            (
                "firebase-verifier",
                True,
                (
                    "available"
                    if firebase_verifier_available()
                    else "not required for simulated testing"
                ),
            )
        )

    database_exists = profile.database_path.is_file()
    checks.append(
        ("database-file", database_exists,
         f"{'present' if database_exists else 'missing'}: {profile.database_path}")
    )
    if not database_exists:
        return checks

    import sqlite3

    from backend.db.identity import IdentityError, check_profile_database, read_identity
    from backend.db.migrations import MigrationError, schema_is_current
    from backend.system_control import read_state

    connection: sqlite3.Connection | None = None
    try:
        # SQLite may create -wal/-shm sidecars when opening a WAL database in
        # read-only mode. When the database is quiescent (no sidecars exist),
        # immutable mode keeps doctor strictly free of filesystem side effects.
        wal = profile.database_path.with_name(profile.database_path.name + "-wal")
        shm = profile.database_path.with_name(profile.database_path.name + "-shm")
        uri = profile.database_path.resolve().as_uri() + "?mode=ro"
        if not wal.exists() and not shm.exists():
            uri += "&immutable=1"
        connection = sqlite3.connect(uri, uri=True, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        try:
            current = schema_is_current(connection)
        except MigrationError:
            current = False
        checks.append(
            (
                "database-schema",
                current,
                "current" if current else "pending or inconsistent migrations",
            )
        )
        try:
            identity = read_identity(connection) if current else None
            check_profile_database(profile, identity)
        except IdentityError as error:
            checks.append(("database-identity", False, error.code))
        else:
            checks.append(("database-identity", True, "matches profile"))
        try:
            state = read_state(connection)
            paused_text = (
                "delivery paused" if state.delivery_paused else "delivery resumed"
            )
            checks.append(("system-state", True, paused_text))
        except sqlite3.Error:
            checks.append(("system-state", False, "could not be read"))
    except sqlite3.Error:
        checks.append(("database-schema", False, "database could not be opened"))
    finally:
        if connection is not None:
            connection.close()

    backup_ok = profile.backup_directory.is_dir() and os.access(profile.backup_directory, os.W_OK)
    logging_ok = (
        profile.logging_directory.is_dir() and os.access(profile.logging_directory, os.W_OK)
    )
    checks.append(
        (
            "storage-directories",
            backup_ok and logging_ok,
            "ready" if backup_ok and logging_ok else "missing or unwritable backup/log directory",
        )
    )
    return checks


def run_doctor(
    profile_path: str | Path,
    *,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Run read-only sanitized checks; return 0 only when none failed."""
    source = os.environ if environ is None else environ
    checks = _doctor_checks(Path(profile_path), source)
    passed = sum(1 for _, ok, _ in checks if ok)
    failed = len(checks) - passed
    print(f"doctor: {passed} passed, {failed} failed")
    for name, ok, detail in checks:
        print(f"  {name:<20}{'PASS' if ok else 'FAIL':<6}{detail}")
    return 0 if failed == 0 else 1


def _write_new_file(path: Path, text: str, *, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = 0o600 if private else 0o644
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError as error:
        raise DeploymentError(f"refusing to overwrite existing file: {path.name}") from error


def init_deployment(root: str | Path, edition_id: str) -> list[Path]:
    """Scaffold a new production deployment directory without overwriting."""
    base = Path(root).resolve()
    if not _EDITION_ID.fullmatch(edition_id):
        raise DeploymentError(
            "--id must be a lowercase identifier of 1-64 characters"
        )
    repo = Path(__file__).resolve().parent.parent
    if base == repo or base.is_relative_to(repo):
        raise DeploymentError("deployment root must be outside the repository")
    deployment = base / "deployments" / edition_id
    if deployment.exists() and any(deployment.iterdir()):
        raise DeploymentError(
            "refusing to overwrite an existing deployment directory"
        )
    created: list[Path] = []
    for directory in (
        base / "shared" / "firebase",
        deployment / "data",
        deployment / "backups",
        deployment / "logs",
        deployment / "roster",
    ):
        directory.mkdir(parents=True, exist_ok=True)
        created.append(directory)

    profile_text = f"""# ASEC deployment profile for edition {edition_id}.
# Fill in real public configuration values; secrets belong in secrets.env.
[festival]
id = "{edition_id}"
name = "{edition_id}"
environment = "production"
timezone = "Asia/Kolkata"
allowed_email_domain = "example.edu.in"

[backend]
host = "127.0.0.1"
port = 8765
# public_url = "https://asec.example.edu"

[database]
path = "data/asec.db"
backup_directory = "backups"

[firebase]
project_id = ""
google_web_client_id = ""
client_config = "../../shared/firebase/google-services.json"
service_account = "../../shared/firebase/service-account.json"

[discord]
enabled = false

[modules]
ai = false
notifications = "fcm"
dev_login = false

[logging]
directory = "logs"
level = "INFO"
"""
    profile_path = deployment / PROFILE_FILENAME
    _write_new_file(profile_path, profile_text)
    created.append(profile_path)
    hmac_key = secrets.token_hex(32)
    secrets_text = (
        "# ASEC deployment secrets. Keep this file private (mode 600).\n"
        f"{API_RATE_LIMIT_HMAC_KEY}={hmac_key}\n"
        "# DISCORD_BOT_TOKEN=\n"
        "# DISCORD_CLIENT_SECRET=\n"
    )
    secrets_path = deployment / SECRETS_FILENAME
    _write_new_file(secrets_path, secrets_text, private=True)
    created.append(secrets_path)
    return created
