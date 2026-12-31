"""The phones whose time zone a part of a claim still waits for
(core/contracts.ClaimPart.zones_unknown, for rule 5 of core/audit/rules.py).

A part that names a time of day or a day is compared with a record's time on the phone's clock. When
nobody says what zone the phone was in, or only its file does, that clock may be off. This is the
signed phone-zone rule (core/audit/zone_hold.py) for the parts of a claim, and it reads that rule's
own answers: a phone is settled once
- an examiner answered that it kept the zone its file states ("No, it was in another zone" and "I
  don't know" settle nothing), or gave the zone of a phone whose file states none; or
- the phone's own dated zone records (LEAPP) cover the times read.
A claim that writes its own zone needs no phone's zone, as long as the times were read in the zone
it writes.

Every time a part rests on needs its phone settled, for a day as for a clock time: the zones in use
span more than 24 hours, so every moment falls on two days somewhere. So does a search from one day
to another: another zone moves its ends, and with them what it found or did not find.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable
from datetime import datetime

from core import zones
from core.audit import assumption_filler as filler
from core.audit import case_events
from core.audit.zone_hold import ZoneHold
from core.contracts import TimeWindow
from core.enrich.local_time import device_zone
from core.identity import aliases

VERSION = "0.1.0"

# How a part names a time of day or a day, read outside double quotes: the filler's own patterns,
# and what it leaves unread. A match can only hold a verdict back.
_DATED = (
    filler._ANY_TIME_RE,  # "9:04 p.m.", "21:04", "noon"
    filler._LOOSE_TIME_RE,  # "at 9"
    filler._PART_OF_DAY_RE,  # "that night", "the early hours"
    filler._DATE_RE,
    filler._NUM_DATE_RE,
    filler._MONTH_YEAR_RE,
    filler._DAY_WORD_RE,  # "Tuesday", "today"
    filler._RELATIVE_DAY_RE,  # "the next day", "two days later"
    re.compile(
        r"\b\d{4}-\d\d-\d\d\b|\b\d{1,2}/\d{1,2}(?:/\d\d)?\b|\b\d{3,4} hours\b|\bo['’]clock\b"
        r"|\b(?:that|this|same|each|every|one|single|first|last|whole|next)"
        r" (?:day|week|month|year)\b"
        rf"|\b(?:in|during|throughout|of|early|late|mid-?) ?(?:(?:19|20)\d\d|{filler._MONTH_RE})\b"
        r"|\b(?:daily|nightly|weekly|tomorrow)\b",
        re.I,
    ),
)


def names_a_time(conn: sqlite3.Connection, words: str) -> bool:
    """Whether a part's own words give a time of day or a day, or an event the case dates."""
    own = filler._unquoted(words)
    return any(rx.search(own) for rx in _DATED) or any(
        aliases.spans(aliases.without_the(e.name), own) for e in case_events.stored(conn)
    )


def _written(claim: str) -> str | None:
    """The zone the claim writes for its times, or None: none, two, or one code cannot read."""
    try:
        return filler.written_zone(claim, claim)
    except filler.Reject:
        return None


def zones_unknown(
    hold: ZoneHold,
    claim: str,
    words: str,
    records: Iterable[tuple[str | None, datetime]],
    searched: Iterable[tuple[str, datetime | None, datetime | None]] = (),
) -> tuple[str, ...]:
    """The phones a part waits for. records: the phone and time of every record it rests on, cited
    or found by its searches. searched: for each search of its that has a first or a last day, each
    phone it looked on and those two moments (None: no such end)."""
    conn = hold.conn
    read: list[tuple[str, datetime | None, datetime | None]] = list(searched)
    if names_a_time(conn, words):
        read += [(did, at, at) for did, at in records if did]
    own = _written(claim)
    # a zone in words Mabillon cannot read ("(UTC-05:00) Indiana (East)") is none: an expert gives
    # the phone's zone
    phones = conn.execute("SELECT id, timezone FROM devices")
    stated = {did for did, tz in phones if zones.stated_zone(tz)}
    settled = hold.kept | (zones.given_zones(conn).keys() - stated)
    waits = set()
    for did, start, end in read:
        zone = device_zone(conn, did)
        ends = [at.astimezone(zone) for at in (start, end) if at is not None]
        if own and (
            zone is None
            or all(t.utcoffset() == filler.zone_offset(own, t.replace(tzinfo=None)) for t in ends)
        ):
            continue
        if zone is not None and did in settled:
            continue
        if zone is not None and start and end:
            window = TimeWindow(start_utc=start, end_utc=end, tz=zone.key, raw="")
            if hold._covers(did, window):
                continue
        waits.add(did)
    return tuple(sorted(waits))
