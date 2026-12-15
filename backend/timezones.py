"""Time-zone resolution with a fixed-offset fallback (one project gap, one place).

The project has no runtime dependency on a time-zone database. Windows carries
none unless the optional ``tzdata`` package is installed, so the zones the
event uses fall back to their exact fixed offset. Both Indian zones listed here
have no daylight saving, so the fixed offset is exactly equivalent to the named
zone. Any other name still resolves through :mod:`zoneinfo` when that database
is available and is reported as unknown when it is not.
"""

from __future__ import annotations

from datetime import timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: The event's default zone (the same default replay uses).
DEFAULT_TIME_ZONE = "Asia/Kolkata"

#: Fixed offsets for zones the system tz database may not carry.
FIXED_OFFSET_ZONES: dict[str, timedelta] = {
    "UTC": timedelta(0),
    "Etc/UTC": timedelta(0),
    "Asia/Kolkata": timedelta(hours=5, minutes=30),
    "Asia/Calcutta": timedelta(hours=5, minutes=30),
}


def resolve_time_zone(name: str) -> tzinfo | None:
    """Resolve ``name`` to a tzinfo, or ``None`` when the name is unknown.

    A blank name is unknown. The caller decides whether an unknown name is a
    refusal (configuration, replay) or a skipped check; this function never
    guesses a zone.
    """
    text = str(name).strip()
    if text == "":
        return None
    try:
        return ZoneInfo(text)
    except (ZoneInfoNotFoundError, ValueError):
        offset = FIXED_OFFSET_ZONES.get(text)
        if offset is None:
            return None
        return timezone(offset, text)
