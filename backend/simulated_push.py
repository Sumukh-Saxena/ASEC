"""Test-only simulated ``PushSender`` for the managed testing environment (Slice C).

Implements the existing :class:`backend.notification_delivery.PushSender`
protocol so the real notification tables, recipients, inbox and read state are
exercised, while no network request is made and no FCM credentials are loaded.
It refuses construction when production is configured, and the CLI refuses
simulated delivery unless the database identity is synthetic testing.
"""

from __future__ import annotations

import hashlib

from backend.fcm_sender import PushProviderNotConfigured


class SimulatedPushSender:
    """Deterministic in-process provider: no network, no secrets, no logging."""

    def __init__(self, *, production: bool = False) -> None:
        if production:
            raise PushProviderNotConfigured(
                "simulated push delivery is disabled in production"
            )
        self._sent = 0

    def __repr__(self) -> str:
        return f"SimulatedPushSender(sent={self._sent})"

    def preflight(self) -> None:
        """Nothing external to prove; credentials are intentionally not used."""
        return None

    def send(
        self,
        *,
        token: str,
        title: str,
        body: str,
        deep_link: str | None,
        collapse_key: str,
    ) -> str | None:
        """Accept one notification without network; return a synthetic id."""
        self._sent += 1
        # Derive an opaque message id without storing or logging any content.
        digest = hashlib.sha256(

                token.encode("utf-8")
                + b"\0"
                + collapse_key.encode("utf-8")
                + b"\0"
                + title.encode("utf-8")
                + b"\0"
                + body.encode("utf-8")
                + b"\0"
                + (deep_link or "").encode("utf-8")

        ).hexdigest()[:16]
        return f"simulated:{self._sent}:{digest}"
