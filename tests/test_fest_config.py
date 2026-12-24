"""Tests for reusable per-fest configuration (Slice 0; NFR-MNT-01, NFR-SEC-01/06)."""

from __future__ import annotations

import pytest

from backend.config import (
    ALLOWED_EMAIL_DOMAIN_KEY,
    ASEC_DEV_LOGIN_ENABLED_KEY,
    ASEC_DEV_LOGIN_SECRET_KEY,
    DEFAULT_DISCORD_OAUTH_STATE_TTL_SECONDS,
    DISCORD_CLIENT_ID_KEY,
    DISCORD_CLIENT_SECRET_KEY,
    DISCORD_GUILD_ID_KEY,
    DISCORD_OAUTH_STATE_TTL_KEY,
    DISCORD_PUBLIC_KEY_KEY,
    FEST_NAME_KEY,
    FIREBASE_PROJECT_ID_KEY,
    PRODUCTION_FLAG_KEY,
    PUBLIC_BASE_URL_KEY,
    Config,
    ConfigError,
    is_secret_key,
    load_dev_login_settings,
    load_discord_integration_settings,
    load_fest_settings,
)


class TestFestSettings:
    def test_defaults_have_no_hardcoded_fest_values(self) -> None:
        settings = load_fest_settings(Config({}))
        assert settings.fest_name is None
        assert settings.allowed_email_domain is None
        assert settings.public_base_url is None
        assert settings.firebase_project_id is None

    def test_normalizes_domain_and_strips_trailing_slash(self) -> None:
        settings = load_fest_settings(
            Config(
                {
                    FEST_NAME_KEY: "  Example Fest 2027  ",
                    ALLOWED_EMAIL_DOMAIN_KEY: "  EXAMPLE.EDU.IN ",
                    PUBLIC_BASE_URL_KEY: "https://asec.example.edu.in/",
                    FIREBASE_PROJECT_ID_KEY: " example-fest-prod ",
                }
            )
        )
        assert settings.fest_name == "Example Fest 2027"
        assert settings.allowed_email_domain == "example.edu.in"
        assert settings.public_base_url == "https://asec.example.edu.in"
        assert settings.firebase_project_id == "example-fest-prod"

    @pytest.mark.parametrize(
        "bad_domain",
        ["@example.edu", "example", "bad domain.edu", "a/b.edu", "a@b.edu"],
    )
    def test_rejects_invalid_email_domain(self, bad_domain: str) -> None:
        with pytest.raises(ConfigError):
            load_fest_settings(Config({ALLOWED_EMAIL_DOMAIN_KEY: bad_domain}))

    @pytest.mark.parametrize(
        "bad_url",
        [
            "asec.example.edu",
            "ftp://asec.example.edu",
            "https://asec.example.edu?x=1",
            "https://asec.example.edu#frag",
            "https://",
        ],
    )
    def test_rejects_invalid_public_base_url(self, bad_url: str) -> None:
        with pytest.raises(ConfigError):
            load_fest_settings(Config({PUBLIC_BASE_URL_KEY: bad_url}))

    def test_production_requires_https_public_base_url(self) -> None:
        with pytest.raises(ConfigError):
            load_fest_settings(
                Config(
                    {
                        PRODUCTION_FLAG_KEY: "true",
                        PUBLIC_BASE_URL_KEY: "http://asec.example.edu",
                    }
                )
            )

    def test_non_production_allows_http_public_base_url(self) -> None:
        settings = load_fest_settings(
            Config({PUBLIC_BASE_URL_KEY: "http://127.0.0.1:8000/"})
        )
        assert settings.public_base_url == "http://127.0.0.1:8000"


class TestDiscordIntegrationSettings:
    def test_defaults(self) -> None:
        settings = load_discord_integration_settings(Config({}))
        assert settings.guild_id is None
        assert settings.client_id is None
        assert settings.client_secret is None
        assert settings.public_key is None
        assert settings.oauth_state_ttl_seconds == DEFAULT_DISCORD_OAUTH_STATE_TTL_SECONDS
        assert settings.oauth_state_ttl_seconds == 600

    def test_valid_values(self) -> None:
        key = "a" * 64
        settings = load_discord_integration_settings(
            Config(
                {
                    DISCORD_GUILD_ID_KEY: "123456789012345678",
                    DISCORD_CLIENT_ID_KEY: "987654321098765432",
                    DISCORD_CLIENT_SECRET_KEY: "synthetic-secret-value",
                    DISCORD_PUBLIC_KEY_KEY: key.upper(),
                    DISCORD_OAUTH_STATE_TTL_KEY: "300",
                }
            )
        )
        assert settings.guild_id == "123456789012345678"
        assert settings.client_id == "987654321098765432"
        assert settings.client_secret == "synthetic-secret-value"
        assert settings.public_key == key
        assert settings.oauth_state_ttl_seconds == 300

    @pytest.mark.parametrize("bad_id", ["abc", "123-456", "-123"])
    def test_rejects_non_numeric_guild_id(self, bad_id: str) -> None:
        with pytest.raises(ConfigError):
            load_discord_integration_settings(Config({DISCORD_GUILD_ID_KEY: bad_id}))

    @pytest.mark.parametrize("bad_key", ["too-short", "z" * 64, "a" * 63])
    def test_rejects_invalid_public_key(self, bad_key: str) -> None:
        with pytest.raises(ConfigError):
            load_discord_integration_settings(Config({DISCORD_PUBLIC_KEY_KEY: bad_key}))

    @pytest.mark.parametrize("bad_ttl", ["0", "-10", "ten"])
    def test_rejects_invalid_oauth_state_ttl(self, bad_ttl: str) -> None:
        with pytest.raises(ConfigError):
            load_discord_integration_settings(Config({DISCORD_OAUTH_STATE_TTL_KEY: bad_ttl}))


class TestDevLoginSettings:
    def test_default_is_disabled(self) -> None:
        settings = load_dev_login_settings(Config({}))
        assert settings.enabled is False
        assert settings.secret is None

    def test_refused_in_production(self) -> None:
        with pytest.raises(ConfigError):
            load_dev_login_settings(
                Config(
                    {
                        PRODUCTION_FLAG_KEY: "true",
                        ASEC_DEV_LOGIN_ENABLED_KEY: "true",
                        ASEC_DEV_LOGIN_SECRET_KEY: "synthetic-dev-secret",
                    }
                )
            )

    def test_enabled_requires_secret(self) -> None:
        with pytest.raises(ConfigError):
            load_dev_login_settings(Config({ASEC_DEV_LOGIN_ENABLED_KEY: "true"}))
        with pytest.raises(ConfigError):
            load_dev_login_settings(
                Config(
                    {
                        ASEC_DEV_LOGIN_ENABLED_KEY: "true",
                        ASEC_DEV_LOGIN_SECRET_KEY: "   ",
                    }
                )
            )

    def test_enabled_with_secret_in_non_production(self) -> None:
        settings = load_dev_login_settings(
            Config(
                {
                    PRODUCTION_FLAG_KEY: "false",
                    ASEC_DEV_LOGIN_ENABLED_KEY: "true",
                    ASEC_DEV_LOGIN_SECRET_KEY: "synthetic-dev-secret",
                }
            )
        )
        assert settings.enabled is True
        assert settings.secret == "synthetic-dev-secret"

    def test_secret_keys_are_marked_and_redacted(self) -> None:
        assert is_secret_key(DISCORD_CLIENT_SECRET_KEY)
        assert is_secret_key(DISCORD_PUBLIC_KEY_KEY)
        assert is_secret_key(ASEC_DEV_LOGIN_SECRET_KEY)
        cfg = Config(
            {
                DISCORD_CLIENT_SECRET_KEY: "do-not-leak-1",
                ASEC_DEV_LOGIN_SECRET_KEY: "do-not-leak-2",
            }
        )
        public = cfg.as_public_dict()
        assert public[DISCORD_CLIENT_SECRET_KEY] == "<redacted>"
        assert public[ASEC_DEV_LOGIN_SECRET_KEY] == "<redacted>"
        assert "do-not-leak-1" not in repr(cfg)
        assert "do-not-leak-2" not in repr(cfg)
