"""The phone-zone hold (signed by Arsh 2026-12-25, rules draft "phone zone", B-wide with the
pair rule; baker/plans/rules-drafts-2026-12-24-phone-zone/SIGNED.md).

A UFDR, Excel or AXIOM file states one time zone for a phone. It does not say whether the phone
was in another zone earlier. A claim that writes no zone is read in that one zone. So a check
that passes or fails on such a reading is run again, with the claim's same clock time read in
one zone for every UTC offset in use that day. When any of them gives another result, the
result waits: it is stored inconclusive, saying why, until the examiner answers one question
for the phone. A window longer than an hour is also run with its start read in one zone and its
end in another (the pair rule), once per distinct set of records those two ends hold, for a
phone that changed zone inside it. A claim that names one clock time is read as one moment, in
one zone, so a window of an hour or less gets no pairs.

The near miss is held the same way: it is offered only when every zone tried gives the same
record.

Never held: a claim that writes its own zone; a window read in a zone the examiner gave (the
expert's own statement); a LEAPP phone whose own dated zone records cover the window; a phone
the examiner said kept this zone ("Yes, it kept this zone"). "No, it was in another zone" and
"I don't know" keep what waits waiting (the claims stay unproven); until Mabillon can read a
zone per date range, no answer turns another zone on.

Every zone and every pair is judged, but not every one is run (`ZoneHold.judge`): a check's
run is traced (core/audit/checks/_trace.py), and a later zone or pair whose window ends fall in
the same places among the values that run compared them with, and reads no zone the run used, is
given that run's outcome, since it would run the same way. The claim's checks read the case once
(core/audit/checks/_common.reads_kept). Results are those of running each one (eval/
zone_hold_same.py, eval/zone_hold_random.py).

This sits after the checks and changes only their outcome to inconclusive; the verdict rules
(core/audit/rules.py) are not touched. Each answer is the examiner's statement, logged in the
audit log with name and time, and listed in the report like a given zone.
"""

from __future__ import annotations

import bisect
import json
import sqlite3
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from core import db, zones
from core.audit import loose_time
from core.audit.checks import _trace
from core.audit.checks._common import reads_kept
from core.contracts import Assumption, CheckOutcome, CheckResult, TimeWindow

# 1.1.1: an end that is the phone's own first or last record moves with no zone
HOLD_VERSION = "1.1.1"

# The examiner's answer for one phone (core/review/actions.answer_zone_question). The audit log
# is the record: the newest entry for a device is its answer.
ANSWER_ACTION = "device.zone_answer"
# The key of an answer's audit-log entry that names the SHA-256 of the phone's file it was given
# for (1.0.1): an answer stands only while the phone's file is that file.
FILE_KEY = zones.FILE_KEY
KEPT, OTHER, UNKNOWN = "kept", "other", "unknown"
# Signed words, exactly as approved (SIGNED.md): the question and its three answers, in order.
QUESTION = "Was this phone in {zone} on every date its claims name?"
CHOICES: tuple[tuple[str, str], ...] = (
    (KEPT, "Yes, it kept this zone"),
    (OTHER, "No, it was in another zone"),
    (UNKNOWN, "I don't know"),
)
# Beside the window on the claim page and in the report, for a claim with a result that waits.
WAITS_LINE = (
    "The file states one time zone for this phone, {zone}. It does not say whether the phone "
    "was in another zone earlier. Times are read in that zone. This result would be different "
    "if the phone had been in another zone on {date}, so it waits for your answer about the "
    "phone's zone."
)
# Beside the window in place of the signed line once every phone the window is read in is
# answered "No" or "I don't know" (overseer's ruling 2026-12-29 on the fidelity reading: the signed
# line says it waits for an answer, so it shows only while the question is unanswered).
NOT_USED_LINE = (
    "The file states one time zone for this phone, {zone}. Times are read in that zone. This "
    "result would be different if the phone had been in another zone on {date}. The answer about "
    "the phone's zone was \u201c{answer}\u201d, so this result is not used."
)
# The words a held result's detail starts its added sentence with, so pages can tell it is held:
# HELD_MARK while a phone it is read in has no answer, NOT_USED_MARK once each is answered.
HELD_MARK = "Waits for the examiner's answer about this phone's time zone:"
NOT_USED_MARK = "Not used, as the answer about this phone's time zone was"

# The line: a window longer than this also runs with its two ends in two zones.
PAIR_LONG = timedelta(hours=1)
_US = timedelta(microseconds=1)


@dataclass(frozen=True)
class Answer:
    device_id: str
    label: str
    zone: str  # the zone the file states, which the question named
    answer: str  # KEPT, OTHER or UNKNOWN
    actor: str
    at_utc: str


def answers(conn: sqlite3.Connection, by: datetime | None = None) -> dict[str, Answer]:
    """Device id -> the examiner's newest answer for it (given at or before `by`, when given).
    An answer is for the zone it named and the file it was given for: once the file states
    another zone for the phone, or the phone's file is another file (one removed and another
    added under its name: its SHA-256 differs), the question is asked again. An answer that
    names no file (one given before 1.0.1) is read only when it was given after the phone's file
    was imported, so it was given for that file: another file comes in only after the old one is
    removed."""
    newest: dict[str, tuple[Answer, bool]] = {}  # and whether it is for the phone's file now
    try:
        rows = conn.execute(
            "SELECT actor, at_utc, payload_json FROM audit_log WHERE action = ? ORDER BY seq",
            (ANSWER_ACTION,),
        ).fetchall()
        phones = {
            did: (zones.resolve_zone(tz), sha, imported)
            for did, tz, sha, imported in conn.execute(
                "SELECT d.id, d.timezone, s.sha256, s.imported_at_utc FROM devices d"
                " JOIN sources s ON s.id = d.source_id"
            )
        }
    except db.OperationalError:  # a database without the audit log
        return {}
    for actor, at, payload in rows:
        if by is not None and (_parse(at) or by) > by:
            continue
        p = json.loads(payload)
        did = str(p["device_id"])
        if did not in phones:
            continue
        zone, sha, imported = phones[did]
        a = Answer(did, str(p.get("label") or ""), str(p["zone"]), str(p["answer"]), actor, at)
        newest[did] = (a, a.zone == zone and zones.for_its_file(p, at, sha, imported))
    return {did: a for did, (a, now) in newest.items() if now}


def file_of(conn: sqlite3.Connection, device_id: str) -> str:
    """The SHA-256 of the file a phone was imported from, which an answer names (FILE_KEY)."""
    return zones.device_files(conn).get(device_id, "")


def asked(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """(device id, label, zone) of every phone whose zone only its file states: the question is
    asked for each, once, at case setup and on the case screen, whatever zone Mabillon reads the
    phone's times in: a file that says "UTC" states one like any other. A phone with no stated
    zone, or one the examiner gave, is not asked."""
    out = []
    for did, label, tz in conn.execute("SELECT id, label, timezone FROM devices ORDER BY id"):
        zone = zones.resolve_zone(tz)
        if zone and _zone(zone) is not None:
            out.append((did, label or did, zone))
    return out


def _zone(name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):  # OSError: "America", a folder
        return None


@lru_cache(maxsize=1)
def _all_zones() -> tuple[str, ...]:
    return tuple(
        sorted(
            z
            for z in available_timezones()
            if "/" in z and not z.startswith(("Etc/", "SystemV/", "posix/", "right/"))
        )
    )


@lru_cache(maxsize=512)
def reps(day: str) -> tuple[str, ...]:
    """One zone for each UTC offset in use on `day` (and the day after, so a change that day
    counts): at noon UTC of each. 37 on 2026-03-12 from current tzdata."""
    t0 = datetime.fromisoformat(day).replace(hour=12, tzinfo=UTC)
    seen: dict[tuple, str] = {}
    for z in sorted(_all_zones(), key=lambda z: (z.startswith(("Antarctica/", "Arctic/")), z)):
        zi = ZoneInfo(z)
        key = (t0.astimezone(zi).utcoffset(), (t0 + timedelta(days=1)).astimezone(zi).utcoffset())
        seen.setdefault(key, z)
    return tuple(sorted(seen.values()))


def _offset(zone: str, t: datetime) -> timedelta | None:
    return t.astimezone(ZoneInfo(zone)).utcoffset()


def reread(w: TimeWindow, zone: str) -> TimeWindow:
    """The same clock-time range read in another zone."""
    return pair(w, zone, zone) or w


def pair(w: TimeWindow, start_zone: str, end_zone: str) -> TimeWindow | None:
    """The same clock-time range, its start read in one zone and its end in another; None when it
    would then end before it starts. An end that is the phone's own first or last record ("never
    communicated", "before May 1") is an instant the file gives: no zone moves it (find W27)."""
    old = ZoneInfo(w.tz)
    s = w.start_utc.astimezone(old).replace(tzinfo=None).replace(tzinfo=ZoneInfo(start_zone))
    e = (w.end_utc + _US).astimezone(old).replace(tzinfo=None).replace(tzinfo=ZoneInfo(end_zone))
    first, last = loose_time.fixed_ends(w.raw or "")
    s = w.start_utc if first else s.astimezone(UTC)
    e = w.end_utc if last else e.astimezone(UTC) - _US
    if e < s:
        return None
    tz = start_zone if start_zone == end_zone else w.tz
    return w.model_copy(update={"start_utc": s, "end_utc": e, "tz": tz})


def with_window(a: Assumption, w: TimeWindow) -> Assumption:
    return a.model_copy(update={"params": a.params.model_copy(update={"window": w})})


def _written_zone(raw: str, claim: str = "") -> bool:
    """Whether the window's words write a zone, or the claim writes one right after them (the
    model's words may stop before it: "at 9:05 p.m." of "at 9:05 p.m. EDT", find W28). Where the
    claim holds the words more than once, a zone must follow each: which of them the window is
    from is not known."""
    from core.audit.assumption_filler import _nfc, _written_zone_spans

    if _written_zone_spans(raw, raw):
        return True
    text = _nfc(claim)
    words = loose_time.copied(_nfc(raw.strip()), text)
    if not words:
        return False
    times = sum(text.startswith(words, i) for i in range(len(text)))
    return 0 < times <= len(_written_zone_spans(words, claim))


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


@dataclass
class ZoneHold:
    """Built once per audit run. `check` runs one check with the hold; `after` runs a check's
    near-miss step with the hold."""

    conn: sqlite3.Connection
    stated: dict[str, str] = field(default_factory=dict)  # device -> zone its file states
    kept: set[str] = field(default_factory=set)  # devices the examiner said kept their zone
    answered: dict[str, str] = field(default_factory=dict)  # device -> OTHER or UNKNOWN
    given: dict[str, str] = field(default_factory=dict)  # device -> zone the examiner gave
    # LEAPP: the stretches the phone's own dated zone records run through
    covered: dict[str, list[zones.Stretch]] = field(default_factory=dict)
    held: dict[str, str] = field(default_factory=dict)  # check result id -> why it waits
    # assumption id -> the phones (not said to have kept their zone) whose near miss the hold
    # dropped; the pipeline writes them in the claim's audit-log entry (NEAR_HELD)
    near_held: dict[str, list[str]] = field(default_factory=dict)
    reruns: int = 0  # zones and pairs judged
    ran: int = 0  # check runs those took (`judge`)
    seconds: float = 0.0  # spent judging other zones and pairs, the near miss's too
    _times: list[datetime] | None = None
    _claims: dict[str, str] | None = None  # claim id -> its text, read once
    # (check, assumption but its window) -> the window's words -> (zone or None, comparisons)
    # -> (those comparisons, where a window's ends fall among them -> the result)
    _runs: dict[tuple, dict[str, dict[tuple, tuple[_trace.Shape, dict[tuple, CheckResult]]]]] = (
        field(default_factory=dict)
    )

    @classmethod
    def build(cls, conn: sqlite3.Connection) -> ZoneHold:
        h = cls(conn)
        for did, _label, zone in asked(conn):
            h.stated[did] = zone
        given = answers(conn)
        h.kept = {did for did, a in given.items() if a.answer == KEPT}
        h.answered = {did: a.answer for did, a in given.items() if a.answer != KEPT}
        h.covered = leapp_covered(conn)
        h.given = {
            did: z
            for did, (tz, _by, _at) in zones.given_zones(conn).items()
            if (z := zones.resolve_zone(tz))
        }
        return h

    # -- which results the hold reads

    def phones(self, a: Assumption) -> list[str]:
        """The phones whose file-stated zone a check of this assumption reads its window in, or
        [] when it is not read in such a zone or never waits."""
        w = a.params.window
        if w is None or _written_zone(w.raw or "", self._claim_text(a.claim_id)):
            return []
        mine = [d for d, z in self.stated.items() if z == w.tz]
        if a.params.device_ids:
            # the phones it names; only when none of them states this zone, every phone whose
            # file does, unless the examiner gave this zone for one it names (overseer's ruling
            # 2026-12-29: a phone whose zone the examiner gave never waits)
            named = [d for d in mine if d in a.params.device_ids]
            if named:
                mine = named
            elif any(self.given.get(d) == w.tz for d in a.params.device_ids):
                mine = []
        # never held, one phone at a time: a phone answered "Yes, it kept this zone", and a LEAPP
        # phone whose own dated zone records cover the window (Claude duet on e0e6013f: a mix of
        # the two held the covered phone). One the examiner said was in another zone, or does not
        # know of, is never covered (overseer's ruling 2026-12-30)
        return [d for d in mine if d not in self.kept and not self._covers(d, w)]

    def _claim_text(self, claim_id: str) -> str:
        if self._claims is None:
            try:
                self._claims = dict(self.conn.execute("SELECT id, text FROM claims"))
            except db.OperationalError:  # a case without claims (a test's)
                self._claims = {}
        return self._claims.get(claim_id, "")

    def _covers(self, did: str, w: TimeWindow) -> bool:
        return did not in self.answered and zones.stretches_cover(
            self.covered.get(did, ()), w.start_utc, w.end_utc
        )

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
        with reads_kept(conn):
            return self._check(chk, a, conn)

    def _check(self, chk: object, a: Assumption, conn: sqlite3.Connection) -> CheckResult:
        r: CheckResult = chk.run(a, conn)  # type: ignore[attr-defined]
        if r.outcome not in (CheckOutcome.PASS, CheckOutcome.FAIL):
            return r
        if not self.phones(a):
            return r
        w = a.params.window
        if w is None:  # phones() is empty for an assumption with no window
            return r
        began = time.perf_counter()
        try:
            why = self._why(chk, a, conn, r.outcome, w)
        finally:
            self.seconds += time.perf_counter() - began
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

    def mark(self, a: Assumption) -> str:
        """The words a held result's added sentence starts with: HELD_MARK while a phone it is
        read in has no answer; once each is answered "No" or "I don't know", NOT_USED_MARK and
        the answers given."""
        mine = [d for d in self.phones(a) if d not in self.kept]
        if not mine or any(d not in self.answered for d in mine):
            return HELD_MARK
        return f"{NOT_USED_MARK} {_said(self.answered[d] for d in mine)}:"

    def _why(
        self,
        chk: object,
        a: Assumption,
        conn: sqlite3.Connection,
        outcome: CheckOutcome,
        w: TimeWindow,
    ) -> str | None:
        """Why the result waits: the first zone, then the first pair of zones, that gives
        another outcome; None when every one gives this one. The phones in question are this
        assumption's: a reread window names another zone, which no phone of these states."""
        moved = self.moving(a)
        for z in self.others(w):
            got = self._run(chk, with_window(a, reread(w, z)), conn, z, moved)
            if got.outcome is not outcome:
                return f"read in {z} it would be {got.outcome.value}"
        for x in self.pairs(w):
            got = self._run(chk, with_window(a, x), conn, w.tz, moved)
            if got.outcome is not outcome:
                return (
                    f"read with its start and its end in two zones it would be {got.outcome.value}"
                )
        return None

    def moving(self, a: Assumption) -> list[str]:
        """The phones in question for this assumption: those a rerun reads in another zone.
        Every other phone (a zone the examiner gave, a file that states another zone, none, or
        one the examiner said kept its zone) stays as it is."""
        return [d for d in self.phones(a) if d not in self.kept]

    def _run(
        self, chk: object, a: Assumption, conn: sqlite3.Connection, zone: str, moved: list[str]
    ) -> CheckResult:
        """chk run on `a` (its window reread) with the phones `moved` read as `zone`."""
        self.reruns += 1
        with zones.read_as(zone, moved):
            return self.judge(chk, a, conn)

    def judge(self, chk: object, a: Assumption, conn: sqlite3.Connection) -> CheckResult:
        """chk.run(a, conn) with every phone read as the zone `zones.read_as` gives now. Every
        zone and pair is judged; a run is made only where no earlier one stands for it.

        A check of core/audit/checks (a TemplateCheck: it only reads the database) is run with
        its window's ends and zones traced (core/audit/checks/_trace.py). An earlier run of the
        same check and assumption stands for this one when it used its window's ends only in
        comparisons (outside the words of its detail), each end of this window falls in the same
        place among the values it was compared with, and it used no zone outside its words, or
        this one reads the same zones. This run would then take the same path: its result is
        that run's, the same outcome and records, with that window's words. The hold reads only
        outcomes from it (and the near miss, the outcome of each check)."""
        from core.audit.checks.base import TemplateCheck

        w = a.params.window
        forced = zones.reading_as()
        if not isinstance(chk, TemplateCheck) or w is None or forced is None:
            self.ran += 1
            return chk.run(a, conn)  # type: ignore[attr-defined]
        bare = a.model_copy(update={"params": a.params.model_copy(update={"window": None})})
        words = self._runs.setdefault(
            (type(chk), chk.name, chk.version, bare.model_dump_json()), {}
        )
        runs = words.setdefault(w.raw, {})  # the window's words are not traced: alike or apart
        zone = (str.__str__(forced), w.tz, zones.reading_phones())
        for (zone_of, _sig), (shape, results) in runs.items():
            if zone_of is not None and zone_of != zone:
                continue
            got = results.get(shape.key(w.start_utc, w.end_utc))
            if got is not None:
                return got
        trace = _trace.Trace()
        traced = w.model_copy(
            update=_trace.traced_window_values(w.start_utc, w.end_utc, w.tz, trace)
        )
        with zones.read_as(_trace.Zone(zone[0], trace), zone[2]), trace.on():
            r = chk.run(with_window(a, traced), conn)
        self.ran += 1
        shape = trace.shape()
        if shape is not None:
            _shape, results = runs.setdefault(
                (zone if trace.zone_used else None, shape.sig), (shape, {})
            )
            results[_shape.key(w.start_utc, w.end_utc)] = r
        return r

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
        with reads_kept(conn):
            return self._after(chk, claim, checks, conn, run_all)

    def _after(
        self,
        chk: object,
        claim: Sequence[Assumption],
        checks: Sequence[CheckResult],
        conn: sqlite3.Connection,
        run_all: Callable[[Sequence[Assumption]], list[CheckResult]],
    ) -> list[CheckResult]:
        out: list[CheckResult] = chk.after(claim, checks, conn)  # type: ignore[attr-defined]
        held = [a for a in claim if self.phones(a)]
        if not out or not held:
            return out
        began = time.perf_counter()
        try:
            return self._near(chk, claim, conn, run_all, out, held)
        finally:
            self.seconds += time.perf_counter() - began

    def _near(
        self,
        chk: object,
        claim: Sequence[Assumption],
        conn: sqlite3.Connection,
        run_all: Callable[[Sequence[Assumption]], list[CheckResult]],
        out: list[CheckResult],
        held: list[Assumption],
    ) -> list[CheckResult]:
        tries = near_tries(self, claim)
        moved = sorted({d for a in held for d in self.moving(a)})
        keep = list(out)
        for zone, move in tries:
            if not keep:
                break
            made = [move(a) for a in claim]
            with zones.read_as(zone, moved):
                self.reruns += 1
                got = chk.after(made, run_all(made), conn)  # type: ignore[attr-defined]
            have = {(g.assumption_id, tuple(g.record_ids)) for g in got}
            keep = [r for r in keep if (r.assumption_id, tuple(r.record_ids)) in have]
        for r in out:
            if r not in keep:
                self.held[r.id] = "another zone gives another nearest record, or none"
                # the phones the moved windows are read in: the near miss's own assumption's,
                # or, for one whose window did not move, those of every window that did
                own = [a for a in held if a.id == r.assumption_id] or held
                mine = {d for a in own for d in self.phones(a) if d not in self.kept}
                got = {*self.near_held.get(r.assumption_id, ()), *mine}
                self.near_held[r.assumption_id] = sorted(got)
        return keep


def near_tries(
    hold: ZoneHold, claim: Sequence[Assumption]
) -> list[tuple[str, Callable[[Assumption], Assumption]]]:
    """The tries the near miss is held by: (zone to read the phones as, how each assumption of
    the claim is moved). Only the windows the hold reads in a zone a file states move (never one
    that writes its own zone or one the examiner settled). Each zone tried for any of those
    windows rereads all of them in that zone; each pair of zones a window over an hour is tried
    in moves that window alone."""
    held = [a for a in claim if a.params.window is not None and hold.phones(a)]
    ids = {a.id for a in held}
    windows: list[TimeWindow] = []
    for a in held:
        w = a.params.window
        if w is not None and w not in windows:
            windows.append(w)
    zones_tried: list[str] = []
    for w in windows:
        zones_tried += [z for z in hold.others(w) if z not in zones_tried]

    def reread_held(z: str) -> Callable[[Assumption], Assumption]:
        def move(a: Assumption) -> Assumption:
            w = a.params.window
            return with_window(a, reread(w, z)) if a.id in ids and w is not None else a

        return move

    def pair_one(w0: TimeWindow, x: TimeWindow) -> Callable[[Assumption], Assumption]:
        def move(a: Assumption) -> Assumption:
            return with_window(a, x) if a.id in ids and a.params.window == w0 else a

        return move

    tries = [(z, reread_held(z)) for z in zones_tried]
    for w in windows:
        tries += [(w.tz, pair_one(w, x)) for x in hold.pairs(w)]
    return tries


def leapp_covered(conn: sqlite3.Connection) -> dict[str, list[zones.Stretch]]:
    """Device id -> the stretches a LEAPP phone's own dated zone records run through
    (core.zones.record_stretches), for a phone that recorded one zone (or names that are one
    clock) and no change of zone: a window they cover (core.zones.stretches_cover) never waits.
    An import before leapp 0.4.7 kept only each zone's first and last record, and each run's, so
    only those are known to stand for it."""
    out: dict[str, list[zones.Stretch]] = {}
    try:
        rows = conn.execute(
            "SELECT d.id, c.payload_json FROM devices d"
            " JOIN source_coverage c ON c.source_id = d.source_id"
            " WHERE c.importer = 'leapp' ORDER BY d.id"
        ).fetchall()
    except db.OperationalError:
        return {}
    for did, payload in rows:
        dev = (json.loads(payload).get("leapp") or {}).get("device") or {}
        seen = dev.get("zones_seen") or []
        if not dev.get("timezone") or not seen or "zone_spans" in dev:
            continue
        kept = dev.get("zone_stretches")
        if kept is not None:
            ends = [(_parse(a), _parse(b)) for a, b in kept]
            out[did] = [(a, b) for a, b in ends if a is not None and b is not None]
        else:
            rows_ = [*seen, *(dev.get("zone_runs") or [])]
            times = [_parse(r.get(k)) for r in rows_ for k in ("first", "last")]
            out[did] = zones.record_stretches(t for t in times if t is not None)
    return out


def _said(answered: Iterable[str]) -> str:
    """The answers' signed words, each once, in the signed order, in curly quotes."""
    got = set(answered)
    return " and ".join(f"\u201c{w}\u201d" for k, w in CHOICES if k in got)


# The key of a claim's audit-log entry (core/pipeline.CLAIM_ACTION) that lists the phones whose
# near miss the hold dropped, present only when there is one.
NEAR_HELD = "zone_near_held"


def held_results(checks: Iterable[CheckResult]) -> list[CheckResult]:
    """The results of a claim held on a phone's zone: waiting for the examiner's answer, or not
    used because of it."""
    return [r for r in checks if HELD_MARK in (r.detail or "") or NOT_USED_MARK in (r.detail or "")]


def held_phones(
    conn: sqlite3.Connection,
    claims: Iterable[tuple[Sequence[Assumption], Iterable[CheckResult]]],
    near: Iterable[str] = (),
) -> set[str]:
    """The phones whose answer the claims' held results wait for: for each (assumptions,
    checks) of a claim, the phones the hold reads each held result's window in, and `near`, the
    phones whose near miss it dropped (NEAR_HELD), less any the examiner said kept their zone.
    The report lists one with no answer yet in Limitations."""
    hold = ZoneHold.build(conn)
    out: set[str] = {d for d in near if d not in hold.kept}
    for assumptions, checks in claims:
        waiting = {r.assumption_id for r in held_results(checks)}
        for a in assumptions:
            if a.id in waiting:
                out.update(d for d in hold.phones(a) if d not in hold.kept)
    return out


def _day(t: datetime) -> str:
    return f"{t:%B} {t.day}, {t.year}"


def when(w: TimeWindow) -> str:
    """The window's day or days in its own zone, as the waits line names them."""
    z = ZoneInfo(w.tz)
    a, b = w.start_utc.astimezone(z), w.end_utc.astimezone(z)
    if a.date() == b.date():
        return _day(a)
    if (a.year, a.month) == (b.year, b.month):
        return f"{a:%B} {a.day} to {b.day}, {a.year}"
    return f"{_day(a)} to {_day(b)}"


def zone_lines(
    conn: sqlite3.Connection, assumptions: Sequence[Assumption], checks: Iterable[CheckResult]
) -> list[tuple[str, bool]]:
    """(line, waits) for each window of a claim with a held result, one per zone and days, in
    claim order: beside the window on the claim page and in the report. By the answers given
    now: while a phone the window is read in has no answer, the signed line (waits True);
    once each is answered "No" or "I don't know", NOT_USED_LINE with those answers; none once
    each is said to have kept its zone."""
    held = {r.assumption_id for r in held_results(checks)}
    if not held:
        return []
    hold = ZoneHold.build(conn)
    out: list[tuple[str, bool]] = []
    for a in assumptions:
        w = a.params.window
        if a.id not in held or w is None:
            continue
        mine = [d for d in hold.phones(a) if d not in hold.kept]
        if not mine:
            continue
        if any(d not in hold.answered for d in mine):
            got = (WAITS_LINE.format(zone=w.tz, date=when(w)), True)
        else:
            said = _said(hold.answered[d] for d in mine)[1:-1]  # inside the line's own quotes
            got = (NOT_USED_LINE.format(zone=w.tz, date=when(w), answer=said), False)
        if got not in out:
            out.append(got)
    return out


def waits_lines(
    conn: sqlite3.Connection, assumptions: Sequence[Assumption], checks: Iterable[CheckResult]
) -> list[str]:
    """The signed lines alone (zone_lines with waits True)."""
    return [ln for ln, waits in zone_lines(conn, assumptions, checks) if waits]
