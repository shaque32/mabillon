"""A phone's time zone as Mabillon can use it, from the text an extraction gives.

devices.timezone keeps the source's own words. They come in three shapes:
- an IANA name, such as America/New_York (the synthetic cases, some exports);
- a Cellebrite UFDR's '(UTC-05:00)  New_York  (America)': city and region of an IANA name;
- a Windows display name, such as '(UTC-05:00) Eastern Time (US & Canada)' (Cellebrite Excel).

resolve_zone() turns the second and third into the IANA name, but only when the zone it names
has the offset the text states (in winter or in summer): a name and an offset that disagree are
not guessed at. Anything else comes back as given, so the callers that cannot read it still
say so with the source's own words, as before.

When an extraction records no zone, the expert may give one (device_zones, given_zones); every
reader of a phone's zone goes through device_zones, so a stated zone is read everywhere alike.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core import db

_OFFSET = r"\((?:UTC|GMT)(?:(?P<sign>[+-])(?P<h>\d{1,2}):(?P<m>\d{2}))?\)"
# '(UTC-05:00)  New_York  (America)', '(UTC+05:30) Kolkata (Asia)'
_CITY_REGION = re.compile(rf"^{_OFFSET}\s+(?P<city>[A-Za-z_/\-]+)\s+\((?P<region>[A-Za-z_/]+)\)$")
_DISPLAY = re.compile(rf"^{_OFFSET}\s*(?P<name>.+)$")
# Windows display names (CLDR windowsZones, territory 001), only those checked here; the
# offset in front is checked against the zone too.
_WINDOWS = {
    "eastern time (us & canada)": "America/New_York",
    "central time (us & canada)": "America/Chicago",
    "mountain time (us & canada)": "America/Denver",
    "arizona": "America/Phoenix",
    "pacific time (us & canada)": "America/Los_Angeles",
    "alaska": "America/Anchorage",
    "hawaii": "Pacific/Honolulu",
    "coordinated universal time": "UTC",
}


def _zone(name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _offset(m: re.Match[str]) -> timedelta:
    if m.group("sign") is None:
        return timedelta(0)
    off = timedelta(hours=int(m.group("h")), minutes=int(m.group("m")))
    return -off if m.group("sign") == "-" else off


def _has_offset(zone: ZoneInfo, off: timedelta) -> bool:
    """The zone is at this offset in winter or in summer (either hemisphere)."""
    return any(datetime(2026, mo, 1, 12, tzinfo=zone).utcoffset() == off for mo in (1, 7))


@lru_cache(maxsize=256)
def resolve_zone(raw: str | None) -> str | None:
    """The IANA name for a phone's time zone text, or the text as given when it names none."""
    if raw is None:
        return None
    text = " ".join(raw.split())
    if "/" in text and _zone(text) is not None:
        return text
    m = _CITY_REGION.match(text)
    if m:
        name = f"{m.group('region')}/{m.group('city')}"
        z = _zone(name)
        if z is not None and _has_offset(z, _offset(m)):
            return name
    m = _DISPLAY.match(text)
    if m:
        name = _WINDOWS.get(m.group("name").strip().casefold())
        z = _zone(name) if name else None
        if z is not None and _has_offset(z, _offset(m)):
            return name
    return raw


# The expert's statement of a phone's zone, for an extraction that records none
# (core/review/actions.set_device_zone). The audit log is the record: the newest entry for a
# device is its zone, and an entry with no zone clears it.
GIVEN_ACTION = "device.timezone"


def given_zones(conn: sqlite3.Connection) -> dict[str, tuple[str, str, str]]:
    """Device id -> (zone, actor, at_utc) from the expert's newest `device.timezone` entry for
    it, when that entry gives a zone."""
    newest: dict[str, tuple[str | None, str, str]] = {}
    try:
        rows = conn.execute(
            "SELECT actor, at_utc, payload_json FROM audit_log WHERE action = ? ORDER BY seq",
            (GIVEN_ACTION,),
        ).fetchall()
    except db.OperationalError:  # a database without the audit log
        return {}
    for actor, at, payload in rows:
        p = json.loads(payload)
        newest[str(p["device_id"])] = (p.get("zone") or None, actor, at)
    return {did: (z, actor, at) for did, (z, actor, at) in newest.items() if z}


def device_zones(conn: sqlite3.Connection) -> dict[str, str | None]:
    """Device id -> the zone text Mabillon reads the phone's times in: the extraction's own
    (devices.timezone) when it records one, else the zone the expert gave, else None. An
    expert's zone never replaces one the extraction records."""
    given = given_zones(conn)
    return {
        did: tz if tz else (given[did][0] if did in given else None)
        for did, tz in conn.execute("SELECT id, timezone FROM devices ORDER BY id")
    }


# How far apart same_clock samples two zones. Every zone's offset is checked at each step and
# at the exact second of each change found between steps, so the only change it can miss is one
# a zone makes and undoes within the hour; no zone has done that.
_STEP = timedelta(hours=1)


def _offsets(zones: list[ZoneInfo], t: datetime) -> list[timedelta | None]:
    return [t.astimezone(z).utcoffset() for z in zones]


def _first_change(z: ZoneInfo, lo: datetime, hi: datetime) -> datetime:
    """The first whole second after lo at which zone z's offset differs from its offset at lo
    (one is known to exist by hi)."""
    before = lo.astimezone(z).utcoffset()
    # rounded up, so a change in the last fraction of a second of the step is still found
    a, b = 0, math.ceil((hi - lo).total_seconds())
    while b - a > 1:
        mid = (a + b) // 2
        if (lo + timedelta(seconds=mid)).astimezone(z).utcoffset() == before:
            a = mid
        else:
            b = mid
    return lo + timedelta(seconds=b)


def same_clock(names: list[str], first: datetime, last: datetime) -> bool:
    """True when the zones named keep the same UTC offset at every instant from first to last
    (both UTC), so a phone that recorded them all places every record in that span alike. It
    compares offsets, not names: it does not ask whether this tzdata build lists one name as a
    link to another. Offsets are compared at both ends, at every hour, and at the exact second
    of every change of any of the zones in between. A name this build does not know, a span
    that runs backwards, or any differing offset gives False."""
    zones = [z for z in (_zone(n) for n in names) if z is not None]
    if len(zones) != len(names) or len(zones) < 2 or first > last:
        return False
    # whole seconds, widened outward: offsets change only on whole seconds
    first = first.replace(microsecond=0)
    if last.microsecond:
        last = last.replace(microsecond=0) + timedelta(seconds=1)
    t, prev = first, _offsets(zones, first)
    if len(set(prev)) != 1:
        return False
    while t < last:
        nxt = min(t + _STEP, last)
        cur = _offsets(zones, nxt)
        if len(set(cur)) != 1:
            return False
        for i, z in enumerate(zones):
            lo = t
            # every change of this zone inside the step, not only the first
            while lo < nxt and lo.astimezone(z).utcoffset() != cur[i]:
                at = _first_change(z, lo, nxt)
                if at <= lo or len(set(_offsets(zones, at))) != 1:
                    return False  # (at <= lo cannot happen on whole seconds; never loop)
                lo = at
            # a change and its undoing inside one step is not looked for (see _STEP)
        t, prev = nxt, cur
    return True
