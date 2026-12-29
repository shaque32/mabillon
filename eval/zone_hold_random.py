"""The phone-zone hold made fast (core/audit/zone_hold.py ZoneHold.judge, the checks' kept reads)
against the hold as signed and first built (commit de561e2f, kept below as RefZoneHold, which
runs every zone and every pair of zones it names): on invented phones, the same results. No
model, no key, no network; every value is invented.

    python -m eval.zone_hold_random [--logs 5000] [--seed 1] [--jobs 4] [--out OUT.json]

Each log is a small case built in memory: one to three phones (most stating New York, some
another zone or none), several sources (full extractions and curated reports), the phones'
owners stipulated, records packed within 26 hours of each end of a window (messages one way and
the other, group and one-sided rows, rows on other apps, stored services, calls of each
direction and kind, calls naming no side, locations), and a source whose first or last record
falls between two zones' readings of a window end. Its claim holds one to three assumptions
(counts, absences, record times of messages and calls, callers, weekdays) on a window a minute,
an hour, a day, days or a month long, near a change of daylight saving time or not. Both holds
run every check of the claim and its near miss, as core/pipeline.py does. Any difference in
which results are held, an outcome, a detail, what was searched, the records, or a near miss
is printed; the script exits 1 on any. --out writes every result, so a run on another code tree
(the checks before they kept their reads) can be compared too.
"""

from __future__ import annotations

import argparse
import bisect
import json
import multiprocessing
import random
import sqlite3
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from core import zones
from core.audit import checks as checks_mod
from core.audit import zone_hold
from core.audit.assumptions import instantiate
from core.audit.zone_hold import (
    KEPT,
    PAIR_LONG,
    _leapp_covered,
    _offset,
    _parse,
    _written_zone,
    answers,
    asked,
    pair,
    reps,
    reread,
    with_window,
)
from core.contracts import Assumption, CheckOutcome, CheckResult, TimeWindow
from core.db import apply_schema, connect

# ---------------------------------------------------------------- the hold as first built


@dataclass
class RefZoneHold:
    """Built once per audit run. `check` runs one check with the hold; `after` runs a check's
    near-miss step with the hold."""

    conn: sqlite3.Connection
    stated: dict[str, str] = field(default_factory=dict)  # device -> zone its file states
    kept: set[str] = field(default_factory=set)  # devices the examiner said kept their zone
    answered: dict[str, str] = field(default_factory=dict)  # device -> OTHER or UNKNOWN
    covered: dict[str, tuple[datetime, datetime]] = field(default_factory=dict)  # LEAPP
    held: dict[str, str] = field(default_factory=dict)  # check result id -> why it waits
    reruns: int = 0
    _times: list[datetime] | None = None

    @classmethod
    def build(cls, conn: sqlite3.Connection) -> RefZoneHold:
        h = cls(conn)
        for did, _label, zone in asked(conn):
            h.stated[did] = zone
        given = answers(conn)
        h.kept = {did for did, a in given.items() if a.answer == KEPT}
        h.answered = {did: a.answer for did, a in given.items() if a.answer != KEPT}
        h.covered = _leapp_covered(conn)
        return h

    # the words a held result's added sentence starts with, as the product writes them (they
    # follow the answers given, 2026-12-29; what is held is the first build's)
    mark = zone_hold.ZoneHold.mark

    # -- which results the hold reads

    def phones(self, a: Assumption) -> list[str]:
        """The phones whose file-stated zone a check of this assumption reads its window in, or
        [] when it is not read in such a zone or never waits."""
        w = a.params.window
        if w is None or _written_zone(w.raw or ""):
            return []
        mine = [d for d, z in self.stated.items() if z == w.tz]
        if a.params.device_ids:
            named = [d for d in mine if d in a.params.device_ids]
            mine = named or mine
        if not mine:
            return []
        if all(d in self.kept for d in mine):
            return []
        if all(self._covers(d, w) for d in mine):
            return []
        return mine

    def _covers(self, did: str, w: TimeWindow) -> bool:
        span = self.covered.get(did)
        return span is not None and span[0] <= w.start_utc and w.end_utc <= span[1]

    def others(self, w: TimeWindow) -> list[str]:
        """One zone for each UTC offset in use that day other than the window's own."""
        own = (_offset(w.tz, w.start_utc), _offset(w.tz, w.end_utc))
        return [
            z
            for z in reps(w.start_utc.date().isoformat())
            if (_offset(z, w.start_utc), _offset(z, w.end_utc)) != own
        ]

    def _sig(self, w: TimeWindow) -> tuple[int, int]:
        if self._times is None:
            ts: list[datetime] = []
            for table in ("messages", "calls", "locations"):
                for (x,) in self.conn.execute(
                    f"SELECT ts_utc FROM {table} WHERE ts_utc IS NOT NULL"  # noqa: S608
                ):
                    t = _parse(x)
                    if t is not None:
                        ts.append(t)
            self._times = sorted(ts)
        return (
            bisect.bisect_left(self._times, w.start_utc),
            bisect.bisect_right(self._times, w.end_utc),
        )

    def pairs(self, w: TimeWindow) -> list[TimeWindow]:
        """Windows whose two ends sit in two zones, one for each distinct set of records inside
        them that no single zone gives. None for a window of an hour or less."""
        if w.end_utc - w.start_utc <= PAIR_LONG:
            return []
        zs = [*reps(w.start_utc.date().isoformat()), w.tz]
        seen = {self._sig(reread(w, z)) for z in zs}
        out = []
        for a in zs:
            for b in zs:
                if a == b:
                    continue
                x = pair(w, a, b)
                if x is None:
                    continue
                g = self._sig(x)
                if g not in seen:
                    seen.add(g)
                    out.append(x)
        return out

    # -- the hold

    def check(self, chk: object, a: Assumption, conn: sqlite3.Connection) -> CheckResult:
        """chk.run(a, conn), held when another zone would give another pass, fail or
        inconclusive."""
        r: CheckResult = chk.run(a, conn)  # type: ignore[attr-defined]
        if r.outcome not in (CheckOutcome.PASS, CheckOutcome.FAIL):
            return r
        if not self.phones(a):
            return r
        w = a.params.window
        if w is None:  # phones() is empty for an assumption with no window
            return r
        why = None
        for z in self.others(w):
            got = self._run(chk, with_window(a, reread(w, z)), conn, z)
            if got.outcome is not r.outcome:
                why = f"read in {z} it would be {got.outcome.value}"
                break
        if why is None:
            for x in self.pairs(w):
                got = self._run(chk, with_window(a, x), conn, w.tz)
                if got.outcome is not r.outcome:
                    why = (
                        "read with its start and its end in two zones it would be "
                        f"{got.outcome.value}"
                    )
                    break
        if why is None:
            return r
        self.held[r.id] = why
        return r.model_copy(
            update={
                "outcome": CheckOutcome.INCONCLUSIVE,
                "detail": f"{r.detail} {self.mark(a)} read in {w.tz} it is {r.outcome.value}; "
                f"{why}.",
            }
        )

    def _run(self, chk: object, a: Assumption, conn: sqlite3.Connection, zone: str) -> CheckResult:
        self.reruns += 1
        with zones.read_as(zone):
            return chk.run(a, conn)  # type: ignore[attr-defined]

    def after(
        self,
        chk: object,
        claim: Sequence[Assumption],
        checks: Sequence[CheckResult],
        conn: sqlite3.Connection,
        run_all: Callable[[Sequence[Assumption]], list[CheckResult]],
    ) -> list[CheckResult]:
        """chk.after(...) with the near miss held: a near miss is kept only when every zone
        tried, and every pair of zones for a window over an hour, gives the same record for the
        same assumption. run_all runs the claim's own checks (with this hold) on assumptions."""
        out: list[CheckResult] = chk.after(claim, checks, conn)  # type: ignore[attr-defined]
        held = [a for a in claim if self.phones(a)]
        if not out or not held:
            return out
        w0 = held[0].params.window
        if w0 is None:
            return out
        tries: list[tuple[str, Callable[[TimeWindow], TimeWindow]]] = [
            (z, lambda w, z=z: reread(w, z)) for z in self.others(w0)
        ]
        for x in self.pairs(w0):
            tries.append(
                (
                    w0.tz,
                    lambda w, x=x: (
                        x if (w.start_utc, w.end_utc) == (w0.start_utc, w0.end_utc) else w
                    ),
                )
            )
        keep = list(out)
        for zone, move in tries:
            if not keep:
                break
            made = [with_window(a, move(a.params.window)) if a.params.window else a for a in claim]
            with zones.read_as(zone):
                self.reruns += 1
                got = chk.after(made, run_all(made), conn)  # type: ignore[attr-defined]
            have = {(g.assumption_id, tuple(g.record_ids)) for g in got}
            keep = [r for r in keep if (r.assumption_id, tuple(r.record_ids)) in have]
        for r in out:
            if r not in keep:
                self.held[r.id] = "another zone gives another nearest record, or none"
        return keep


# ---------------------------------------------------------------- invented phones

NY = "America/New_York"
# --file-zone: every phone whose file states a zone states this one instead ("UTC" too);
# --answer: the examiner's answer for every phone asked, before the holds run.
FILE_ZONE: str | None = None
ANSWER: str | None = None
OTHER_ZONES = (
    "Europe/London",
    "Asia/Kolkata",
    "Australia/Lord_Howe",
    "Pacific/Chatham",
    "America/Phoenix",
    "Asia/Kathmandu",
    "America/Sao_Paulo",
)
# days near a change of daylight saving time somewhere, and ordinary ones
DAYS = (
    "2026-03-08",
    "2026-03-29",
    "2026-04-05",
    "2026-09-27",
    "2026-10-04",
    "2026-10-25",
    "2026-11-01",
    "2026-03-05",
    "2026-03-19",
    "2026-06-15",
    "2026-01-31",
    "2026-12-31",
)
BODIES = (
    "ok",
    "its done",
    "Its done",
    "see you tuesday",
    "see you on Tuesday",
    "meet at noon",
    "on friday then",
    "call me",
    "done",
    "the package is here",
    "the package is there",
    "Monday works",
    "ok see you",
)
EXPERT = "expert:Random Log"
_ROW = 0


def _ts(rng: random.Random, t: datetime, style: int) -> str:
    t = t.astimezone(UTC)
    if style == 0:
        return t.strftime("%Y-%m-%dT%H:%M:%SZ")
    if style == 1:
        return t.replace(microsecond=0).isoformat()  # +00:00
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{rng.randrange(1000):03d}Z"


def _window(rng: random.Random, tz: str) -> TimeWindow:
    day = datetime.fromisoformat(rng.choice(DAYS))
    kind = rng.choice(("minute", "minute", "hour", "day", "day", "days", "month", "hours"))
    if kind == "minute":
        start = day.replace(hour=rng.randrange(24), minute=rng.randrange(60))
        end = start + timedelta(minutes=1)
    elif kind == "hour":
        start = day.replace(hour=rng.randrange(24))
        end = start + timedelta(hours=1)
    elif kind == "hours":
        start = day.replace(hour=rng.randrange(20))
        end = start + timedelta(hours=rng.choice((1, 2, 3)), seconds=rng.choice((0, 1)))
    elif kind == "day":
        start, end = day, day + timedelta(days=1)
    elif kind == "days":
        start = day - timedelta(days=rng.randrange(3))
        end = start + timedelta(days=rng.randrange(2, 7))
    else:
        start = day.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
    zi = ZoneInfo(tz)
    s = start.replace(tzinfo=zi).astimezone(UTC)
    e = end.replace(tzinfo=zi).astimezone(UTC) - timedelta(microseconds=1)
    raw = rng.choice(("on that day", "in that window", "then", "at 2:31 p.m. EST", "that week"))
    if raw.endswith("EST") and rng.random() < 0.7:
        raw = "at that time"
    return TimeWindow(start_utc=s, end_utc=max(e, s), tz=tz, raw=raw)


def build_log(seed: int) -> tuple[sqlite3.Connection, list[Assumption]]:
    global _ROW
    _ROW = 0  # record ids depend on the seed alone
    rng = random.Random(seed)  # noqa: S311  (invented data)
    conn = connect(":memory:")
    apply_schema(conn)
    n = rng.choice((1, 2, 2, 3))
    phones = []
    for i in range(n):
        sid, did = f"src{i}", f"dev:{i}"
        fidelity = rng.choices(("full_extraction", "curated_report"), (3, 1))[0]
        tz = rng.choices((NY, rng.choice(OTHER_ZONES), None), (7, 2, 1))[0]
        if FILE_ZONE is not None and tz is not None:
            tz = FILE_ZONE
        conn.execute(
            "INSERT INTO sources VALUES (?, 'synthetic', ?, 'file_system', 'f', '0', NULL, NULL,"
            " NULL, '2026-12-01T00:00:00Z')",
            (sid, fidelity),
        )
        conn.execute(
            "INSERT INTO devices VALUES (?, ?, 'x', ?, NULL, NULL, ?)", (did, sid, f"Phone {i}", tz)
        )
        phones.append((sid, did, tz, rng.randrange(3)))
    people = [f"person:p{i}" for i in range(n)] + ["person:x"]
    for i, pid in enumerate(people):
        conn.execute("INSERT INTO persons VALUES (?, ?, ?)", (pid, f"P{i}", EXPERT))
    for i, (_sid, did, _tz, _style) in enumerate(phones):
        status = rng.choices(("confirmed", "proposed"), (9, 1))[0]
        conn.execute(
            "INSERT INTO stipulations VALUES (?, 'device_owner', ?, ?, ?, ?, ?, ?)",
            (
                f"stip:device_owner:{did}",
                did,
                people[i],
                "owner",
                status,
                EXPERT if status == "confirmed" else None,
                "2026-12-01T00:00:00Z" if status == "confirmed" else None,
            ),
        )
    numbers = {pid: f"+1555000000{i}" for i, pid in enumerate(people)}
    strangers = ["+15559990001", "+15559990002"]
    accounts: dict[str, dict[str, str]] = {}  # source -> label -> account id
    for i, (sid, did, _tz, _style) in enumerate(phones):
        acc = {}
        rows = [
            (f"a:{sid}:own", did, "SMS", numbers[people[i]]),
            (f"a:{sid}:wa", did, "WhatsApp", numbers[people[i]] + "@s.whatsapp.net"),
        ]
        for j, pid in enumerate(people[:-1]):
            if j != i:
                rows.append((f"a:{sid}:p{j}", None, "SMS", numbers[pid]))
                if rng.random() < 0.3:  # the same number in another spelling
                    rows.append((f"a:{sid}:p{j}b", None, "SMS", numbers[pid][2:]))
        rows += [
            (f"a:{sid}:s{k}", None, rng.choice(("SMS", "WhatsApp")), s)
            for k, s in enumerate(strangers)
        ]
        for aid, dev, app, ident in rows:
            conn.execute(
                "INSERT INTO accounts VALUES (?, ?, 'x', ?, ?, ?, NULL)",
                (aid, sid, dev, app, ident),
            )
            acc[aid.split(":")[-1]] = aid
        accounts[sid] = acc
        for app in ("SMS", "WhatsApp", "Native Messages"):
            conn.execute(
                "INSERT INTO threads VALUES (?, ?, 'x', ?, ?, NULL)",
                (f"t:{sid}:{app}", sid, did, app),
            )
    if rng.random() < 0.3 and n > 1:  # a confirmed link of a stranger to the last person
        conn.execute(
            "INSERT INTO identity_links VALUES ('link:1', ?, 'person:x', 'confirmed', 'confirmed',"
            " 'test', ?, '2026-12-01T00:00:00Z')",
            (accounts["src0"]["s0"], EXPERT),
        )
    tz = rng.choice([p[2] for p in phones if p[2]] or [NY]) if rng.random() < 0.85 else "UTC"
    windows = [_window(rng, tz)]
    if rng.random() < 0.3:
        windows.append(_window(rng, tz))
    # records packed within 26 hours of each end of each window, on some sources only near one
    near = [w.start_utc for w in windows] + [w.end_utc for w in windows]
    for sid, did, _tz, style in phones:
        acc = accounts[sid]
        ends = near if rng.random() < 0.6 else [rng.choice(near)]
        times = [
            e + timedelta(seconds=rng.randrange(-26 * 3600, 26 * 3600))
            for e in ends
            for _ in range(rng.randrange(0, 12))
        ]
        times += [
            rng.choice(near) + timedelta(seconds=rng.choice((-1, 0, 1, 59, 60)))
            for _ in range(rng.randrange(3))
        ]
        times += [
            w.start_utc + (w.end_utc - w.start_utc) * rng.random()
            for w in windows
            for _ in range(rng.randrange(3))
        ]
        others = [k for k in acc if k not in ("own", "wa")]
        for t in times:
            _ROW += 1
            ts = _ts(rng, t, style) if rng.random() > 0.03 else None
            if rng.random() < 0.65:
                mid = f"m:{sid}:{_ROW}"
                other = acc[rng.choice(others)]
                kind = rng.choices(("out", "in", "nosender", "norecip", "group"), (5, 5, 1, 1, 1))[
                    0
                ]
                app = rng.choices(("SMS", "WhatsApp", "Native Messages"), (6, 2, 2))[0]
                sender = {
                    "out": acc["own"],
                    "in": other,
                    "nosender": None,
                    "norecip": other,
                    "group": acc["own"],
                }[kind]
                recips = {
                    "out": [other],
                    "in": [acc["own"]],
                    "nosender": [acc["own"]],
                    "norecip": [],
                    "group": [other, acc[rng.choice(others)]],
                }[kind]
                direction = {"out": "outgoing", "in": "incoming", "group": "outgoing"}.get(
                    kind, "unknown"
                )
                conn.execute(
                    "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
                    " direction, ts_utc, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        mid,
                        sid,
                        f"x{_ROW}",
                        f"t:{sid}:{app}",
                        sender,
                        direction,
                        ts,
                        rng.choice(BODIES),
                    ),
                )
                for r in dict.fromkeys(recips):
                    conn.execute(
                        "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
                        (mid, r),
                    )
                if rng.random() < 0.3:
                    sv = rng.choice(("sms", "mms", "imessage"))
                    conn.execute(
                        "INSERT INTO message_services VALUES (?, ?, ?)",
                        (mid, sv, rng.choice((None, sv.upper()))),
                    )
            elif rng.random() < 0.9:
                cid = f"c:{sid}:{_ROW}"
                other = acc[rng.choice(others)]
                way = rng.choice(("incoming", "outgoing", "missed", "unknown"))
                frm, to = (acc["own"], other) if way == "outgoing" else (other, acc["own"])
                if rng.random() < 0.1:
                    frm, to = (None, None) if rng.random() < 0.5 else (frm, None)
                conn.execute(
                    "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
                    " to_account_id, direction, ts_utc, duration_s) VALUES (?, ?, ?, ?, ?, ?,"
                    " ?, ?, ?, ?)",
                    (
                        cid,
                        sid,
                        f"x{_ROW}",
                        did,
                        rng.choice(("Phone", "Phone", "WhatsApp")),
                        frm,
                        to,
                        way,
                        ts,
                        rng.choice((None, 0, 5, 30, 61, 300)),
                    ),
                )
                if rng.random() < 0.3:
                    conn.execute(
                        "INSERT INTO call_kinds VALUES (?, ?, NULL)",
                        (cid, rng.choice(("voice", "video", "voicemail"))),
                    )
            else:
                conn.execute(
                    "INSERT INTO locations (id, source_id, locator, device_id, ts_utc, lat, lon)"
                    " VALUES (?, ?, ?, ?, ?, 0, 0)",
                    (f"l:{sid}:{_ROW}", sid, f"x{_ROW}", did, ts),
                )
    made: list[Assumption] = []
    two = people[:2] if n > 1 else people[:1]
    party: dict = (
        {"person_ids": two}
        if len(two) == 2
        else {"person_ids": two, "account_ids": [accounts["src0"]["s0"]]}
    )
    if rng.random() < 0.2:
        pick = rng.choice([k for k in accounts["src0"] if k not in ("own", "wa")])
        party = {"person_ids": people[:1], "account_ids": [accounts["src0"][pick]]}
    src0, dev0, _tz0, style0 = phones[0]
    acc0 = accounts[src0]
    own = acc0["own"]
    other = party["account_ids"][0] if "account_ids" in party else acc0.get("p1", acc0["s0"])

    def put_message(t: datetime, body: str, app: str = "SMS") -> None:
        global _ROW
        _ROW += 1
        mid = f"m:{src0}:{_ROW}"
        out = rng.random() < 0.5
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                mid,
                src0,
                f"x{_ROW}",
                f"t:{src0}:{app}",
                own if out else other,
                "outgoing" if out else "incoming",
                _ts(rng, t, style0),
                body,
            ),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
            (mid, other if out else own),
        )

    def put_call(t: datetime, way: str | None = None) -> None:
        global _ROW
        _ROW += 1
        way = way or rng.choice(("incoming", "outgoing", "outgoing", "missed"))
        frm, to = (own, other) if way == "outgoing" else (other, own)
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES (?, ?, ?, ?, 'Phone', ?, ?,"
            " ?, ?, ?)",
            (
                f"c:{src0}:{_ROW}",
                src0,
                f"x{_ROW}",
                dev0,
                frm,
                to,
                way,
                _ts(rng, t, style0),
                rng.choice((5, 30, 61, 300)),
            ),
        )

    def at(w: TimeWindow) -> datetime:
        """Inside the window, near one of its ends, or outside it."""
        where = rng.choice(("in", "edge", "edge", "out"))
        if where == "in":
            return w.start_utc + (w.end_utc - w.start_utc) * rng.random()
        if where == "edge":
            end = rng.choice((w.start_utc, w.end_utc))
            return end + timedelta(seconds=rng.randrange(-14 * 3600, 14 * 3600))
        return w.end_utc + timedelta(hours=rng.choice((1, 2, 5, 24, -30)))

    def minute(t: datetime, tz: str) -> TimeWindow:
        local = t.astimezone(ZoneInfo(tz)).replace(second=0, microsecond=0, tzinfo=None)
        local += timedelta(hours=rng.choice((0, 0, 0, 1, -1, 5)))
        s = local.replace(tzinfo=ZoneInfo(tz)).astimezone(UTC)
        shown = s.astimezone(ZoneInfo(tz))
        raw = f"at {shown.hour % 12 or 12}:{shown.minute:02d} {'ap'[shown.hour >= 12]}.m."
        raw += rng.choices(("", " EDT", " that day"), (17, 1, 2))[0]
        return TimeWindow(
            start_utc=s, end_utc=s + timedelta(seconds=59, microseconds=999999), tz=tz, raw=raw
        )

    for _ in range(rng.choice((1, 1, 2, 3))):
        w = rng.choice(windows)
        template = rng.choice(
            (
                "message_count",
                "message_count",
                "no_contact",
                "no_contact",
                "record_time",
                "record_time",
                "record_call",
                "caller",
                "weekday_date",
            )
        )
        for _k in range(rng.randrange(4)):  # a few records between the two near the window
            put_message(at(w), rng.choice(BODIES))
        params: dict = {**party, "window": w}
        if rng.random() < 0.4:
            params["device_ids"] = [rng.choice(phones)[1]]
        channels = rng.choice(([], [], ["SMS"], ["sms"], ["WhatsApp"], ["call"]))
        if template == "message_count":
            params.update(
                count_op=rng.choice(("ge", "le", "eq")),
                expected_count=rng.randrange(4),
                device_ids=params.get("device_ids") or [dev0],
                channels=channels,
            )
            if rng.random() < 0.2:
                params["sent_by"] = [party["person_ids"][0]]
        elif template == "no_contact":
            params["channels"] = channels
            if rng.random() < 0.3:
                put_call(at(w))
        elif template == "record_time":
            quote = f"the blue van {seed} left at nine"
            if rng.random() < 0.25:  # only one word changed, in the window: a near miss
                put_message(w.start_utc + (w.end_utc - w.start_utc) * rng.random(), quote[:-4])
            else:
                put_message(at(w), quote)
            if rng.random() < 0.3:
                put_message(at(w), quote.replace("nine", "ten"))
            if rng.random() < 0.15:
                put_message(at(w), quote, app="WhatsApp")
            params.update(quoted_text=quote, channels=rng.choice(([], ["SMS"])))
        elif template == "record_call":
            template = "record_time"
            t = at(w)
            put_call(t)
            params.update(channels=["call"], window=minute(t, w.tz) if rng.random() < 0.7 else w)
            if rng.random() < 0.3:
                params["duration_s"] = rng.choice((5, 30, 60, 300))
        elif template == "caller":
            t = at(w)
            put_call(t)
            params.update(
                channels=["call"], sent_by=[party["person_ids"][0]], window=minute(t, w.tz)
            )
        else:
            quote = rng.choice(("see you on Tuesday", "Monday works", "on friday then"))
            put_message(at(w), quote)
            params.update(quoted_text=quote)
        try:
            made.append(instantiate("CR", template, params, is_core=rng.random() < 0.9))
        except (ValueError, KeyError):
            continue
    if ANSWER is not None:
        from core.review import actions

        for did, _label, _zone in asked(conn):
            actions.answer_zone_question(conn, did, ANSWER, EXPERT)
    return conn, made


# ---------------------------------------------------------------- the two holds


def _row(r: CheckResult) -> list:
    return [
        r.id,
        r.check_name,
        r.outcome.value,
        r.searched,
        list(r.record_ids),
        list(r.source_ids),
        r.detail,
    ]


def run_hold(conn: sqlite3.Connection, made: list[Assumption], fast: bool) -> dict:
    from contextlib import nullcontext

    hold = zone_hold.ZoneHold.build(conn) if fast else RefZoneHold.build(conn)
    checks = checks_mod.create(conn)
    try:
        from core.audit.checks._common import reads_kept
    except ImportError:  # a code tree before the checks kept their reads
        reads_kept = None  # type: ignore[assignment]
    judge = getattr(hold, "judge", None) if fast else None

    def run_all(ms: Sequence[Assumption]) -> list[CheckResult]:
        out = []
        for a in ms:
            for chk in checks:
                ap = getattr(chk, "applies_to", None)
                if ap is None or ap(a):
                    out.append(judge(chk, a, conn) if judge else chk.run(a, conn))
        return out

    done: list[CheckResult] = []
    near: list[CheckResult] = []
    try:
        with reads_kept(conn) if fast and reads_kept else nullcontext():
            for a in made:
                for chk in checks:
                    ap = getattr(chk, "applies_to", None)
                    if ap is not None and not ap(a):
                        continue
                    done.append(hold.check(chk, a, conn))
            for chk in checks:
                if getattr(chk, "after", None) is not None:
                    near += hold.after(chk, made, tuple(done), conn, run_all)
    except Exception as exc:  # noqa: BLE001  (both must fail alike)
        return {"error": f"{type(exc).__name__}: {exc}"}
    return {
        "results": [_row(r) for r in [*done, *near]],
        "held": dict(sorted(hold.held.items())),
        "judged": hold.reruns,
        "ran": getattr(hold, "ran", hold.reruns),
    }


def one(seed: int) -> dict:
    conn, made = build_log(seed)
    ref = run_hold(conn, made, fast=False)
    new = run_hold(conn, made, fast=True)
    conn.close()
    same = {k: ref.get(k) for k in ("results", "held", "error")} == {
        k: new.get(k) for k in ("results", "held", "error")
    }
    return {"seed": seed, "assumptions": len(made), "same": same, "ref": ref, "new": new}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--logs", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--out", help="write every log's results here (JSON)")
    ap.add_argument(
        "--against", help="compare every log's results with a file --out wrote on another tree"
    )
    ap.add_argument("--file-zone", help="the zone every phone's file states, such as UTC")
    ap.add_argument("--answer", choices=("kept", "other", "unknown"), help="answer every phone")
    a = ap.parse_args(argv)
    global FILE_ZONE, ANSWER
    FILE_ZONE, ANSWER = a.file_zone, a.answer
    seeds = range(a.seed, a.seed + a.logs)
    t0 = time.time()
    with multiprocessing.Pool(a.jobs) as pool:
        got = pool.map(one, seeds, chunksize=8)
    took = time.time() - t0
    differ = [g["seed"] for g in got if not g["same"]]
    results = sum(len(g["ref"].get("results", [])) for g in got)
    held = sum(len(g["ref"].get("held", {})) for g in got)
    near = sum(1 for g in got for r in g["ref"].get("results", []) if r[1] == "nearest_record")
    outcomes: dict[str, int] = {}
    for g in got:
        for r in g["ref"].get("results", []):
            outcomes[r[2]] = outcomes.get(r[2], 0) + 1
    errors = sum(1 for g in got if "error" in g["ref"])
    print(
        f"{a.logs} logs, {sum(g['assumptions'] for g in got)} assumptions, {results} check "
        f"results {dict(sorted(outcomes.items()))}, {held} held, {near} near misses, "
        f"{errors} logs whose checks raised (alike in both)"
    )
    print(
        f"reference hold: {sum(g['ref'].get('judged', 0) for g in got)} reruns; fast hold: "
        f"{sum(g['new'].get('judged', 0) for g in got)} judged, "
        f"{sum(g['new'].get('ran', 0) for g in got)} check runs; {took:.0f} s"
    )
    print(f"logs that differ: {len(differ)} {differ[:20]}")
    if a.out:
        with open(a.out, "w") as f:
            json.dump({g["seed"]: g["new"] for g in got}, f, sort_keys=True)
    if a.against:
        with open(a.against) as f:
            other = json.load(f)
        keys = ("results", "held", "error")
        apart = [
            g["seed"]
            for g in got
            if {k: g["new"].get(k) for k in keys} != {k: other[str(g["seed"])].get(k) for k in keys}
        ]
        print(f"logs that differ from {a.against}: {len(apart)} {apart[:20]}")
        differ += apart
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
