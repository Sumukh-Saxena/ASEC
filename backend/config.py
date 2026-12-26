"""Environment-based configuration for ASEC (Phase 0 foundation).

Values are read from the process environment, not from committed files. Diagnostic
output (``repr``, ``str`` and :meth:`Config.as_public_dict`) exposes configuration
key names only and never a configured value, so a config object is safe to log.
Actual values are available only through :meth:`Config.get` and
:meth:`Config.require`. This is a foundation only; it does not load ``.env`` or
implement any domain configuration.
"""

from __future__ import annotations

import calendar
import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlsplit

_SECRET_MARKERS = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "PWD",
    "KEY",
    "DSN",
    "PHONE",
    "OTP",
)

_REDACTED = "<redacted>"


class ConfigError(Exception):
    """Raised when required configuration is missing or invalid."""


def is_secret_key(name: str) -> bool:
    """Return True when an environment variable name looks like a secret."""
    upper = name.upper()
    return any(marker in upper for marker in _SECRET_MARKERS)


class Config:
    """Read-only view over a mapping of configuration values.

    Diagnostic output (``repr``, ``str``, :meth:`as_public_dict`) reports key names
    only. Values are exposed solely by :meth:`get` and :meth:`require`, so callers
    decide what is safe to reveal.
    """

    def __init__(self, values: Mapping[str, str]) -> None:
        self._values: dict[str, str] = dict(values)

    def get(self, name: str, default: str | None = None) -> str | None:
        return self._values.get(name, default)

    def require(self, name: str) -> str:
        value = self._values.get(name)
        if value is None or value.strip() == "":
            raise ConfigError(f"Required configuration '{name}' is missing or empty")
        return value

    def as_public_dict(self) -> dict[str, str]:
        """Return the configuration key names with every value redacted.

        No configured value is ever included, regardless of the key's name, so the
        result is safe for logging and diagnostics.
        """
        return {key: _REDACTED for key in self._values}

    def __repr__(self) -> str:
        return f"Config({self.as_public_dict()!r})"

    __str__ = __repr__


def load_config(environ: Mapping[str, str] | None = None) -> Config:
    """Build a :class:`Config` from the given mapping (defaults to ``os.environ``)."""
    source = os.environ if environ is None else environ
    return Config(dict(source))


#: The explicit production switch. Development-only behaviour (the console OTP
#: sender, ``seed-fake``) refuses to run when this is true. It is configuration
#: so a deployment states its mode instead of relying on a code branch.
PRODUCTION_FLAG_KEY = "ASEC_PRODUCTION"


def load_production_flag(config: Config) -> bool:
    """Return the validated production switch (default false)."""
    return _boolean(config, PRODUCTION_FLAG_KEY, default=False)


#: W8a owner decision: a successful live poll authorizes the group clock only
#: to the poll instant minus this safety margin, so closure never runs ahead of
#: a page that has not been fetched and committed yet.
DEFAULT_POLL_SAFETY_MARGIN_SECONDS = 2.0

#: W8b owner decision: consecutive failed polls for one group before an alert
#: is raised. The first failures are retries; repeated failures need an
#: operator. The value is configuration (A10), never a call-site constant.
DEFAULT_POLL_ALERT_AFTER_FAILURES = 5


@dataclass(frozen=True)
class WorkerSettings:
    """Validated worker-loop timing (O9-3, NFR-MNT-01).

    Defaults are the owner-approved values: a 2 s interval with a 1-60 s
    exponential backoff after a failed tick. ``poll_safety_margin_seconds``
    (W8a) is the delay between a successful poll instant and the clock
    boundary it authorizes; it may be zero but never negative.
    ``poll_alert_after_failures`` (W8b) is the consecutive-failure threshold
    for one group's poll alert. Every value is configuration, never a
    hard-coded constant at the call site.
    """

    interval_seconds: float = 2.0
    backoff_min_seconds: float = 1.0
    backoff_max_seconds: float = 60.0
    poll_safety_margin_seconds: float = DEFAULT_POLL_SAFETY_MARGIN_SECONDS
    poll_alert_after_failures: int = DEFAULT_POLL_ALERT_AFTER_FAILURES


#: Configuration keys read by :func:`load_worker_settings`.
WORKER_INTERVAL_KEY = "WORKER_INTERVAL_SECONDS"
WORKER_BACKOFF_MIN_KEY = "WORKER_BACKOFF_MIN_SECONDS"
WORKER_BACKOFF_MAX_KEY = "WORKER_BACKOFF_MAX_SECONDS"
POLL_SAFETY_MARGIN_KEY = "POLL_SAFETY_MARGIN_SECONDS"
POLL_ALERT_AFTER_FAILURES_KEY = "POLL_ALERT_AFTER_FAILURES"


def load_worker_settings(config: Config) -> WorkerSettings:
    """Build :class:`WorkerSettings` from optional configuration overrides.

    Absent or blank values keep the O9-3 defaults. A value that is not a
    positive number, or a maximum backoff below the minimum, raises
    :class:`ConfigError` before the worker starts — invalid timing is never
    clamped silently.
    """
    defaults = WorkerSettings()
    interval = _positive_float(
        config, WORKER_INTERVAL_KEY, defaults.interval_seconds
    )
    backoff_min = _positive_float(
        config, WORKER_BACKOFF_MIN_KEY, defaults.backoff_min_seconds
    )
    backoff_max = _positive_float(
        config, WORKER_BACKOFF_MAX_KEY, defaults.backoff_max_seconds
    )
    if backoff_max < backoff_min:
        raise ConfigError(
            f"{WORKER_BACKOFF_MAX_KEY} must be at least {WORKER_BACKOFF_MIN_KEY}"
            f" ({backoff_min}), got {backoff_max}"
        )
    return WorkerSettings(
        interval_seconds=interval,
        backoff_min_seconds=backoff_min,
        backoff_max_seconds=backoff_max,
        poll_safety_margin_seconds=_non_negative_float(
            config,
            POLL_SAFETY_MARGIN_KEY,
            defaults.poll_safety_margin_seconds,
        ),
        poll_alert_after_failures=_positive_int(
            config,
            POLL_ALERT_AFTER_FAILURES_KEY,
            defaults.poll_alert_after_failures,
        ),
    )


#: Health window and alert thresholds (plan §4.6.4/§4.6.5). Every value is
#: configuration (A10), never a call-site constant. Defaults are operator
#: starting points for a festival day, not SRS values.
DEFAULT_ALERT_HEALTH_WINDOW_MINUTES = 15
DEFAULT_ALERT_OLDEST_BUCKET_SECONDS = 900
DEFAULT_ALERT_UNKNOWN_SENDER_COUNT = 10
DEFAULT_ALERT_UNMAPPED_COUNT = 10
DEFAULT_ALERT_SILENT_GROUP_MINUTES = 30
DEFAULT_ALERT_DELIVERY_FAILURE_COUNT = 10
DEFAULT_ALERT_EVENT_HOURS_START = "08:00"
DEFAULT_ALERT_EVENT_HOURS_END = "23:00"

ALERT_HEALTH_WINDOW_KEY = "ALERT_HEALTH_WINDOW_MINUTES"
ALERT_OLDEST_BUCKET_KEY = "ALERT_OLDEST_BUCKET_SECONDS"
ALERT_UNKNOWN_SENDER_KEY = "ALERT_UNKNOWN_SENDER_COUNT"
ALERT_UNMAPPED_KEY = "ALERT_UNMAPPED_COUNT"
ALERT_SILENT_GROUP_KEY = "ALERT_SILENT_GROUP_MINUTES"
ALERT_DELIVERY_FAILURE_KEY = "ALERT_DELIVERY_FAILURE_COUNT"
ALERT_EVENT_HOURS_START_KEY = "ALERT_EVENT_HOURS_START"
ALERT_EVENT_HOURS_END_KEY = "ALERT_EVENT_HOURS_END"
ALERT_TIME_ZONE_KEY = "ALERT_TIME_ZONE"


@dataclass(frozen=True)
class AlertSettings:
    """Validated health-window and alert thresholds (plan §4.6.4/§4.6.5).

    Event hours are stored as minutes after local midnight in
    ``event_time_zone`` so a comparison never parses text. A window whose start
    is after its end spans midnight (for example 20:00-02:00). An unknown zone
    is refused at load time; it is never silently treated as UTC.
    """

    health_window_minutes: int = DEFAULT_ALERT_HEALTH_WINDOW_MINUTES
    oldest_bucket_alert_seconds: int = DEFAULT_ALERT_OLDEST_BUCKET_SECONDS
    unknown_sender_alert_count: int = DEFAULT_ALERT_UNKNOWN_SENDER_COUNT
    unmapped_alert_count: int = DEFAULT_ALERT_UNMAPPED_COUNT
    silent_group_alert_minutes: int = DEFAULT_ALERT_SILENT_GROUP_MINUTES
    delivery_failure_alert_count: int = DEFAULT_ALERT_DELIVERY_FAILURE_COUNT
    event_hours_start_minutes: int = 8 * 60
    event_hours_end_minutes: int = 23 * 60
    event_time_zone: str = "Asia/Kolkata"


def load_alert_settings(config: Config) -> AlertSettings:
    """Build :class:`AlertSettings`; invalid values are rejected, never clamped."""
    from backend.timezones import resolve_time_zone

    defaults = AlertSettings()
    time_zone = config.get(ALERT_TIME_ZONE_KEY)
    zone_name = (
        defaults.event_time_zone
        if time_zone is None or time_zone.strip() == ""
        else time_zone.strip()
    )
    if resolve_time_zone(zone_name) is None:
        raise ConfigError(f"{ALERT_TIME_ZONE_KEY} is not a known time zone")
    return AlertSettings(
        health_window_minutes=_positive_int(
            config, ALERT_HEALTH_WINDOW_KEY, defaults.health_window_minutes
        ),
        oldest_bucket_alert_seconds=_positive_int(
            config, ALERT_OLDEST_BUCKET_KEY, defaults.oldest_bucket_alert_seconds
        ),
        unknown_sender_alert_count=_positive_int(
            config, ALERT_UNKNOWN_SENDER_KEY, defaults.unknown_sender_alert_count
        ),
        unmapped_alert_count=_positive_int(
            config, ALERT_UNMAPPED_KEY, defaults.unmapped_alert_count
        ),
        silent_group_alert_minutes=_positive_int(
            config, ALERT_SILENT_GROUP_KEY, defaults.silent_group_alert_minutes
        ),
        delivery_failure_alert_count=_positive_int(
            config, ALERT_DELIVERY_FAILURE_KEY, defaults.delivery_failure_alert_count
        ),
        event_hours_start_minutes=_clock_minutes(
            config, ALERT_EVENT_HOURS_START_KEY, defaults.event_hours_start_minutes
        ),
        event_hours_end_minutes=_clock_minutes(
            config, ALERT_EVENT_HOURS_END_KEY, defaults.event_hours_end_minutes
        ),
        event_time_zone=zone_name,
    )


def _clock_minutes(config: Config, name: str, default: int) -> int:
    """Parse ``HH:MM`` (24-hour) into minutes after local midnight."""
    raw = config.get(name)
    if raw is None or raw.strip() == "":
        return default
    text = raw.strip()
    parts = text.split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise ConfigError(f"{name} must be HH:MM (24-hour), got {raw!r}")
    hours, minutes = int(parts[0]), int(parts[1])
    if hours > 23 or minutes > 59:
        raise ConfigError(f"{name} must be HH:MM (24-hour), got {raw!r}")
    return hours * 60 + minutes


def _non_negative_float(config: Config, name: str, default: float) -> float:
    raw = config.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError as error:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from error
    if not value >= 0:
        raise ConfigError(f"{name} must be non-negative, got {raw!r}")
    return value


def _positive_float(config: Config, name: str, default: float) -> float:
    raw = config.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError as error:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from error
    if not value > 0:
        raise ConfigError(f"{name} must be positive, got {raw!r}")
    return value


#: O9-6 owner-approved defaults for oversize-bucket partitioning (FR-BKT-11):
#: 40 relevance messages and 20 proposal candidates per part. The values are
#: configuration, not SRS numbers; they are revisited after the Phase 10
#: benchmark. A configured limit is never a reason to cut a message.
DEFAULT_RELEVANCE_MAX_MESSAGES_PER_CALL = 40
DEFAULT_PROPOSAL_MAX_CANDIDATES_PER_CALL = 20

#: Configuration keys read by :func:`load_part_settings`.
RELEVANCE_MAX_MESSAGES_KEY = "RELEVANCE_MAX_MESSAGES_PER_CALL"
PROPOSAL_MAX_CANDIDATES_KEY = "PROPOSAL_MAX_CANDIDATES_PER_CALL"


@dataclass(frozen=True)
class PartSettings:
    """Validated per-call part sizes for the two AI stages (FR-BKT-11).

    One part size per stage: relevance partitions a bucket's messages,
    proposals partition the candidate set. Both are positive integers, passed
    explicitly into the passes so a run is reproducible from its configuration.
    """

    relevance_max_messages_per_call: int = DEFAULT_RELEVANCE_MAX_MESSAGES_PER_CALL
    proposal_max_candidates_per_call: int = DEFAULT_PROPOSAL_MAX_CANDIDATES_PER_CALL


def load_part_settings(config: Config) -> PartSettings:
    """Build :class:`PartSettings` from optional configuration overrides.

    Absent or blank values keep the O9-6 defaults. A value that is not a
    positive integer raises :class:`ConfigError` before any pass runs — an
    invalid limit is never clamped silently (NFR-MNT-01).
    """
    defaults = PartSettings()
    return PartSettings(
        relevance_max_messages_per_call=_positive_int(
            config,
            RELEVANCE_MAX_MESSAGES_KEY,
            defaults.relevance_max_messages_per_call,
        ),
        proposal_max_candidates_per_call=_positive_int(
            config,
            PROPOSAL_MAX_CANDIDATES_KEY,
            defaults.proposal_max_candidates_per_call,
        ),
    )


def _positive_int(config: Config, name: str, default: int) -> int:
    raw = config.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError as error:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from error
    if value < 1:
        raise ConfigError(f"{name} must be positive, got {raw!r}")
    return value


def _bounded_int(
    config: Config, name: str, default: int, *, minimum: int, maximum: int
) -> int:
    value = _positive_int(config, name, default)
    if value < minimum or value > maximum:
        raise ConfigError(
            f"{name} must be between {minimum} and {maximum}, got {value}"
        )
    return value


#: The AI layer is optional (owner decision 5 Dec 2026): a model is enabled
#: only by configuration, and with no ``AI_*`` value the pipeline runs exactly
#: as it did before. The per-stage settings override the shared ones; a blank
#: or whitespace-only value counts as unset. The API key is a secret and never
#: appears in a setting's ``repr`` or in an error message.
DEFAULT_AI_TIMEOUT_SECONDS = 10.0
DEFAULT_AI_MAX_ATTEMPTS = 3

AI_BASE_URL_KEY = "AI_BASE_URL"
AI_API_KEY_KEY = "AI_API_KEY"
AI_MODEL_ID_KEY = "AI_MODEL_ID"
AI_PROMPT_VERSION_KEY = "AI_PROMPT_VERSION"
AI_TIMEOUT_SECONDS_KEY = "AI_TIMEOUT_SECONDS"
AI_MAX_ATTEMPTS_KEY = "AI_MAX_ATTEMPTS"
AI_RELEVANCE_BASE_URL_KEY = "AI_RELEVANCE_BASE_URL"
AI_RELEVANCE_API_KEY_KEY = "AI_RELEVANCE_API_KEY"
AI_RELEVANCE_MODEL_ID_KEY = "AI_RELEVANCE_MODEL_ID"
AI_RELEVANCE_PATH_KEY = "AI_RELEVANCE_PATH"
AI_PROPOSAL_BASE_URL_KEY = "AI_PROPOSAL_BASE_URL"
AI_PROPOSAL_API_KEY_KEY = "AI_PROPOSAL_API_KEY"
AI_PROPOSAL_MODEL_ID_KEY = "AI_PROPOSAL_MODEL_ID"
AI_PROPOSAL_PATH_KEY = "AI_PROPOSAL_PATH"

AI_MODE_OFF = "OFF"
AI_MODE_RELEVANCE_ONLY = "RELEVANCE_ONLY"
AI_MODE_FULL = "FULL"


@dataclass(frozen=True)
class AiStageSettings:
    """One stage's resolved endpoint, credential, model and path.

    ``api_key`` is excluded from ``repr`` so a stage object is safe to log.
    ``configured`` is derived from the base URL: a stage without one never
    builds an adapter. A ``None`` path means the adapter's documented default.
    """

    base_url: str | None = None
    api_key: str | None = field(default=None, repr=False)
    model_id: str | None = None
    prompt_version: str | None = None
    path: str | None = None

    @property
    def configured(self) -> bool:
        return self.base_url is not None


@dataclass(frozen=True)
class AiSettings:
    """Validated AI configuration with shared values and per-stage overrides.

    Resolution order per stage is the stage setting, then the shared setting,
    then (for a path only) the adapter's default. ``mode`` exposes which stages
    are configured without revealing an endpoint or a key.
    """

    base_url: str | None = None
    api_key: str | None = field(default=None, repr=False)
    model_id: str | None = None
    prompt_version: str | None = None
    timeout_seconds: float = DEFAULT_AI_TIMEOUT_SECONDS
    max_attempts: int = DEFAULT_AI_MAX_ATTEMPTS
    relevance_base_url: str | None = None
    relevance_api_key: str | None = field(default=None, repr=False)
    relevance_model_id: str | None = None
    relevance_path: str | None = None
    proposal_base_url: str | None = None
    proposal_api_key: str | None = field(default=None, repr=False)
    proposal_model_id: str | None = None
    proposal_path: str | None = None

    def _resolve(
        self,
        *,
        base_url: str | None,
        api_key: str | None,
        model_id: str | None,
        path: str | None,
    ) -> AiStageSettings:
        return AiStageSettings(
            base_url=base_url if base_url is not None else self.base_url,
            api_key=api_key if api_key is not None else self.api_key,
            model_id=model_id if model_id is not None else self.model_id,
            prompt_version=self.prompt_version,
            path=path,
        )

    def resolved_relevance(self) -> AiStageSettings:
        """Resolve the relevance stage from its override and the shared values."""
        return self._resolve(
            base_url=self.relevance_base_url,
            api_key=self.relevance_api_key,
            model_id=self.relevance_model_id,
            path=self.relevance_path,
        )

    def resolved_proposal(self) -> AiStageSettings:
        """Resolve the proposal stage from its override and the shared values."""
        return self._resolve(
            base_url=self.proposal_base_url,
            api_key=self.proposal_api_key,
            model_id=self.proposal_model_id,
            path=self.proposal_path,
        )

    @property
    def relevance_configured(self) -> bool:
        return self.resolved_relevance().configured

    @property
    def proposal_configured(self) -> bool:
        return self.resolved_proposal().configured

    @property
    def mode(self) -> str:
        """``OFF``, ``RELEVANCE_ONLY`` or ``FULL`` (a proposal stage needs one)."""
        if self.proposal_configured:
            return AI_MODE_FULL
        if self.relevance_configured:
            return AI_MODE_RELEVANCE_ONLY
        return AI_MODE_OFF


def _clean_ai_value(value: str | None) -> str | None:
    """Trim a setting; blank or whitespace-only counts as unset."""
    if value is None:
        return None
    cleaned = value.strip()
    return None if cleaned == "" else cleaned


def _ai_positive_float(config: Config, name: str, default: float) -> float:
    """Parse a positive AI setting without ever echoing its value."""
    raw = config.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError as error:
        raise ConfigError(f"{name} must be a positive number") from error
    if not value > 0:
        raise ConfigError(f"{name} must be a positive number")
    return value


def _ai_positive_int(config: Config, name: str, default: int) -> int:
    """Parse a positive integer AI setting without ever echoing its value."""
    raw = config.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError as error:
        raise ConfigError(f"{name} must be a positive integer") from error
    if value < 1:
        raise ConfigError(f"{name} must be a positive integer")
    return value


def load_ai_settings(config: Config) -> AiSettings:
    """Build :class:`AiSettings`; a partly set or invalid configuration fails.

    Every required setting is named in the error; no setting's value is ever
    included (the API key is a secret, and an endpoint can be sensitive too).
    """
    settings = AiSettings(
        base_url=_clean_ai_value(config.get(AI_BASE_URL_KEY)),
        api_key=_clean_ai_value(config.get(AI_API_KEY_KEY)),
        model_id=_clean_ai_value(config.get(AI_MODEL_ID_KEY)),
        prompt_version=_clean_ai_value(config.get(AI_PROMPT_VERSION_KEY)),
        timeout_seconds=_ai_positive_float(
            config, AI_TIMEOUT_SECONDS_KEY, DEFAULT_AI_TIMEOUT_SECONDS
        ),
        max_attempts=_ai_positive_int(
            config, AI_MAX_ATTEMPTS_KEY, DEFAULT_AI_MAX_ATTEMPTS
        ),
        relevance_base_url=_clean_ai_value(
            config.get(AI_RELEVANCE_BASE_URL_KEY)
        ),
        relevance_api_key=_clean_ai_value(config.get(AI_RELEVANCE_API_KEY_KEY)),
        relevance_model_id=_clean_ai_value(
            config.get(AI_RELEVANCE_MODEL_ID_KEY)
        ),
        relevance_path=_clean_ai_value(config.get(AI_RELEVANCE_PATH_KEY)),
        proposal_base_url=_clean_ai_value(config.get(AI_PROPOSAL_BASE_URL_KEY)),
        proposal_api_key=_clean_ai_value(config.get(AI_PROPOSAL_API_KEY_KEY)),
        proposal_model_id=_clean_ai_value(config.get(AI_PROPOSAL_MODEL_ID_KEY)),
        proposal_path=_clean_ai_value(config.get(AI_PROPOSAL_PATH_KEY)),
    )
    _validate_ai_settings(settings)
    return settings


def _validate_ai_settings(settings: AiSettings) -> None:
    """Refuse half-set AI configuration; never silently fall back to OFF."""
    any_base_url = (
        settings.base_url is not None
        or settings.relevance_base_url is not None
        or settings.proposal_base_url is not None
    )
    if not any_base_url and any(
        value is not None
        for value in (settings.api_key, settings.model_id, settings.prompt_version)
    ):
        raise ConfigError(
            f"{AI_BASE_URL_KEY} must be set when other shared AI settings are"
            " configured"
        )
    for prefix, base_url, api_key, model_id, path in (
        (
            "AI_RELEVANCE",
            settings.relevance_base_url,
            settings.relevance_api_key,
            settings.relevance_model_id,
            settings.relevance_path,
        ),
        (
            "AI_PROPOSAL",
            settings.proposal_base_url,
            settings.proposal_api_key,
            settings.proposal_model_id,
            settings.proposal_path,
        ),
    ):
        if (base_url or settings.base_url) is None and any(
            value is not None for value in (api_key, model_id, path)
        ):
            raise ConfigError(
                f"{prefix}_BASE_URL must be set when other {prefix}_ settings"
                " are configured"
            )
    if settings.proposal_configured and not settings.relevance_configured:
        raise ConfigError(
            f"{AI_PROPOSAL_BASE_URL_KEY} requires a configured relevance stage;"
            f" set {AI_RELEVANCE_BASE_URL_KEY} or {AI_BASE_URL_KEY}"
        )
    _require_ai_stage(settings, "AI_RELEVANCE", settings.resolved_relevance())
    _require_ai_stage(settings, "AI_PROPOSAL", settings.resolved_proposal())


def _require_ai_stage(
    settings: AiSettings, prefix: str, stage: AiStageSettings
) -> None:
    """A configured stage needs a model id and the shared prompt version."""
    if not stage.configured:
        return
    if stage.model_id is None:
        name = (
            AI_MODEL_ID_KEY
            if settings.base_url is not None
            else f"{prefix}_MODEL_ID"
        )
        raise ConfigError(f"{name} must be set when {prefix}_BASE_URL is configured")
    if stage.prompt_version is None:
        raise ConfigError(
            f"{AI_PROMPT_VERSION_KEY} must be set when {prefix}_BASE_URL is"
            " configured"
        )


#: O11-3 owner-approved notification delivery policy: five attempts, a 5 s
#: exponential base capped at 5 minutes, and at most 50 rows per batch. Every
#: value is configuration and validated; no call site hard-codes it.
DEFAULT_NOTIFICATION_MAX_ATTEMPTS = 5
DEFAULT_NOTIFICATION_BACKOFF_BASE_SECONDS = 5.0
DEFAULT_NOTIFICATION_BACKOFF_MAX_SECONDS = 300.0
DEFAULT_NOTIFICATION_BATCH_LIMIT = 50
#: A SENDING claim older than this is treated as abandoned by a crashed worker.
#: The lease must exceed the provider call timeout so a live send is never
#: reclaimed; it defaults to five minutes.
DEFAULT_NOTIFICATION_CLAIM_LEASE_SECONDS = 300.0

NOTIFICATION_MAX_ATTEMPTS_KEY = "NOTIFICATION_MAX_ATTEMPTS"
NOTIFICATION_BACKOFF_BASE_KEY = "NOTIFICATION_BACKOFF_BASE_SECONDS"
NOTIFICATION_BACKOFF_MAX_KEY = "NOTIFICATION_BACKOFF_MAX_SECONDS"
NOTIFICATION_BATCH_LIMIT_KEY = "NOTIFICATION_BATCH_LIMIT"
NOTIFICATION_CLAIM_LEASE_KEY = "NOTIFICATION_CLAIM_LEASE_SECONDS"


@dataclass(frozen=True)
class NotificationSettings:
    """Validated notification retry, batch and claim-lease policy (O11-3, FR-NOT-04/05)."""

    max_attempts: int = DEFAULT_NOTIFICATION_MAX_ATTEMPTS
    backoff_base_seconds: float = DEFAULT_NOTIFICATION_BACKOFF_BASE_SECONDS
    backoff_max_seconds: float = DEFAULT_NOTIFICATION_BACKOFF_MAX_SECONDS
    batch_limit: int = DEFAULT_NOTIFICATION_BATCH_LIMIT
    claim_lease_seconds: float = DEFAULT_NOTIFICATION_CLAIM_LEASE_SECONDS


def load_notification_settings(config: Config) -> NotificationSettings:
    """Build :class:`NotificationSettings`; invalid values are rejected."""
    defaults = NotificationSettings()
    base = _positive_float(
        config, NOTIFICATION_BACKOFF_BASE_KEY, defaults.backoff_base_seconds
    )
    cap = _positive_float(
        config, NOTIFICATION_BACKOFF_MAX_KEY, defaults.backoff_max_seconds
    )
    if cap < base:
        raise ConfigError(
            f"{NOTIFICATION_BACKOFF_MAX_KEY} must be at least"
            f" {NOTIFICATION_BACKOFF_BASE_KEY} ({base}), got {cap}"
        )
    return NotificationSettings(
        max_attempts=_positive_int(
            config, NOTIFICATION_MAX_ATTEMPTS_KEY, defaults.max_attempts
        ),
        backoff_base_seconds=base,
        backoff_max_seconds=cap,
        batch_limit=_positive_int(
            config, NOTIFICATION_BATCH_LIMIT_KEY, defaults.batch_limit
        ),
        claim_lease_seconds=_positive_float(
            config, NOTIFICATION_CLAIM_LEASE_KEY, defaults.claim_lease_seconds
        ),
    )


#: O12-3 owner-approved sign-in policy: a 5-minute OTP, 5 verification
#: attempts, a 7-day session, and DB-backed rate limits of 3 OTP requests and
#: 10 verify failures per 15-minute window. Every value is configuration and
#: validated; no call site hard-codes it (FR-ROS-03, NFR-SEC-06).
DEFAULT_AUTH_OTP_TTL_SECONDS = 300
DEFAULT_AUTH_OTP_MAX_ATTEMPTS = 5
DEFAULT_AUTH_SESSION_LIFETIME_SECONDS = 7 * 24 * 60 * 60
DEFAULT_AUTH_OTP_REQUEST_LIMIT = 3
DEFAULT_AUTH_VERIFY_FAILURE_LIMIT = 10
DEFAULT_AUTH_RATE_WINDOW_SECONDS = 15 * 60

AUTH_OTP_TTL_KEY = "AUTH_OTP_TTL_SECONDS"
AUTH_OTP_MAX_ATTEMPTS_KEY = "AUTH_OTP_MAX_ATTEMPTS"
AUTH_SESSION_LIFETIME_KEY = "AUTH_SESSION_LIFETIME_SECONDS"
AUTH_OTP_REQUEST_LIMIT_KEY = "AUTH_OTP_REQUEST_LIMIT"
AUTH_VERIFY_FAILURE_LIMIT_KEY = "AUTH_VERIFY_FAILURE_LIMIT"
AUTH_RATE_WINDOW_KEY = "AUTH_RATE_WINDOW_SECONDS"


@dataclass(frozen=True)
class AuthSettings:
    """Validated OTP and session policy (O12-3, FR-ROS-03, NFR-SEC-06)."""

    otp_ttl_seconds: int = DEFAULT_AUTH_OTP_TTL_SECONDS
    otp_max_attempts: int = DEFAULT_AUTH_OTP_MAX_ATTEMPTS
    session_lifetime_seconds: int = DEFAULT_AUTH_SESSION_LIFETIME_SECONDS
    otp_request_limit: int = DEFAULT_AUTH_OTP_REQUEST_LIMIT
    verify_failure_limit: int = DEFAULT_AUTH_VERIFY_FAILURE_LIMIT
    rate_window_seconds: int = DEFAULT_AUTH_RATE_WINDOW_SECONDS


def load_auth_settings(config: Config) -> AuthSettings:
    """Build :class:`AuthSettings`; invalid values are rejected, never clamped."""
    defaults = AuthSettings()
    return AuthSettings(
        otp_ttl_seconds=_positive_int(
            config, AUTH_OTP_TTL_KEY, defaults.otp_ttl_seconds
        ),
        otp_max_attempts=_positive_int(
            config, AUTH_OTP_MAX_ATTEMPTS_KEY, defaults.otp_max_attempts
        ),
        session_lifetime_seconds=_positive_int(
            config,
            AUTH_SESSION_LIFETIME_KEY,
            defaults.session_lifetime_seconds,
        ),
        otp_request_limit=_positive_int(
            config, AUTH_OTP_REQUEST_LIMIT_KEY, defaults.otp_request_limit
        ),
        verify_failure_limit=_positive_int(
            config,
            AUTH_VERIFY_FAILURE_LIMIT_KEY,
            defaults.verify_failure_limit,
        ),
        rate_window_seconds=_positive_int(
            config, AUTH_RATE_WINDOW_KEY, defaults.rate_window_seconds
        ),
    )


API_RATE_LIMIT_HMAC_KEY = "API_RATE_LIMIT_HMAC_KEY"
API_TRUSTED_PROXY_CIDRS = "API_TRUSTED_PROXY_CIDRS"
AUTH_OTP_SOURCE_LIMIT = "AUTH_OTP_SOURCE_LIMIT"
AUTH_VERIFY_SOURCE_LIMIT = "AUTH_VERIFY_SOURCE_LIMIT"
AUTH_SOURCE_RATE_WINDOW_SECONDS = "AUTH_SOURCE_RATE_WINDOW_SECONDS"
API_SOURCE_RATE_MAX_RECORDS = "API_SOURCE_RATE_MAX_RECORDS"
DEFAULT_AUTH_OTP_SOURCE_LIMIT = 100
DEFAULT_AUTH_VERIFY_SOURCE_LIMIT = 300
DEFAULT_AUTH_SOURCE_RATE_WINDOW_SECONDS = 15 * 60
DEFAULT_API_SOURCE_RATE_MAX_RECORDS = 100_000


@dataclass(frozen=True)
class SourceRateLimitSettings:
    """Validated source-address limits; the key is excluded from repr/logging."""

    hmac_key: str = field(repr=False)
    otp_limit: int = DEFAULT_AUTH_OTP_SOURCE_LIMIT
    verify_limit: int = DEFAULT_AUTH_VERIFY_SOURCE_LIMIT
    window_seconds: int = DEFAULT_AUTH_SOURCE_RATE_WINDOW_SECONDS
    max_active_records: int = DEFAULT_API_SOURCE_RATE_MAX_RECORDS


def load_source_rate_limit_settings(config: Config) -> SourceRateLimitSettings:
    """Load source limits; a stable, operator-supplied HMAC key is mandatory."""
    key = config.require(API_RATE_LIMIT_HMAC_KEY)
    if len(key.encode("utf-8")) < 32:
        raise ConfigError(f"{API_RATE_LIMIT_HMAC_KEY} must contain at least 32 bytes")
    return SourceRateLimitSettings(
        hmac_key=key,
        otp_limit=_positive_int(
            config, AUTH_OTP_SOURCE_LIMIT, DEFAULT_AUTH_OTP_SOURCE_LIMIT
        ),
        verify_limit=_positive_int(
            config, AUTH_VERIFY_SOURCE_LIMIT, DEFAULT_AUTH_VERIFY_SOURCE_LIMIT
        ),
        window_seconds=_positive_int(
            config,
            AUTH_SOURCE_RATE_WINDOW_SECONDS,
            DEFAULT_AUTH_SOURCE_RATE_WINDOW_SECONDS,
        ),
        max_active_records=_positive_int(
            config,
            API_SOURCE_RATE_MAX_RECORDS,
            DEFAULT_API_SOURCE_RATE_MAX_RECORDS,
        ),
    )


def load_trusted_proxy_cidrs(
    config: Config,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """Parse explicitly trusted proxy peers; empty config means trust none."""
    raw = config.get(API_TRUSTED_PROXY_CIDRS)
    if raw is None or raw.strip() == "":
        return ()
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    parts = raw.split(",")
    if any(part.strip() == "" for part in parts):
        raise ConfigError(f"{API_TRUSTED_PROXY_CIDRS} contains an empty entry")
    for part in parts:
        try:
            network = ipaddress.ip_network(part.strip(), strict=False)
        except ValueError as error:
            raise ConfigError(
                f"{API_TRUSTED_PROXY_CIDRS} must contain valid IPv4/IPv6 CIDRs"
            ) from error
        if network.prefixlen == 0:
            raise ConfigError(f"{API_TRUSTED_PROXY_CIDRS} cannot trust all addresses")
        if network not in networks:
            networks.append(network)
    return tuple(networks)


@dataclass(frozen=True)
class ReadinessSettings:
    """Expected background processes and their heartbeat age tolerance."""

    expect_worker: bool = False
    expect_delivery: bool = False
    stale_multiplier: float = 3.0


def load_readiness_settings(config: Config) -> ReadinessSettings:
    """Load S9 readiness expectations without assuming every process runs."""
    raw_multiplier = config.get("READYZ_HEARTBEAT_STALE_MULTIPLIER")
    multiplier = 3.0
    if raw_multiplier is not None and raw_multiplier.strip() != "":
        try:
            multiplier = float(raw_multiplier.strip())
        except ValueError as error:
            raise ConfigError(
                "READYZ_HEARTBEAT_STALE_MULTIPLIER must be positive"
            ) from error
        if not multiplier > 0 or not multiplier < float("inf"):
            raise ConfigError(
                "READYZ_HEARTBEAT_STALE_MULTIPLIER must be finite and positive"
            )
    return ReadinessSettings(
        expect_worker=_boolean(config, "READYZ_EXPECT_WORKER", default=False),
        expect_delivery=_boolean(config, "READYZ_EXPECT_DELIVERY", default=False),
        stale_multiplier=multiplier,
    )


#: W2: the API bind address is configuration. The default is loopback and a
#: non-loopback address is refused unless the owner opts in explicitly (O12-6).
DEFAULT_API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8000

API_HOST_KEY = "API_HOST"
API_PORT_KEY = "API_PORT"
API_ALLOW_NON_LOOPBACK_KEY = "API_ALLOW_NON_LOOPBACK"


@dataclass(frozen=True)
class ApiSettings:
    """Validated API bind settings (W2, O12-6)."""

    host: str = DEFAULT_API_HOST
    port: int = DEFAULT_API_PORT
    allow_non_loopback: bool = False


def load_api_settings(config: Config) -> ApiSettings:
    """Build :class:`ApiSettings`; an invalid host or port is rejected."""
    raw_host = config.get(API_HOST_KEY)
    host = (
        DEFAULT_API_HOST
        if raw_host is None or raw_host.strip() == ""
        else raw_host.strip()
    )
    return ApiSettings(
        host=host,
        port=_bounded_int(
            config,
            API_PORT_KEY,
            DEFAULT_API_PORT,
            minimum=1,
            maximum=65535,
        ),
        allow_non_loopback=_boolean(
            config, API_ALLOW_NON_LOOPBACK_KEY, default=False
        ),
    )


#: S2b explicit in-app nudge cooldown. Default four hours, per FCO + item +
#: recipient; configuration keeps the window out of the call site.
DEFAULT_FCO_NUDGE_COOLDOWN_SECONDS = 4 * 60 * 60
FCO_NUDGE_COOLDOWN_KEY = "FCO_NUDGE_COOLDOWN_SECONDS"

#: FCO tracking stale marker: a pending cross-vertical approval request older
#: than this is flagged ``stale`` in the read model. Default 12 hours. The
#: value is policy, so it is configuration rather than a call-site constant.
DEFAULT_FCO_PENDING_STALE_SECONDS = 12 * 60 * 60
FCO_PENDING_STALE_KEY = "FCO_PENDING_STALE_SECONDS"


@dataclass(frozen=True)
class FcoSettings:
    """Validated FCO coordination policy (S2b)."""

    nudge_cooldown_seconds: int = DEFAULT_FCO_NUDGE_COOLDOWN_SECONDS
    pending_stale_seconds: int = DEFAULT_FCO_PENDING_STALE_SECONDS


def load_fco_settings(config: Config) -> FcoSettings:
    """Build :class:`FcoSettings`; non-positive windows are rejected."""
    return FcoSettings(
        nudge_cooldown_seconds=_positive_int(
            config,
            FCO_NUDGE_COOLDOWN_KEY,
            DEFAULT_FCO_NUDGE_COOLDOWN_SECONDS,
        ),
        pending_stale_seconds=_positive_int(
            config,
            FCO_PENDING_STALE_KEY,
            DEFAULT_FCO_PENDING_STALE_SECONDS,
        ),
    )


#: W3 owner decision A2: idempotency keys on mutating routes. The replay window
#: is policy, so it is configuration and validated here, never hard-coded.
DEFAULT_API_IDEMPOTENCY_KEY_HOURS = 24
DEFAULT_API_IDEMPOTENCY_KEY_MIN_LENGTH = 16
DEFAULT_API_IDEMPOTENCY_KEY_MAX_LENGTH = 64
DEFAULT_API_IDEMPOTENCY_CLEANUP_BATCH = 100

API_IDEMPOTENCY_KEY_HOURS_KEY = "API_IDEMPOTENCY_KEY_HOURS"
API_IDEMPOTENCY_KEY_MIN_LENGTH_KEY = "API_IDEMPOTENCY_KEY_MIN_LENGTH"
API_IDEMPOTENCY_KEY_MAX_LENGTH_KEY = "API_IDEMPOTENCY_KEY_MAX_LENGTH"
API_IDEMPOTENCY_CLEANUP_BATCH_KEY = "API_IDEMPOTENCY_CLEANUP_BATCH"

#: The idempotency table's own CHECK pins 16..64 characters, so configuration
#: is bounded by the schema rather than being allowed to disagree with it.
_IDEMPOTENCY_KEY_MINIMUM = 16
_IDEMPOTENCY_KEY_MAXIMUM = 64


@dataclass(frozen=True)
class IdempotencySettings:
    """Validated idempotency-key policy (owner A2, migration 0025)."""

    key_hours: int = DEFAULT_API_IDEMPOTENCY_KEY_HOURS
    min_length: int = DEFAULT_API_IDEMPOTENCY_KEY_MIN_LENGTH
    max_length: int = DEFAULT_API_IDEMPOTENCY_KEY_MAX_LENGTH
    cleanup_batch: int = DEFAULT_API_IDEMPOTENCY_CLEANUP_BATCH


def load_idempotency_settings(config: Config) -> IdempotencySettings:
    """Build :class:`IdempotencySettings`; an impossible window is refused."""
    minimum = _bounded_int(
        config,
        API_IDEMPOTENCY_KEY_MIN_LENGTH_KEY,
        DEFAULT_API_IDEMPOTENCY_KEY_MIN_LENGTH,
        minimum=_IDEMPOTENCY_KEY_MINIMUM,
        maximum=_IDEMPOTENCY_KEY_MAXIMUM,
    )
    maximum = _bounded_int(
        config,
        API_IDEMPOTENCY_KEY_MAX_LENGTH_KEY,
        DEFAULT_API_IDEMPOTENCY_KEY_MAX_LENGTH,
        minimum=_IDEMPOTENCY_KEY_MINIMUM,
        maximum=_IDEMPOTENCY_KEY_MAXIMUM,
    )
    if maximum < minimum:
        raise ConfigError(
            f"{API_IDEMPOTENCY_KEY_MAX_LENGTH_KEY} must be at least"
            f" {API_IDEMPOTENCY_KEY_MIN_LENGTH_KEY}"
        )
    return IdempotencySettings(
        key_hours=_positive_int(
            config,
            API_IDEMPOTENCY_KEY_HOURS_KEY,
            DEFAULT_API_IDEMPOTENCY_KEY_HOURS,
        ),
        min_length=minimum,
        max_length=maximum,
        cleanup_batch=_positive_int(
            config,
            API_IDEMPOTENCY_CLEANUP_BATCH_KEY,
            DEFAULT_API_IDEMPOTENCY_CLEANUP_BATCH,
        ),
    )


#: W3/W4: page sizes are configuration so a client can never ask for an
#: unbounded response (NFR-REL-06).
DEFAULT_API_TASKS_PAGE_DEFAULT = 50
DEFAULT_API_TASKS_PAGE_MAX = 200
DEFAULT_API_ADMIN_READ_LIMIT = 500
#: Owner decision E (D4): the role dashboards are a fixed-size view, so every
#: list in them is capped and the payload reports whether more rows exist.
DEFAULT_API_DASHBOARD_LIST_LIMIT = 50

API_TASKS_PAGE_DEFAULT_KEY = "API_TASKS_PAGE_DEFAULT"
API_TASKS_PAGE_MAX_KEY = "API_TASKS_PAGE_MAX"
API_ADMIN_READ_LIMIT_KEY = "API_ADMIN_READ_LIMIT"
API_DASHBOARD_LIST_LIMIT_KEY = "API_DASHBOARD_LIST_LIMIT"


@dataclass(frozen=True)
class ApiReadSettings:
    """Validated page limits for the task, admin and dashboard reads (W3/W4)."""

    tasks_page_default: int = DEFAULT_API_TASKS_PAGE_DEFAULT
    tasks_page_max: int = DEFAULT_API_TASKS_PAGE_MAX
    admin_read_limit: int = DEFAULT_API_ADMIN_READ_LIMIT
    dashboard_list_limit: int = DEFAULT_API_DASHBOARD_LIST_LIMIT


def load_api_read_settings(config: Config) -> ApiReadSettings:
    """Build :class:`ApiReadSettings`; the default must fit inside the cap."""
    default = _bounded_int(
        config,
        API_TASKS_PAGE_DEFAULT_KEY,
        DEFAULT_API_TASKS_PAGE_DEFAULT,
        minimum=1,
        maximum=1000,
    )
    maximum = _bounded_int(
        config,
        API_TASKS_PAGE_MAX_KEY,
        DEFAULT_API_TASKS_PAGE_MAX,
        minimum=1,
        maximum=1000,
    )
    if maximum < default:
        raise ConfigError(
            f"{API_TASKS_PAGE_MAX_KEY} must be at least {API_TASKS_PAGE_DEFAULT_KEY}"
        )
    return ApiReadSettings(
        tasks_page_default=default,
        tasks_page_max=maximum,
        admin_read_limit=_bounded_int(
            config,
            API_ADMIN_READ_LIMIT_KEY,
            DEFAULT_API_ADMIN_READ_LIMIT,
            minimum=1,
            maximum=5000,
        ),
        dashboard_list_limit=_bounded_int(
            config,
            API_DASHBOARD_LIST_LIMIT_KEY,
            DEFAULT_API_DASHBOARD_LIST_LIMIT,
            minimum=1,
            maximum=200,
        ),
    )


def _boolean(config: Config, name: str, *, default: bool) -> bool:
    raw = config.get(name)
    if raw is None or raw.strip() == "":
        return default
    text = raw.strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}")


#: Discord REST polling (plan §4.7, O9-1). The token is read with
#: :meth:`Config.require` at the call site and never stored in these settings.
DISCORD_BOT_TOKEN_KEY = "DISCORD_BOT_TOKEN"

DEFAULT_DISCORD_PAGE_LIMIT = 100
DEFAULT_DISCORD_TIMEOUT_SECONDS = 10.0
DEFAULT_DISCORD_MAX_ATTEMPTS = 4
DEFAULT_DISCORD_BACKOFF_BASE_SECONDS = 1.0
DEFAULT_DISCORD_BACKOFF_MAX_SECONDS = 30.0
DEFAULT_DISCORD_POLL_INTERVAL_SECONDS = 2.0
DEFAULT_DISCORD_MAX_PAGES = 10

DISCORD_PAGE_LIMIT_KEY = "DISCORD_PAGE_LIMIT"
DISCORD_TIMEOUT_KEY = "DISCORD_TIMEOUT_SECONDS"
DISCORD_MAX_ATTEMPTS_KEY = "DISCORD_MAX_ATTEMPTS"
DISCORD_BACKOFF_BASE_KEY = "DISCORD_BACKOFF_BASE_SECONDS"
DISCORD_BACKOFF_MAX_KEY = "DISCORD_BACKOFF_MAX_SECONDS"
DISCORD_POLL_INTERVAL_KEY = "DISCORD_POLL_INTERVAL_SECONDS"
DISCORD_MAX_PAGES_KEY = "DISCORD_MAX_PAGES"
DISCORD_ALLOWED_BOT_IDS_KEY = "DISCORD_ALLOWED_BOT_USER_IDS"


@dataclass(frozen=True)
class DiscordSettings:
    """Validated Discord REST polling limits (plan §4.7).

    Discord caps ``limit`` at 100. Every value is configuration; an invalid
    value raises :class:`ConfigError` instead of being clamped silently.
    ``allowed_bot_user_ids`` (W8b) is the explicit exception to the bot filter:
    a bot or webhook author whose id is listed is ingested like a human.
    """

    page_limit: int = DEFAULT_DISCORD_PAGE_LIMIT
    timeout_seconds: float = DEFAULT_DISCORD_TIMEOUT_SECONDS
    max_attempts: int = DEFAULT_DISCORD_MAX_ATTEMPTS
    backoff_base_seconds: float = DEFAULT_DISCORD_BACKOFF_BASE_SECONDS
    backoff_max_seconds: float = DEFAULT_DISCORD_BACKOFF_MAX_SECONDS
    poll_interval_seconds: float = DEFAULT_DISCORD_POLL_INTERVAL_SECONDS
    max_pages: int = DEFAULT_DISCORD_MAX_PAGES
    allowed_bot_user_ids: frozenset[str] = frozenset()


def load_discord_settings(config: Config) -> DiscordSettings:
    """Build :class:`DiscordSettings` from optional configuration overrides."""
    defaults = DiscordSettings()
    timeout = _positive_float(
        config, DISCORD_TIMEOUT_KEY, defaults.timeout_seconds
    )
    backoff_base = _positive_float(
        config, DISCORD_BACKOFF_BASE_KEY, defaults.backoff_base_seconds
    )
    backoff_max = _positive_float(
        config, DISCORD_BACKOFF_MAX_KEY, defaults.backoff_max_seconds
    )
    if backoff_max < backoff_base:
        raise ConfigError(
            f"{DISCORD_BACKOFF_MAX_KEY} must be at least {DISCORD_BACKOFF_BASE_KEY}"
            f" ({backoff_base}), got {backoff_max}"
        )
    return DiscordSettings(
        page_limit=_bounded_int(
            config,
            DISCORD_PAGE_LIMIT_KEY,
            defaults.page_limit,
            minimum=1,
            maximum=100,
        ),
        timeout_seconds=timeout,
        max_attempts=_positive_int(
            config, DISCORD_MAX_ATTEMPTS_KEY, defaults.max_attempts
        ),
        backoff_base_seconds=backoff_base,
        backoff_max_seconds=backoff_max,
        poll_interval_seconds=_positive_float(
            config, DISCORD_POLL_INTERVAL_KEY, defaults.poll_interval_seconds
        ),
        max_pages=_positive_int(
            config, DISCORD_MAX_PAGES_KEY, defaults.max_pages
        ),
        allowed_bot_user_ids=_discord_id_set(
            config,
            DISCORD_ALLOWED_BOT_IDS_KEY,
            defaults.allowed_bot_user_ids,
        ),
    )


def _discord_id_set(
    config: Config, name: str, default: frozenset[str]
) -> frozenset[str]:
    """Parse a comma-separated Discord-id allow list (W8b).

    Blank means the default (empty). Every entry must be a non-empty numeric
    Discord id; an invalid entry is a configuration error, never silently
    dropped.
    """
    raw = config.get(name)
    if raw is None or raw.strip() == "":
        return default
    values: set[str] = set()
    for part in raw.split(","):
        item = part.strip()
        if item == "" or not item.isascii() or not item.isdigit():
            raise ConfigError(
                f"{name} must be a comma-separated list of numeric Discord ids,"
                f" got {raw!r}"
            )
        values.add(item)
    return frozenset(values)


#: W9 H4: SQLite busy timeout used when a connection is opened. The default is
#: the previous fixed 5000 ms; it is now configuration and validated.
SQLITE_BUSY_TIMEOUT_KEY = "SQLITE_BUSY_TIMEOUT_MS"
DEFAULT_SQLITE_BUSY_TIMEOUT_MS = 5000


@dataclass(frozen=True)
class SqliteSettings:
    """Validated SQLite connection settings."""

    busy_timeout_ms: int = DEFAULT_SQLITE_BUSY_TIMEOUT_MS


def load_sqlite_settings(config: Config) -> SqliteSettings:
    """Build :class:`SqliteSettings`; a non-positive timeout is rejected."""
    return SqliteSettings(
        busy_timeout_ms=_positive_int(
            config, SQLITE_BUSY_TIMEOUT_KEY, DEFAULT_SQLITE_BUSY_TIMEOUT_MS
        )
    )


#: W9 H1: the ``asec`` logging namespace is configured from the environment.
#: ``LOG_LEVEL`` defaults to INFO and is validated; ``LOG_FILE`` is optional and
#: turns on the rotating file handler. Neither key holds a secret.
LOG_LEVEL_KEY = "LOG_LEVEL"
LOG_FILE_KEY = "LOG_FILE"
DEFAULT_LOG_LEVEL = "INFO"
_VALID_LOG_LEVELS = frozenset(
    {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
)


@dataclass(frozen=True)
class LoggingSettings:
    """Validated logging configuration for the ``asec`` logger namespace."""

    level: str = DEFAULT_LOG_LEVEL
    log_file: str | None = None


def load_logging_settings(config: Config) -> LoggingSettings:
    """Build :class:`LoggingSettings`; an unknown level is a configuration error."""
    raw_level = config.get(LOG_LEVEL_KEY)
    level = DEFAULT_LOG_LEVEL if raw_level is None else raw_level.strip().upper()
    if level == "":
        level = DEFAULT_LOG_LEVEL
    if level not in _VALID_LOG_LEVELS:
        raise ConfigError(
            f"{LOG_LEVEL_KEY} must be one of"
            f" {', '.join(sorted(_VALID_LOG_LEVELS))}, got {raw_level!r}"
        )
    raw_file = config.get(LOG_FILE_KEY)
    log_file = None if raw_file is None or raw_file.strip() == "" else raw_file.strip()
    return LoggingSettings(level=level, log_file=log_file)


#: W9 H6 (SRS DR-07): retention runs from the festival end date the Admin
#: records. This is configuration only; no purge code exists yet.
FESTIVAL_ID_KEY = "FESTIVAL_ID"
DEFAULT_FESTIVAL_ID = "default"
FESTIVAL_END_DATE_KEY = "FESTIVAL_END_DATE"
RETENTION_MONTHS_KEY = "RETENTION_MONTHS"
DEFAULT_RETENTION_MONTHS = 3


def load_festival_id(config: Config) -> str:
    """Return the validated active festival identifier (default ``'default'``)."""
    raw = config.get(FESTIVAL_ID_KEY)
    if raw is None or raw == "":
        return DEFAULT_FESTIVAL_ID
    stripped = raw.strip()
    if stripped == "":
        raise ConfigError(f"{FESTIVAL_ID_KEY} must not be blank whitespace")
    if len(stripped) > 128:
        raise ConfigError(f"{FESTIVAL_ID_KEY} must be at most 128 characters")
    return stripped


@dataclass(frozen=True)
class RetentionSettings:
    """Validated retention inputs: unset festival end and calendar months."""

    festival_end_date: date | None = None
    retention_months: int = DEFAULT_RETENTION_MONTHS


def load_retention_settings(config: Config) -> RetentionSettings:
    """Build :class:`RetentionSettings`; invalid dates or months are rejected."""
    raw_date = config.get(FESTIVAL_END_DATE_KEY)
    festival_end: date | None = None
    if raw_date is not None and raw_date.strip() != "":
        try:
            festival_end = date.fromisoformat(raw_date.strip())
        except ValueError as error:
            raise ConfigError(
                f"{FESTIVAL_END_DATE_KEY} must be an ISO date (YYYY-MM-DD),"
                f" got {raw_date!r}"
            ) from error
    raw_months = config.get(RETENTION_MONTHS_KEY)
    months = DEFAULT_RETENTION_MONTHS
    if raw_months is not None and raw_months.strip() != "":
        try:
            months = int(raw_months.strip())
        except ValueError as error:
            raise ConfigError(
                f"{RETENTION_MONTHS_KEY} must be a positive integer,"
                f" got {raw_months!r}"
            ) from error
        if months < 1:
            raise ConfigError(
                f"{RETENTION_MONTHS_KEY} must be a positive integer,"
                f" got {raw_months!r}"
            )
    return RetentionSettings(festival_end_date=festival_end, retention_months=months)


def retention_date(festival_end: date | None, months: int) -> date:
    """Return the retention date ``months`` calendar months after ``festival_end``.

    A day that does not exist in the target month is clamped to that month's
    last day (for example 30 November + 3 months = 28 February, or 29 February
    in a leap year). The function is pure: it deletes nothing and reads no clock.
    """
    if festival_end is None:
        raise ValueError("festival_end is required to compute a retention date")
    if isinstance(months, bool) or not isinstance(months, int) or months < 1:
        raise ValueError(f"months must be a positive integer, got {months!r}")
    month_index = festival_end.month - 1 + months
    year = festival_end.year + month_index // 12
    month = month_index % 12 + 1
    day = min(festival_end.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def retention_due(
    today: date, festival_end: date | None, months: int
) -> bool:
    """Return True once ``today`` is at or after the retention date.

    An unset festival end means retention has not started. This is a pure
    predicate; the purge procedure itself is not part of the MVP.
    """
    if festival_end is None:
        return False
    return today >= retention_date(festival_end, months)


#: Per-fest deployment configuration (Slice 0; NFR-MNT-01, NFR-SEC-01/06).
#: Nothing fest-specific is hard-coded in code: every value comes from env.
FEST_NAME_KEY = "FEST_NAME"
ALLOWED_EMAIL_DOMAIN_KEY = "ALLOWED_EMAIL_DOMAIN"
PUBLIC_BASE_URL_KEY = "PUBLIC_BASE_URL"
FIREBASE_PROJECT_ID_KEY = "FIREBASE_PROJECT_ID"

DISCORD_GUILD_ID_KEY = "DISCORD_GUILD_ID"
DISCORD_CLIENT_ID_KEY = "DISCORD_CLIENT_ID"
DISCORD_CLIENT_SECRET_KEY = "DISCORD_CLIENT_SECRET"
DISCORD_PUBLIC_KEY_KEY = "DISCORD_PUBLIC_KEY"
DISCORD_OAUTH_STATE_TTL_KEY = "DISCORD_OAUTH_STATE_TTL_SECONDS"
DEFAULT_DISCORD_OAUTH_STATE_TTL_SECONDS = 600

ASEC_DEV_LOGIN_ENABLED_KEY = "ASEC_DEV_LOGIN_ENABLED"
ASEC_DEV_LOGIN_SECRET_KEY = "ASEC_DEV_LOGIN_SECRET"


def _optional_text(config: Config, key: str) -> str | None:
    raw = config.get(key)
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped if stripped != "" else None


@dataclass(frozen=True)
class FestSettings:
    """Reusable per-fest identity and URL settings (no multi-tenancy)."""

    fest_name: str | None = None
    allowed_email_domain: str | None = None
    public_base_url: str | None = None
    firebase_project_id: str | None = None


def load_fest_settings(config: Config) -> FestSettings:
    """Load and validate per-fest settings with zero hard-coded defaults."""
    fest_name = _optional_text(config, FEST_NAME_KEY)

    domain = _optional_text(config, ALLOWED_EMAIL_DOMAIN_KEY)
    if domain is not None:
        domain = domain.lower()
        if (
            "@" in domain
            or "." not in domain
            or "/" in domain
            or any(ch.isspace() for ch in domain)
        ):
            raise ConfigError(
                f"{ALLOWED_EMAIL_DOMAIN_KEY} must be a bare domain name"
                f" (e.g. example.edu.in), got {domain!r}"
            )

    public_base_url = _optional_text(config, PUBLIC_BASE_URL_KEY)
    if public_base_url is not None:
        parsed = urlsplit(public_base_url)
        production = load_production_flag(config)
        allowed_schemes = ("https",) if production else ("http", "https")
        if parsed.scheme not in allowed_schemes or not parsed.netloc:
            raise ConfigError(
                f"{PUBLIC_BASE_URL_KEY} must be a valid"
                f" {'/'.join(allowed_schemes)} URL"
            )
        if parsed.query or parsed.fragment:
            raise ConfigError(
                f"{PUBLIC_BASE_URL_KEY} must not contain query or fragment"
            )
        public_base_url = public_base_url.rstrip("/")

    firebase_project_id = _optional_text(config, FIREBASE_PROJECT_ID_KEY)
    return FestSettings(
        fest_name=fest_name,
        allowed_email_domain=domain,
        public_base_url=public_base_url,
        firebase_project_id=firebase_project_id,
    )


@dataclass(frozen=True)
class DiscordIntegrationSettings:
    """Discord OAuth2 linking and /task interaction settings."""

    guild_id: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    public_key: str | None = None
    bot_token: str | None = None
    oauth_state_ttl_seconds: int = DEFAULT_DISCORD_OAUTH_STATE_TTL_SECONDS


def load_discord_integration_settings(config: Config) -> DiscordIntegrationSettings:
    """Load Discord guild, OAuth2, and slash-command settings."""
    guild_id = _optional_text(config, DISCORD_GUILD_ID_KEY)
    if guild_id is not None and not guild_id.isdigit():
        raise ConfigError(
            f"{DISCORD_GUILD_ID_KEY} must contain digits only"
        )

    client_id = _optional_text(config, DISCORD_CLIENT_ID_KEY)
    client_secret = _optional_text(config, DISCORD_CLIENT_SECRET_KEY)
    bot_token = _optional_text(config, DISCORD_BOT_TOKEN_KEY)

    public_key = _optional_text(config, DISCORD_PUBLIC_KEY_KEY)
    if public_key is not None:
        public_key = public_key.lower()
        if len(public_key) != 64 or any(
            ch not in "0123456789abcdef" for ch in public_key
        ):
            raise ConfigError(
                f"{DISCORD_PUBLIC_KEY_KEY} must be a 64-character hex Ed25519 key"
            )

    ttl = _positive_int(
        config,
        DISCORD_OAUTH_STATE_TTL_KEY,
        DEFAULT_DISCORD_OAUTH_STATE_TTL_SECONDS,
    )
    return DiscordIntegrationSettings(
        guild_id=guild_id,
        client_id=client_id,
        client_secret=client_secret,
        public_key=public_key,
        bot_token=bot_token,
        oauth_state_ttl_seconds=ttl,
    )


@dataclass(frozen=True)
class DevLoginSettings:
    """Local-only dev login gate; refused in production and requires a secret."""

    enabled: bool = False
    secret: str | None = None


def load_dev_login_settings(config: Config) -> DevLoginSettings:
    """Load dev-login settings. Default off; refused when ASEC_PRODUCTION=true."""
    enabled = _boolean(config, ASEC_DEV_LOGIN_ENABLED_KEY, default=False)
    if not enabled:
        return DevLoginSettings(enabled=False, secret=None)
    if load_production_flag(config):
        raise ConfigError(
            f"{ASEC_DEV_LOGIN_ENABLED_KEY} cannot be enabled when"
            f" {PRODUCTION_FLAG_KEY} is true"
        )
    secret = _optional_text(config, ASEC_DEV_LOGIN_SECRET_KEY)
    if secret is None:
        raise ConfigError(
            f"{ASEC_DEV_LOGIN_SECRET_KEY} must be set when"
            f" {ASEC_DEV_LOGIN_ENABLED_KEY} is true"
        )
    return DevLoginSettings(enabled=True, secret=secret)


#: Deployment-profile adapter keys (Slice A). The TOML profile is the canonical
#: source for managed deployments; these derived keys let existing loaders read
#: the same validated values without replacing the configuration system.
ASEC_PROFILE_PATH_KEY = "ASEC_PROFILE_PATH"
ASEC_DEPLOYMENT_ENVIRONMENT_KEY = "ASEC_DEPLOYMENT_ENVIRONMENT"
ASEC_BACKUP_DIRECTORY_KEY = "ASEC_BACKUP_DIRECTORY"
ASEC_PUSH_PROVIDER_KEY = "ASEC_PUSH_PROVIDER"
PRODUCTION_DB_PATH_KEY = "ASEC_DB_PATH"
FCM_SERVICE_ACCOUNT_JSON_KEY = "FCM_SERVICE_ACCOUNT_JSON"
FCM_PROJECT_ID_KEY = "FCM_PROJECT_ID"
PUSH_PROVIDER_FCM = "fcm"
PUSH_PROVIDER_SIMULATED = "simulated"
PUSH_PROVIDER_OFF = "off"


def load_push_provider(config: Config) -> str:
    """Return the validated push provider name (default ``fcm``)."""
    raw = config.get(ASEC_PUSH_PROVIDER_KEY)
    if raw is None or raw.strip() == "":
        return PUSH_PROVIDER_FCM
    provider = raw.strip().lower()
    if provider not in (
        PUSH_PROVIDER_FCM,
        PUSH_PROVIDER_SIMULATED,
        PUSH_PROVIDER_OFF,
    ):
        raise ConfigError(
            f"{ASEC_PUSH_PROVIDER_KEY} must be one of"
            f" {PUSH_PROVIDER_FCM}, {PUSH_PROVIDER_SIMULATED}, {PUSH_PROVIDER_OFF}"
        )
    return provider
