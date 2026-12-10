"""S8 source address parsing: forwarded values are trusted only by peer allowlist."""

from ipaddress import ip_address, ip_network

import pytest

from backend.api.client_address import (
    ClientAddressError,
    address_hmac,
    canonical_client_address,
    resolve_client_address,
)


def test_untrusted_peer_cannot_spoof_forwarded_for() -> None:
    result = resolve_client_address(
        "198.51.100.20", "203.0.113.90", trusted_proxies=()
    )
    assert result == ip_address("198.51.100.20")


def test_trusted_proxy_chain_uses_nearest_untrusted_hop() -> None:
    trusted = (ip_network("198.51.100.0/24"), ip_network("203.0.113.0/24"))
    result = resolve_client_address(
        "203.0.113.10",
        "192.0.2.45, 198.51.100.8",
        trusted_proxies=trusted,
    )
    assert result == ip_address("192.0.2.45")


def test_spoofed_leftmost_chain_entry_cannot_override_proxy_appended_client() -> None:
    trusted = (ip_network("198.51.100.0/24"), ip_network("203.0.113.0/24"))
    result = resolve_client_address(
        "203.0.113.10",
        "6.6.6.6, 192.0.2.45, 198.51.100.8",
        trusted_proxies=trusted,
    )
    assert result == ip_address("192.0.2.45")


@pytest.mark.parametrize("forwarded", [None, "", "unknown", "192.0.2.1, invalid"])
def test_trusted_peer_with_missing_or_malformed_forwarding_fails_closed(
    forwarded: str | None,
) -> None:
    with pytest.raises(ClientAddressError):
        resolve_client_address(
            "203.0.113.10",
            forwarded,
            trusted_proxies=(ip_network("203.0.113.0/24"),),
        )


def test_ipv4_ipv6_and_ipv4_mapped_ipv6_have_canonical_forms() -> None:
    assert canonical_client_address(ip_address("192.0.2.5")) == "192.0.2.5"
    assert canonical_client_address(ip_address("2001:0db8::5")) == "2001:db8::5"
    assert canonical_client_address(ip_address("::ffff:192.0.2.5")) == "192.0.2.5"


def test_address_hmac_is_stable_and_does_not_contain_the_address() -> None:
    first = address_hmac(ip_address("192.0.2.5"), "synthetic-stable-test-key")
    second = address_hmac(ip_address("::ffff:192.0.2.5"), "synthetic-stable-test-key")
    assert first == second
    assert "192.0.2.5" not in first
    assert len(first) == 64


def test_configured_proxy_networks_are_strictly_validated() -> None:
    from backend.config import Config, ConfigError, load_trusted_proxy_cidrs

    networks = load_trusted_proxy_cidrs(
        Config({"API_TRUSTED_PROXY_CIDRS": "127.0.0.1/32,2001:db8::/48"})
    )
    assert [str(network) for network in networks] == ["127.0.0.1/32", "2001:db8::/48"]
    assert load_trusted_proxy_cidrs(Config({})) == ()
    with pytest.raises(ConfigError):
        load_trusted_proxy_cidrs(Config({"API_TRUSTED_PROXY_CIDRS": "*"}))


def test_hmac_key_is_required_and_never_generated() -> None:
    from backend.config import Config, ConfigError, load_source_rate_limit_settings

    with pytest.raises(ConfigError, match="API_RATE_LIMIT_HMAC_KEY"):
        load_source_rate_limit_settings(Config({}))
    with pytest.raises(ConfigError, match="at least 32 bytes"):
        load_source_rate_limit_settings(Config({"API_RATE_LIMIT_HMAC_KEY": "short"}))
