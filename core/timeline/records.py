"""Messages and calls with their times, read once from the case database for the timeline
check and the gaps view. Read-only.

Times are the stored UTC value, None where that is no usable time (core/usable_time.py). A
record's local time is in its phone's own zone (devices.timezone), never the offset a report
printed, which can be a display setting.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from core.audit import zone_hold
from core.audit.checks._common import calls_with_two_lengths
from core.usable_time import UsableTimes
from core.zones import (
    Stretch,
    device_zones,
    recorded_spans,
    resolve_zone,
    stated_zone,
    zone_info,
)


def zone(name: str | None) -> ZoneInfo | None:
    return zone_info(name)


def parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.utcoffset() is None:
        return None  # stored times are always aware; never guess
    return t.astimezone(UTC)


@dataclass(frozen=True)
class Phone:
    source_id: str
    file_name: str
    label: str  # the device as the report named it; the file name if it named none
    tz: str | None  # the phone's own zone, if the source said
    fidelity: str  # sources.fidelity
    # the import found the phone recorded more than one zone or a change (core.zones
    # recorded_spans): it states zones, but no one zone places its records
    changed_zone: bool = False
    # what else is known of its zone (find I40 of 2026-12-30): "denied", the examiner answered
    # that the phone was in another zone, so its times are shown in the file's zone, as on every
    # page, and no stated time is read in it (`placing`);
    # "open", only the file states it and the examiner has not said the phone kept it; "unread",
    # the file states one in words Mabillon does not read
    zone_state: str = ""
    # when its own dated zone records stand for its zone (zone_hold.leapp_covered)
    covered: tuple[Stretch, ...] = ()

    @property
    def placing(self) -> str | None:
        """The zone a stated time that names none is read in beside this phone's records."""
        return None if self.zone_state == "denied" else self.tz

    @property
    def name(self) -> str:
        return self.file_name if self.label == self.file_name else f"{self.file_name}, {self.label}"


@dataclass(frozen=True)
class Record:
    id: str
    kind: str  # 'message' or 'call'
    source_id: str
    locator: str
    app: str
    thread_id: str | None
    thread: str | None  # thread title as the source showed it
    what: str  # the message body, or the call's fields
    ts_utc: datetime | None
    ts_raw: str | None
    offset_min: int | None
    tz: str | None  # the phone's zone
    parties: tuple[str, ...] = ()  # calls: both numbers as the source gave them
    placing: str | None = None  # Phone.placing
    stored_utc: datetime | None = None  # its time as stored, usable or not

    def local(self) -> datetime | None:
        z = zone(self.tz)
        if self.ts_utc is None or z is None:
            return None
        return self.ts_utc.astimezone(z)

    def when(self) -> str:
        """'2026-03-04 21:31:00 EST', or UTC with a note when the phone's zone is unknown."""
        if self.ts_utc is None:
            return "no usable time"
        loc = self.local()
        if loc is None:
            return f"{self.ts_utc:%Y-%m-%d %H:%M:%S} UTC (phone zone unknown)"
        return f"{loc:%Y-%m-%d %H:%M:%S} {loc.tzname()}"


class CaseRecords:
    """Every message and call in the case, with each source's phone. Loaded once."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        labels: dict[str, tuple[str, str | None]] = {}
        zones = device_zones(conn)
        spans = recorded_spans(conn)
        moved: set[str] = set()
        states: dict[str, str] = {}
        own = zone_hold.leapp_covered(conn)
        covered: dict[str, tuple[Stretch, ...]] = {}
        said = zone_hold.answers(conn)
        asked = {did for did, _label, _zone in zone_hold.asked(conn)}
        for did, sid, label, raw in conn.execute(
            "SELECT id, source_id, label, timezone FROM devices ORDER BY id"
        ):
            tz = zones.get(did)
            if sid not in labels:
                answer = said[did].answer if did in said else ""
                if did in asked and answer == zone_hold.OTHER:
                    states[sid] = "denied"
                elif did in asked and answer != zone_hold.KEPT:
                    states[sid] = "open"
                elif raw and stated_zone(raw) is None and zone(resolve_zone(tz)) is None:
                    states[sid] = "unread"
                labels[sid], covered[sid] = (label, resolve_zone(tz)), ()
                if did not in said:  # as for the hold: an answered phone is never covered
                    covered[sid] = tuple(own.get(did, ()))
                if did in spans:
                    moved.add(sid)
        self.phones: dict[str, Phone] = {}
        for sid, file_name, fidelity in conn.execute(
            "SELECT id, file_name, fidelity FROM sources WHERE kind != 'govdoc' ORDER BY id"
        ):
            label, tz = labels.get(sid, (file_name, None))
            self.phones[sid] = Phone(
                sid,
                file_name,
                label or file_name,
                tz,
                fidelity,
                tz is None and sid in moved,
                states.get(sid, ""),
                covered.get(sid, ()),
            )
        usable = UsableTimes(conn)
        self.records: list[Record] = []
        for r in conn.execute(
            "SELECT m.id, m.source_id, m.locator, t.app, m.thread_id, t.title, m.body, m.ts_utc,"
            " m.ts_raw, m.ts_offset_min FROM messages m JOIN threads t ON t.id = m.thread_id"
            " ORDER BY m.id"
        ):
            mid, sid, loc, app, tid, title, body, ts, raw, off = r
            self.records.append(
                Record(
                    mid,
                    "message",
                    sid,
                    loc,
                    app,
                    tid,
                    title,
                    body,
                    usable(sid, at := parse_utc(ts)),
                    raw,
                    off,
                    self._tz(sid),
                    placing=self.phone(sid).placing,
                    stored_utc=at,
                )  # fmt: skip
            )
        twice = set().union(*calls_with_two_lengths(conn).values())
        for r in conn.execute(
            "SELECT c.id, c.source_id, c.locator, c.app, c.direction, c.duration_s, c.ts_utc,"
            " c.ts_raw, c.ts_offset_min, fa.identifier, fa.display_name, ta.identifier,"
            " ta.display_name FROM calls c"
            " LEFT JOIN accounts fa ON fa.id = c.from_account_id"
            " LEFT JOIN accounts ta ON ta.id = c.to_account_id ORDER BY c.id"
        ):
            cid, sid, loc, app, direction, dur, ts, raw, off, fi, fn, ti, tn = r
            what = f"{direction} call from {_who(fi, fn)} to {_who(ti, tn)}" + (
                f", {dur} s"
                if dur is not None
                else ", two different lengths"
                if cid in twice
                else ", duration not given"
            )
            self.records.append(
                Record(
                    cid,
                    "call",
                    sid,
                    loc,
                    app,
                    None,
                    None,
                    what,
                    usable(sid, at := parse_utc(ts)),
                    raw,
                    off,
                    self._tz(sid),
                    tuple(x for x in (fi, ti) if x),
                    self.phone(sid).placing,
                    stored_utc=at,
                )  # fmt: skip
            )
        self.by_id = {r.id: r for r in self.records}
        self.timed = sorted((r for r in self.records if r.ts_utc), key=lambda r: (r.ts_utc, r.id))
        self._keys = [r.ts_utc for r in self.timed]

    def between(
        self, start: datetime | None, end: datetime | None, closed: bool = True
    ) -> list[Record]:
        """Timed records from start to end (either may be None for open). closed=False leaves
        out records exactly at either end."""
        lo = 0 if start is None else (bisect_left if closed else bisect_right)(self._keys, start)
        hi = (
            len(self._keys)
            if end is None
            else (bisect_right if closed else bisect_left)(self._keys, end)
        )
        return self.timed[lo:hi]

    def zones(self) -> set[str]:
        """Every usable zone a phone states, less a phone the examiner said was in another."""
        return {p.placing for p in self.phones.values() if p.placing and zone(p.placing)}

    def _tz(self, source_id: str) -> str | None:
        p = self.phones.get(source_id)
        return None if p is None else p.tz

    def phone(self, source_id: str) -> Phone:
        return self.phones.get(source_id) or Phone(source_id, source_id, source_id, None, "unknown")

    def shared_zone(self) -> str | None:
        """The one zone every phone states, or None if any phone has none (or was in another,
        by the examiner's answer) or they differ."""
        zones = {p.placing for p in self.phones.values()}
        if len(zones) != 1:
            return None
        (z,) = zones
        return z if zone(z) is not None else None


def _who(identifier: str | None, name: str | None) -> str:
    if identifier and name and name != identifier:
        return f"{identifier} ({name})"
    return identifier or name or "unknown"
