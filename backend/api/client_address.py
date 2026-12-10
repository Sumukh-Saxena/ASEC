"""Resolve an API client IP without implicitly trusting forwarding headers."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
from collections.abc import Sequence

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
MAX_FORWARDED_FOR_BYTES = 2048
MAX_FORWARDED_HOPS = 32


class ClientAddressError(ValueError):
    """The trusted proxy supplied an unusable client-address chain."""


def _canonical_ip(address: IPAddress) -> IPAddress:
    mapped = address.ipv4_mapped if isinstance(address, ipaddress.IPv6Address) else None
    return mapped if mapped is not None else address


def canonical_client_address(address: IPAddress) -> str:
    """Return a stable textual form, merging IPv4-mapped IPv6 with IPv4."""
    return str(_canonical_ip(address))


def resolve_client_address(
    peer_ip: str | None,
    forwarded_for: str | None,
    *,
    trusted_proxies: Sequence[IPNetwork],
) -> IPAddress:
    """Resolve the socket peer or a validated X-Forwarded-For chain.

    Forwarding data is ignored completely unless the direct socket peer is in
    the explicit trusted-proxy list. For trusted peers, the chain is walked
    right-to-left, removing trusted hops until the first untrusted client.
    """
    if peer_ip is None:
        raise ClientAddressError("missing direct peer address")
    try:
        peer = _canonical_ip(ipaddress.ip_address(peer_ip.strip()))
    except ValueError as error:
        raise ClientAddressError("invalid direct peer address") from error
    if not _is_trusted(peer, trusted_proxies):
        return peer
    if forwarded_for is None or forwarded_for.strip() == "":
        raise ClientAddressError("trusted proxy did not supply X-Forwarded-For")
    if len(forwarded_for.encode("latin-1", errors="replace")) > MAX_FORWARDED_FOR_BYTES:
        raise ClientAddressError("X-Forwarded-For is too long")
    parts = [part.strip() for part in forwarded_for.split(",")]
    if len(parts) > MAX_FORWARDED_HOPS or any(part == "" for part in parts):
        raise ClientAddressError("invalid X-Forwarded-For chain")
    try:
        chain = [_canonical_ip(ipaddress.ip_address(part)) for part in parts]
    except ValueError as error:
        raise ClientAddressError("invalid X-Forwarded-For address") from error

    current = peer
    for candidate in reversed(chain):
        if not _is_trusted(current, trusted_proxies):
            break
        current = candidate
    else:
        if _is_trusted(current, trusted_proxies):
            raise ClientAddressError("X-Forwarded-For has no untrusted client hop")
    return current


def _is_trusted(address: IPAddress, networks: Sequence[IPNetwork]) -> bool:
    return any(
        address.version == network.version and address in network
        for network in networks
    )


def address_hmac(address: IPAddress, key: str) -> str:
    """Return a domain-separated HMAC-SHA256 digest; never persist the IP text."""
    canonical = _canonical_ip(address)
    message = b"ASEC source rate limit v1\0" + canonical.packed
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()
