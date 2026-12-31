"""A phone's time zone as Mabillon can use it, from the text an extraction gives.

devices.timezone keeps the source's own words. They come in three shapes:
- an IANA name, such as America/New_York (the synthetic cases, some exports);
- a Cellebrite UFDR's '(UTC-05:00)  New_York  (America)': city and region of an IANA name;
- a Windows display name, such as '(UTC-05:00) Eastern Time (US & Canada)' (Cellebrite Excel).

resolve_zone() turns the second and third into the IANA name, but only when the zone it names
has the offset the text states (in winter or in summer): a name and an offset that disagree are
not guessed at. Anything else comes back as given, so the callers that cannot read it still
say so with the source's own words, as before.

When an extraction records no zone, or one Mabillon cannot read (stated_zone), the expert may
give one (device_zones, given_zones); every reader of a phone's zone goes through device_zones,
so a stated zone is read everywhere alike.
A phone its import found to have changed zone (recorded_spans) takes no given zone: one zone
would be read at every instant, including after the change, and put some records hours off.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any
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
    except (ZoneInfoNotFoundError, ValueError, OSError):  # OSError: "America", a folder
        return None


def zone_info(name: str | None) -> ZoneInfo | None:
    """The zone a name stands for, None for no name and for one Mabillon cannot read. A phone's
    zone is a file's own text, so every reader opens it here: a text that names a folder of the
    zone list ("America") raises an error of its own (OSError) from ZoneInfo."""
    return _zone(name) if name else None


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


@lru_cache(maxsize=256)
def stated_zone(raw: str | None) -> str | None:
    """The zone an extraction's text names, when Mabillon can read it, else None: for a text it
    cannot read ("(UTC-05:00) Indiana (East)", or "America", which names no zone) as for none."""
    name = resolve_zone(raw)
    return name if name and _zone(name) is not None else None


# The expert's statement of a phone's zone, for an extraction that records none Mabillon can read
# (core/review/actions.set_device_zone). The audit log is the record: the newest entry for a
# device is its zone, and an entry with no zone clears it.
GIVEN_ACTION = "device.timezone"
# The key of an answer to the phone-zone question (core/audit/zone_hold.answers) that names the
# SHA-256 of the file the phone came from. A phone's id comes from its file's name, so a file
# removed before the first audit and another added under that name gives another phone the same
# id: an answer for the old file is not read for it.
FILE_KEY = "source_sha256"


def for_its_file(entry: dict[str, Any], at: str, sha: str, imported: str | None) -> bool:
    """Whether an audit-log entry kept by device id (a zone the expert gave, an answer to the
    phone-zone question) was made for the file the phone is from now. It names the file's
    SHA-256. One that names none (made before entries did) counts only when it was made after
    that file was imported: another file comes in only after the old one is removed."""
    if FILE_KEY in entry:
        return bool(sha) and entry[FILE_KEY] == sha
    made, came = _when(at), _when(imported)
    return made is not None and came is not None and made >= came


def _when(text: str | None) -> datetime | None:
    try:
        return _utc(text) if text else None
    except ValueError:
        return None


def device_files(conn: sqlite3.Connection) -> dict[str, str]:
    """Device id -> the SHA-256 of the file it was imported from."""
    return dict(
        conn.execute("SELECT d.id, s.sha256 FROM devices d JOIN sources s ON s.id = d.source_id")
    )


# Why a phone that changed zone takes no zone from the expert, as the case screen, the refusal
# and an untested claim say it.
ZONE_CHANGED = (
    "the phone recorded more than one time zone or a change of zone, so no one zone places all "
    "its records and a timed claim on it is not tested"
)


def _newest_given(
    conn: sqlite3.Connection, any_file: bool = False
) -> dict[str, tuple[str, str, str]]:
    """Device id -> (zone, actor, at_utc) from the expert's newest `device.timezone` entry for
    the phone and its file (for_its_file), when that entry gives a zone (an entry with no zone
    clears it). A zone given to a phone whose file was removed is never read for the next phone
    that takes its id; `any_file` reads it all the same, to name it as set aside."""
    newest: dict[str, tuple[str | None, str, str]] = {}
    try:
        rows = conn.execute(
            "SELECT actor, at_utc, payload_json FROM audit_log WHERE action = ? ORDER BY seq",
            (GIVEN_ACTION,),
        ).fetchall()
        files = {
            did: (sha, imported)
            for did, sha, imported in conn.execute(
                "SELECT d.id, s.sha256, s.imported_at_utc FROM devices d"
                " JOIN sources s ON s.id = d.source_id"
            )
        }
    except db.OperationalError:  # a database without the audit log
        return {}
    for actor, at, payload in rows:
        p = json.loads(payload)
        did = str(p["device_id"])
        # an entry that clears a zone clears it whatever file it was for (a removal's own entry)
        if did in files and (any_file or not p.get("zone") or for_its_file(p, at, *files[did])):
            newest[did] = (p.get("zone") or None, actor, at)
    return {did: (z, actor, at) for did, (z, actor, at) in newest.items() if z}


def given_zones(conn: sqlite3.Connection) -> dict[str, tuple[str, str, str]]:
    """Device id -> (zone, actor, at_utc): the zone the expert gave a phone. A phone its import
    found to have changed zone (recorded_spans) is left out, so a zone given before that was
    known is never read; set_aside_zones names it instead."""
    changed = recorded_spans(conn)
    return {did: g for did, g in _newest_given(conn).items() if did not in changed}


def set_aside_zones(conn: sqlite3.Connection) -> dict[str, tuple[str, str, str]]:
    """Device id -> (zone, actor, at_utc): a zone the expert gave a phone that its import found
    to have changed zone. It is not read, and the case screen and the report say so, so the
    expert's own statement never vanishes without a word."""
    changed = recorded_spans(conn)
    return {did: g for did, g in _newest_given(conn, any_file=True).items() if did in changed}


# The phone-zone hold (core/audit/zone_hold.py) runs a check again as if the phones in question
# had been in another zone. While it does, every reader of those phones' zone reads that zone, so
# the check sees the case as it would be had their files stated it; every other phone (one whose
# zone the examiner gave, one whose file states another zone, one with none) stays as it is.
_READ_AS: ContextVar[str | None] = ContextVar("zones_read_as", default=None)
_READ_AS_PHONES: ContextVar[frozenset[str]] = ContextVar(
    "zones_read_as_phones", default=frozenset()
)


@contextmanager
def read_as(zone: str, phones: Iterable[str]) -> Iterator[None]:
    """Inside this block the zone of each of `phones` reads as `zone` (device_zones, and the
    zone a near miss says the extraction recorded). Only the phone-zone hold uses it, to run a
    check again as if those phones had been in another zone."""
    token = _READ_AS.set(zone)
    token_p = _READ_AS_PHONES.set(frozenset(phones))
    try:
        yield
    finally:
        _READ_AS_PHONES.reset(token_p)
        _READ_AS.reset(token)


def reading_as() -> str | None:
    """The zone the phones in question read as inside read_as, else None."""
    return _READ_AS.get()


def reading_phones() -> frozenset[str]:
    """The phones whose zone reads as reading_as() inside read_as (empty outside)."""
    return _READ_AS_PHONES.get() if _READ_AS.get() is not None else frozenset()


def device_zones(conn: sqlite3.Connection) -> dict[str, str | None]:
    """Device id -> the zone text Mabillon reads the phone's times in: the extraction's own
    (devices.timezone) when Mabillon can read it, else the zone the expert gave, else the
    extraction's own words (so a refusal can quote them) or None. An expert's zone never replaces
    one Mabillon can read. Inside read_as, each phone in question reads as that zone."""
    forced, moved = _READ_AS.get(), _READ_AS_PHONES.get()
    given = given_zones(conn)
    return {
        did: forced
        if forced is not None and did in moved
        else (tz if stated_zone(tz) or did not in given else given[did][0])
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


# ---------------------------------------------------------------- a phone that changed zone


def _utc(text: str) -> datetime:
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.astimezone(UTC) if t.tzinfo else t.replace(tzinfo=UTC)


def _iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat().replace("+00:00", "Z")


# The longest gap between two neighbouring zone records that a span joins. A phone known to
# change zone may have changed and changed back in a long stretch with no zone record, and a
# record dated decades off (an epoch 0) is a bad time, not a stretch to read zones over. 31 days
# is a chosen bound, not a measured one; a longer gap leaves its stretch unknown.
_LONGEST_GAP = timedelta(days=31)


def _one_clock_between(a: str, b: str, start: datetime, end: datetime) -> bool:
    """True when zone names a and b are the same name, or one clock from start to end."""
    if end - start > _LONGEST_GAP:
        return False
    if a == b:
        return True
    try:
        return same_clock([a, b], start, end)
    except (OverflowError, ValueError):  # a time at the calendar's edge
        return False


def zone_spans(
    points: Iterable[tuple[datetime | None, str | None]],
) -> list[dict[str, str]] | None:
    """The spans of time in which a phone that recorded several zones is known to have been in
    one zone, from every one of its zone records: (UTC time or None, zone name, or None for a
    value that could not be used: a name this reader does not know, or a name beside an offset
    it lacks).

    Every dated record is a point: the zone the phone recorded at that instant. Two
    neighbouring points (in time, across all tables) with the same zone, or with two names that
    are one clock between them (same_clock), make a span from the first to the second: the
    phone is read as having stayed in that zone between them. Between two neighbours that
    differ, the change happened at some unknown instant, so that stretch is in no span and its
    records are not read in any zone. A point where records disagree at the same instant, or
    where a value could not be used, is in no span and cuts the spans beside it. Before the
    first point and after the last nothing is known either: a phone known to change zone is
    never read in a zone outside what it recorded.

    None when no timeline can be made: a value that could not be used and has no time, or an
    undated name that no dated record names (either may be the zone at any moment), or no dated
    point at all; or an undated name that is not the one zone every dated record names (it may
    fall inside another zone's span). An undated name that is that one zone is never placed in
    time.
    Spans are (zone, from, to) with UTC times, both ends included, in time order; a span of one
    point has from == to."""
    at: dict[datetime, set[str | None]] = {}
    undated: set[str] = set()
    for when, zone in points:
        if when is None:
            if zone is None:
                return None
            undated.add(zone)
            continue
        at.setdefault(when.astimezone(UTC), set()).add(zone)
    if not at:
        return None
    # An undated name may have been the zone at any moment, inside any span. It changes no span
    # only when it is the one zone every dated record names; any other undated name (one no
    # dated record names, or one of several dated zones, which may fall inside another's span)
    # leaves no span trusted (Claude review on #336). One clock under two names is not looked
    # for here: an undated time has no span to compare offsets over.
    if _undated_names_unplaced(undated, at):
        return None
    times = sorted(at)
    zone_of = [next(iter(at[t])) if len(at[t]) == 1 else None for t in times]
    spans: list[tuple[str, datetime, datetime]] = []
    for i, t in enumerate(times):
        z = zone_of[i]
        if z is None:
            continue
        nxt = zone_of[i + 1] if i + 1 < len(times) else None
        if nxt is not None and _one_clock_between(z, nxt, t, times[i + 1]):
            if spans and spans[-1][0] == z and spans[-1][2] == t:
                spans[-1] = (z, spans[-1][1], times[i + 1])
            else:
                spans.append((z, t, times[i + 1]))
        elif not (spans and spans[-1][2] == t):
            spans.append((z, t, t))
    return [{"zone": z, "from": _iso(a), "to": _iso(b)} for z, a, b in spans]


def _undated_names_unplaced(undated: set[str], at: dict[datetime, set[str | None]]) -> list[str]:
    """The undated names that may fall inside a span of another zone: all of them unless every
    dated record names one zone and they are that zone."""
    dated = {z for zs in at.values() for z in zs if z is not None}
    if len(dated) == 1:
        return sorted(undated - dated)
    return sorted(undated)


def no_spans_reason(points: Iterable[tuple[datetime | None, str | None]]) -> dict[str, Any]:
    """Why zone_spans gives no timeline for these points, for the coverage page: {"why":
    "unusable_undated"} (a value or table that could not be used, with no time), {"why":
    "undated_name", "names": [...]} (names recorded with no time that may fall inside another
    zone's span), or {"why": "no_dated"} (no dated record)."""
    pts = list(points)
    if any(w is None and z is None for w, z in pts):
        return {"why": "unusable_undated"}
    at: dict[datetime, set[str | None]] = {}
    for w, z in pts:
        if w is not None:
            at.setdefault(w, set()).add(z)
    if not at:
        return {"why": "no_dated"}
    undated = {z for w, z in pts if w is None and z is not None}
    return {"why": "undated_name", "names": _undated_names_unplaced(undated, at)}


def span_zone(spans: list[dict[str, str]], t: datetime) -> str | None:
    """The zone of the span holding instant t (UTC), else None. Two spans meet only where one
    clock continues under another name; there the earlier span's name is given."""
    for s in spans:
        if _utc(s["from"]) <= t <= _utc(s["to"]):
            return s["zone"]
    return None


def recorded_spans(conn: sqlite3.Connection) -> dict[str, list[dict[str, str]]]:
    """Device id -> the zone spans its import recorded for a phone that recorded several zones
    (a LEAPP import's device.zone_spans), [] when none could be known, as for a report that
    states two zones for the phone (stated_zones). Phones that recorded one zone, or none, are
    not listed."""
    out: dict[str, list[dict[str, str]]] = {}
    try:
        rows = conn.execute(
            "SELECT d.id, c.payload_json FROM devices d"
            " JOIN source_coverage c ON c.source_id = d.source_id ORDER BY d.id"
        ).fetchall()
    except db.OperationalError:  # a database without the coverage table
        return {}
    for did, payload in rows:
        said = json.loads(payload)
        device = (said.get("leapp") or {}).get("device") or {}
        if device.get("zone_spans") is not None:
            out[did] = device["zone_spans"]
        elif said.get(SEVERAL_ZONES):
            out[did] = []
    return out


# The key of a report import's coverage record that lists every zone its file states for the
# phone, when it states more than one: the phone then has no one zone (stated_zones).
SEVERAL_ZONES = "device_zones_stated"


# From the earliest date a record can have (core/usable_time.py) to well past any import.
_ANY_RECORD = (datetime(1990, 1, 1, tzinfo=UTC), datetime(2037, 12, 31, tzinfo=UTC))


def stated_zones(values: Iterable[str]) -> list[str]:
    """The different zones a file states for one phone, each in the file's words, the first
    words of each. Two texts that name one zone ("America/New_York" and "(UTC-05:00) New_York
    (America)") are one, and so are two names of one clock ("UTC" and "Etc/UTC"): names that keep
    the same offset at every date a record can have (same_clock, as for a LEAPP phone)."""
    first: dict[str, str] = {}  # the zone's name, or words not read -> the file's words
    for v in values:
        name = " ".join((resolve_zone(v) or v).split())
        known = name.casefold() in {n.casefold() for n in first}
        if not known and not any(same_clock([n, name], *_ANY_RECORD) for n in first):
            first[name] = v
    return list(first.values())


# ---------------------------------------------------------------- when a phone recorded its zone

# A zone record places the phone's zone for at most this long before and after it (overseer's
# ruling 2026-12-30 on what "cover the window" means in the signed phone-zone text).
RECORD_REACH = timedelta(days=1)
# A calendar day is 25 hours the night the clocks go back.
_LONGEST_DAY = timedelta(hours=25)
# A record dated before this is a clock that was not set yet, not a time (the same ruling).
_FIRST_REAL = datetime(2000, 1, 1, tzinfo=UTC)
Stretch = tuple[datetime, datetime]


def record_stretches(times: Iterable[datetime]) -> list[Stretch]:
    """The stretches of time the phone's dated zone records run through, first and last record of
    each: inside one, no two neighbouring records are more than RECORD_REACH apart. Records dated
    before 2000 are dropped."""
    out: list[Stretch] = []
    for t in sorted({t.astimezone(UTC) for t in times if t >= _FIRST_REAL}):
        if out and t - out[-1][1] <= RECORD_REACH:
            out[-1] = (out[-1][0], t)
        else:
            out.append((t, t))
    return out


def stretches_cover(stretches: Iterable[Stretch], start: datetime, end: datetime) -> bool:
    """Whether the phone's zone records cover the time from start to end: one stands at most a
    day before the start, one at most a day after the end, and no part of the window longer than
    25 hours (_LONGEST_DAY) has no record in it."""
    before = after = False
    at, longest = start, timedelta(0)  # where the window is followed to; its longest empty part
    for first, last in sorted(stretches):
        before |= first <= start <= last + RECORD_REACH
        after |= first - RECORD_REACH <= end <= last
        if last < start or first > end:
            continue
        longest = max(longest, first - at)
        at = max(at, last)
    longest = max(longest, end - at)
    return before and after and longest <= _LONGEST_DAY


def zone_reader(conn: sqlite3.Connection) -> Callable[[str, datetime], str | None]:
    """A reader of the zone text a phone's record at a UTC instant is read in: the one zone the
    extraction records for the phone, at every instant; else, for a phone its import found to
    have changed zone, the zone of the recorded span holding that instant, or None between and
    outside the spans (not known: such a record is read in no zone, and an expert's one zone
    never fills it, since the phone did not keep one zone); else the zone the expert gave; else
    None. Read once, then asked per record."""
    recorded = dict(conn.execute("SELECT id, timezone FROM devices ORDER BY id").fetchall())
    given = given_zones(conn)
    spans = recorded_spans(conn)

    def at(device_id: str, t: datetime) -> str | None:
        if stated_zone(recorded.get(device_id)):
            return recorded[device_id]
        if device_id in spans:
            return span_zone(spans[device_id], t)
        return given[device_id][0] if device_id in given else recorded.get(device_id)

    return at
