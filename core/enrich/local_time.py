"""Device-local time for display. Derived from the stored UTC time and the device's zone.

The phone's zone is devices.timezone. The offset printed in a report can be a display setting
(case01 item1 prints UTC+0 for a phone set to America/New_York), so it is never used here.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.zones import device_zones, resolve_zone


def parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.utcoffset() is None:
        return None  # stored times are always aware; refuse to guess
    return dt.astimezone(UTC)


_EPOCH_RE = re.compile(r"\s*-?\d{1,12}(?:\.\d+)?\s*")


def epoch_note(raw: str | None, utc: datetime | str | None) -> str:
    """ " (UTC epoch seconds)" when the time as the source holds it is a bare count of seconds that
    gives this UTC time (LEAPP's tables), else "": a number no reader can take for a time. It goes
    beside the raw value, outside its quotes, since the source does not say it. `utc` may be the
    stored text; one that cannot be read gives no note."""
    if isinstance(utc, str):
        try:
            utc = parse_utc(utc)
        except (ValueError, OverflowError):
            return ""
    if raw is None or utc is None or not _EPOCH_RE.fullmatch(raw):
        return ""
    return " (UTC epoch seconds)" if abs(float(raw) - utc.timestamp()) < 1 else ""


def device_zone(conn: sqlite3.Connection, device_id: str | None) -> ZoneInfo | None:
    if device_id is None:
        return None
    tz = device_zones(conn).get(device_id)
    if not tz:
        return None
    try:
        return ZoneInfo(resolve_zone(tz))
    except (ZoneInfoNotFoundError, ValueError):
        return None


def format_local(utc: datetime | None, zone: ZoneInfo | None, raw: str | None) -> str:
    """'2026-02-20 19:02:11 EST (UTC-05:00)', or UTC with a note when the zone is unknown."""
    if utc is None:
        return f"time unknown (source shows {raw!r})" if raw else "time unknown"
    if zone is None:
        return f"{utc:%Y-%m-%d %H:%M:%S} UTC (device zone unknown)"
    try:
        local = utc.astimezone(zone)
    except OverflowError:  # a date at the edge of the calendar has no local time
        return format_local(None, zone, raw)
    off = local.strftime("%z")
    return f"{local:%Y-%m-%d %H:%M:%S} {local.tzname()} (UTC{off[:3]}:{off[3:]})"
