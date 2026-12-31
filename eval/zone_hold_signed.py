"""An independent, slow reference for the phone-zone hold, written from the signed rule (Arsh,
2026-12-25, with the overseer's rulings of 2026-12-29) and not from the product's code, run
against the product (core/audit/zone_hold.ZoneHold) on invented logs. No model, no key, no
network; every value is invented.

    python -m eval.zone_hold_signed [--logs 300] [--seed 1] [--jobs 4] [--repo ROOT]
                                    [--pair-tz start|end] [--show 5]

--repo puts another code tree's root first on sys.path (its core/ and eval/ are then the ones
imported), so the same script judges a fixed tree too.

THE RULE AS THIS REFERENCE READS IT
- A check result that passes or fails, on an assumption with phones in question (below), is
  judged again with the claim's same clock time read in one zone per UTC offset in use that
  day; a window longer than one hour (end_utc - start_utc > 1 h) also with its start read in
  one zone and its end in another. When any reading gives another outcome (pass, fail or
  inconclusive), the result is held (stored inconclusive).
- Phones in question for an assumption with window zone Z (its window's tz): F = the phones
  whose file states Z (core.zones.resolve_zone(devices.timezone) == Z). If the assumption
  names no phone (params.device_ids), F. If it names phones and some of them are in F, those
  named phones. If it names phones and none is in F: none when Z is a zone the examiner gave
  one of the named phones (core.zones.given_zones), else F. Then taken out: phones the
  examiner said kept their zone (the newest audit-log entry `device.zone_answer` for the phone
  has answer "kept", names the zone the file states and names the SHA-256 of the phone's file,
  `source_sha256`: an answer for another file is not given, and one naming none only if logged
  after the phone's file was imported). A phone whose
  zone the examiner gave is never in F, since a given zone is
  read only where devices.timezone is empty (core.zones.device_zones,
  core.review.actions.set_device_zone refuses a phone whose file states a zone).
- Never held: a window whose own words write a zone, or whose claim writes one right after
  those words, read by core.audit.assumption_filler.written_zone (a window it rejects, for
  writing a zone code does not read or more than one, writes a zone too); and, one phone at a
  time, a phone whose own dated zone records cover the window: one zone with no change of zone
  (no zone_spans), and, records before 2000 left out, one record at most a day before the
  window starts, one at most a day after it ends, and no day of the window (25 hours, the
  longest a day is) without one; never a phone the examiner answered "No, it was in another
  zone" or "I don't know" for (overseer's ruling 2026-12-30). Variants with the roles "covered"
  and "covered_out" put such records on a phone (the duet on e0e6013f: a phone answered "kept"
  beside a covered one, and an unanswered one beside it). The record times this script reads
  are its own list (RECORDED), not the stretches the import stores. A source whose kind is
  "leapp" still stops the script.
- The near miss (NearestRecordCheck.after) of an assumption is kept only when every reading,
  run over the whole claim, gives the same record (same assumption id, same record_ids). A
  reading moves only the windows of assumptions that have phones in question, and the phones in
  question of all of them together; the other windows and phones stay as they are. With no
  assumption of the claim having phones in question, every near miss is kept.

HOW THE REREADING IS INDEPENDENT
No forced-zone context (core.zones.read_as) and no kept reads (_common.reads_kept) are used.
A phone reads as zone Z on a copy of the case database (sqlite3 backup into memory) where
`UPDATE devices SET timezone = Z` ran for exactly the phones in question; the check runs on
that copy with the reread window. Phones whose zone the examiner gave, phones whose file states
another zone and phones with no zone are not touched. A window reread in zone Z keeps raw, has
tz = Z, and has the same local wall-clock start and end it has in its own zone (with their
fold), read in Z and turned to UTC. A pair reading (A, B) reads the start in A and the end in
B; its tz, and the zone the phones in question read as, is A with --pair-tz start (the default)
or B with --pair-tz end: the signed rule does not say which (see the report). A pair whose end
comes before its start is not a window and is skipped.

HOW THE CHECKS READ A PHONE'S ZONE (checked by reading core/audit/checks/*.py, core/zones.py
and core/audit/about_a_day.py, and by grepping every check module for timezone, device_zones,
given_zones, zone_reader, recorded_spans, tz_for, ZoneInfo and .tz)
- _common.read_sources builds each source's zone from core.zones.device_zones(conn):
  devices.timezone, else the zone given in the audit log (given_zones), else none; everything
  else that reads a phone's zone (CaseData.tz_for, local_str, zone_notes, weekday's record
  dates) reads that SourceInfo.tz.
- nearest.recorded_zone reads devices.timezone directly.
- Both also consult core.zones.reading_as(), the forced zone, which is never set here (the
  reference stops if one is set). On 1-phone logs (seeds 1-399) a scratch run found the copy and
  the forced reading give equal CheckResults in all 16,943 compared runs.
- Everything else that reads a zone reads the window's own tz (weekday, caller, base, about_a_day,
  nearest, window_str), which the reread window carries.
So a copy of the database with devices.timezone changed is the whole of "the phone read as Z".

ZONES TRIED
Every tzdata zone (zoneinfo.available_timezones(), leaving out Etc/, SystemV/, posix/, right/
and names without "/"), with the window's own zone first, is grouped by (its reading of the
window's start, of its end, the offset at each, and the offset a day after the end); one
representative per group is tried (the window's own zone for its own group, which is the
original reading and is not run again). Pairs: with --pair-tz start, every representative A for
the start with every distinct end instant B gives (A, B) (with --pair-tz end, the mirror);
the pairs equal to a single reading are not run again. This tries every pair of distinct
offsets, with no grouping by the records inside: slow, and meant to be.

WHAT IS COUNTED (the script exits 1 when any of a, b, c is nonzero)
a. differences: a result held by one and not the other, or with another outcome, plus a near
   miss kept by one and not the other (and a log only one of them raised on);
b. decided though a zone of a phone in question changes them: a product pass or fail, not held,
   that the reference holds;
c. held for a phone the check does not read: a product-held result where the reference has no
   phone in question, or where a phone in question is not among the phones of the sources the
   check searched (CheckResult.source_ids, through devices.source_id). A hold whose phones in
   question come from the "names phones, none states the zone" branch is printed on its own
   line and not counted in c: the signed rule itself puts unnamed, unsearched phones in
   question there.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import random
import sqlite3
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

if TYPE_CHECKING:
    from core.contracts import Assumption, CheckResult, TimeWindow

ANSWER_ACTION = "device.zone_answer"  # the signed rule's audit-log action
KEPT = "kept"
ANSWERS = ("kept", "other", "unknown")
LONG = timedelta(hours=1)
DAY = timedelta(days=1)
_LEFT_OUT = ("Etc/", "SystemV/", "posix/", "right/")
PAIR_TZ = "start"  # set by --pair-tz


def use_repo(repo: str | None) -> None:
    """Import core/ and eval/ from this code tree from now on."""
    if not repo:
        return
    root = str(Path(repo).resolve())
    sys.path.insert(0, root)
    for name in list(sys.modules):
        top = name.split(".")[0]
        if top in ("core", "eval") and name != __name__:
            del sys.modules[name]


# ---------------------------------------------------------------- zones and windows


@lru_cache(maxsize=1)
def tzdata_zones() -> tuple[str, ...]:
    out = []
    for z in sorted(available_timezones()):
        if "/" not in z or z.startswith(_LEFT_OUT):
            continue
        try:
            ZoneInfo(z)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            continue
        out.append(z)
    return tuple(out)


def _wall(t: datetime, zone: str) -> datetime:
    """The wall-clock time t shows in zone (naive, fold kept)."""
    return t.astimezone(ZoneInfo(zone)).replace(tzinfo=None)


def _utc(wall: datetime, zone: str) -> datetime:
    return wall.replace(tzinfo=ZoneInfo(zone)).astimezone(UTC)


def _off(t: datetime, zone: str) -> timedelta | None:
    return t.astimezone(ZoneInfo(zone)).utcoffset()


def _valid_zone(zone: str) -> bool:
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


@dataclass(frozen=True)
class Reading:
    label: str  # the window's tz and the zone the phones in question read as
    start: str  # the zone the window's start is read in
    end: str  # the zone its end is read in

    @property
    def is_pair(self) -> bool:
        return self.start != self.end


def reread(w: TimeWindow, start_zone: str, end_zone: str, label: str) -> TimeWindow | None:
    """The window's own wall-clock start read in start_zone and end in end_zone; raw kept, tz
    the zone it is read in. None when the end would come before the start."""
    from core.contracts import TimeWindow

    s = _utc(_wall(w.start_utc, w.tz), start_zone)
    e = _utc(_wall(w.end_utc, w.tz), end_zone)
    if e < s:
        return None
    return TimeWindow(start_utc=s, end_utc=e, tz=label, raw=w.raw)


def is_long(w: TimeWindow) -> bool:
    return w.end_utc - w.start_utc > LONG


def readings_for(w: TimeWindow) -> list[Reading]:
    """One zone per group of (start, end, offsets at both, offset a day after the end), and for
    a window over an hour every pair of a group's zone with each other end (or start) instant."""
    ws, we = _wall(w.start_utc, w.tz), _wall(w.end_utc, w.tz)
    groups: dict[tuple, str] = {}
    for z in (w.tz, *tzdata_zones()):
        s, e = _utc(ws, z), _utc(we, z)
        groups.setdefault((s, e, _off(s, z), _off(e, z), _off(e + DAY, z)), z)
    reps = list(dict.fromkeys(groups.values()))
    out = [Reading(z, z, z) for z in reps if z != w.tz]
    if not is_long(w):
        return out
    seen = {(z, _utc(ws, z), _utc(we, z)) for z in reps}
    if PAIR_TZ == "start":
        ends: dict[datetime, str] = {}
        for z in reps:
            ends.setdefault(_utc(we, z), z)
        for a in reps:
            sa = _utc(ws, a)
            for e, b in ends.items():
                if e >= sa and (a, sa, e) not in seen:
                    seen.add((a, sa, e))
                    out.append(Reading(a, a, b))
    else:
        starts: dict[datetime, str] = {}
        for z in reps:
            starts.setdefault(_utc(ws, z), z)
        for b in reps:
            eb = _utc(we, b)
            for s, a in starts.items():
                if s <= eb and (b, s, eb) not in seen:
                    seen.add((b, s, eb))
                    out.append(Reading(b, a, b))
    return out


def writes_zone(raw: str, claim: str = "") -> bool:
    from core.audit.assumption_filler import Reject, written_zone

    try:
        return written_zone(raw) is not None or written_zone(raw, claim) is not None
    except Reject:
        return True


# ---------------------------------------------------------------- the case's phones


@dataclass
class Case:
    file_zone: dict[str, str | None]  # device -> its file's zone, resolved; None if none
    given: dict[str, str]  # device -> the zone the examiner gave
    kept: set[str]  # devices the examiner said kept their zone
    source_of: dict[str, str]  # device -> source
    records: dict[str, list[datetime]] = field(default_factory=dict)
    # device -> the times of its own dated zone records, one zone and no change of zone
    unsure: set[str] = field(default_factory=set)  # devices answered "No" or "I don't know"
    claims: dict[str, str] = field(default_factory=dict)  # claim id -> its text


def read_case(conn: sqlite3.Connection) -> Case:
    from core.zones import given_zones, resolve_zone

    kinds = {k for (k,) in conn.execute("SELECT kind FROM sources")}
    if "leapp" in kinds:
        raise NotImplementedError("a LEAPP source: its dated zone records are not modelled here")
    file_zone, source_of, sha_of, came_in = {}, {}, {}, {}
    for did, sid, tz, sha, imported in conn.execute(
        "SELECT d.id, d.source_id, d.timezone, s.sha256, s.imported_at_utc FROM devices d"
        " JOIN sources s ON s.id = d.source_id ORDER BY d.id"
    ):
        file_zone[did] = resolve_zone(tz) if tz else None
        source_of[did], sha_of[did] = sid, sha
        came_in[did] = datetime.fromisoformat(imported.replace("Z", "+00:00"))
    newest: dict[str, str] = {}
    for at, payload in conn.execute(
        "SELECT at_utc, payload_json FROM audit_log WHERE action = ? ORDER BY seq",
        (ANSWER_ACTION,),
    ):
        p = json.loads(payload)
        did = str(p["device_id"])
        if "source_sha256" in p:
            for_file = p["source_sha256"] == sha_of.get(did)
        else:  # logged before the key: for the file in the case when it was given
            for_file = (
                did in came_in
                and datetime.fromisoformat(at.replace("Z", "+00:00")) >= (came_in[did])
            )
        same = p.get("zone") == file_zone.get(did) and for_file
        newest[did] = str(p.get("answer")) if same else ""
    given = {did: g[0] for did, g in given_zones(conn).items()}
    records: dict[str, list[datetime]] = {}
    for sid, payload in conn.execute(
        "SELECT source_id, payload_json FROM source_coverage WHERE importer = 'leapp'"
    ):
        dev = (json.loads(payload).get("leapp") or {}).get("device") or {}
        seen = dev.get("zones_seen") or []
        if not dev.get("timezone") or "zone_spans" in dev or len({x["zone"] for x in seen}) != 1:
            continue
        times = [datetime.fromisoformat(t) for t in dev[RECORDED]]
        records |= {d: times for d, s in source_of.items() if s == sid}
    kept = {d for d, ans in newest.items() if ans == KEPT}
    unsure = {d for d, ans in newest.items() if ans and ans != KEPT}
    claims = dict(conn.execute("SELECT id, text FROM claims"))
    return Case(file_zone, given, kept, source_of, records, unsure, claims)


# the key this script's own record times stand under, beside what the import would store
RECORDED = "reference_record_times"


def covers(times: Sequence[datetime], w: TimeWindow) -> bool:
    """The ruling of 2026-12-30, record by record."""
    day = timedelta(days=1)
    real = [t for t in times if t.year >= 2000]
    if not any(w.start_utc - day <= t <= w.start_utc for t in real):
        return False
    if not any(w.end_utc <= t <= w.end_utc + day for t in real):
        return False
    marks = sorted({w.start_utc, w.end_utc, *(t for t in real if w.start_utc < t < w.end_utc)})
    return all(b - a <= timedelta(hours=25) for a, b in zip(marks, marks[1:], strict=False))


def in_question(a: Assumption, case: Case) -> tuple[frozenset[str], str]:
    """The phones in question for this assumption, and which branch of the rule gave them."""
    w = a.params.window
    if w is None:
        return frozenset(), "no window"
    if writes_zone(w.raw, case.claims.get(a.claim_id, "")):
        return frozenset(), "writes its zone"
    if not _valid_zone(w.tz):
        return frozenset(), "unknown zone"
    z = w.tz
    stating = {d for d, fz in case.file_zone.items() if fz == z}
    named = set(a.params.device_ids)
    if not named:
        phones, branch = stating, "names none"
    elif named & stating:
        phones, branch = named & stating, "named"
    elif any(case.given.get(d) == z for d in named):
        phones, branch = set(), "named phone's given zone"
    else:
        phones, branch = stating, "fallback"
    covered = {d for d, ts in case.records.items() if covers(ts, w)} - case.unsure
    return frozenset(phones - case.kept - set(case.given) - covered), branch


class Copies:
    """Copies of the case database, each with exactly some phones' devices.timezone changed."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.made: dict[tuple[frozenset[str], str | None], sqlite3.Connection] = {}

    def get(self, phones: frozenset[str], zone: str | None) -> sqlite3.Connection:
        k = (phones, zone if phones else None)
        if k not in self.made:
            mem = sqlite3.connect(":memory:")
            self.conn.backup(mem)
            if k[1] is not None:
                mem.executemany(
                    "UPDATE devices SET timezone = ? WHERE id = ?",
                    [(zone, d) for d in sorted(phones)],
                )
                mem.commit()
            self.made[k] = mem
        return self.made[k]

    def close(self) -> None:
        for c in self.made.values():
            c.close()


def with_window(a: Assumption, w: TimeWindow) -> Assumption:
    return a.model_copy(update={"params": a.params.model_copy(update={"window": w})})


def _applies(chk: object, a: Assumption) -> bool:
    ap = getattr(chk, "applies_to", None)
    return ap is None or ap(a)


# ---------------------------------------------------------------- the reference


@dataclass
class RefResult:
    base: CheckResult
    held: bool
    phones: frozenset[str]
    branch: str
    why: str = ""  # the reading that changed it


@dataclass
class RefOut:
    results: list[RefResult] = field(default_factory=list)
    near: list[CheckResult] = field(default_factory=list)
    runs: int = 0


def reference(pristine: sqlite3.Connection, made: Sequence[Assumption]) -> RefOut:
    from core import zones
    from core.audit import checks as checks_mod
    from core.contracts import CheckOutcome

    if zones.reading_as() is not None:
        raise RuntimeError("a forced zone is set: the reference must run without one")
    copies = Copies(pristine)
    db0 = copies.get(frozenset(), None)
    case = read_case(db0)
    checks = checks_mod.create(db0)
    out = RefOut()
    try:
        for a in made:
            phones, branch = in_question(a, case)
            for chk in checks:
                if not _applies(chk, a):
                    continue
                base = chk.run(a, db0)
                rr = RefResult(base, False, phones, branch)
                w = a.params.window
                if phones and w and base.outcome in (CheckOutcome.PASS, CheckOutcome.FAIL):
                    for rd in readings_for(w):
                        w2 = reread(w, rd.start, rd.end, rd.label)
                        if w2 is None:
                            continue
                        out.runs += 1
                        got = chk.run(with_window(a, w2), copies.get(phones, rd.label))
                        if got.outcome is not base.outcome:
                            rr.held = True
                            rr.why = f"{rd.start}->{rd.end} gives {got.outcome.value}"
                            break
                out.results.append(rr)
        done = [
            r.base.model_copy(update={"outcome": CheckOutcome.INCONCLUSIVE}) if r.held else r.base
            for r in out.results
        ]
        near: list[CheckResult] = []
        for chk in checks:
            after = getattr(chk, "after", None)
            if after is not None:
                near += after(made, tuple(done), db0)
        out.near = _judge_near(near, made, case, checks, copies, out)
    finally:
        copies.close()
    return out


def _judge_near(
    near: list[CheckResult],
    made: Sequence[Assumption],
    case: Case,
    checks: Sequence[object],
    copies: Copies,
    out: RefOut,
) -> list[CheckResult]:
    moving = {a.id: in_question(a, case)[0] for a in made}
    moving = {k: v for k, v in moving.items() if v}
    if not near or not moving:
        return near
    phones = frozenset().union(*moving.values())
    readings: list[Reading] = []
    for a in made:
        if a.id in moving and a.params.window is not None:
            readings += readings_for(a.params.window)
    keep = list(near)
    seen: set[tuple] = set()
    for rd in dict.fromkeys(readings):
        moved, key = [], [rd.label]
        for a in made:
            w = a.params.window
            if a.id not in moving or w is None:
                moved.append(a)
                continue
            w2 = (
                reread(w, rd.start, rd.end, rd.label)
                if is_long(w) or not rd.is_pair
                else reread(w, rd.label, rd.label, rd.label)
            )
            if w2 is None:
                break
            moved.append(with_window(a, w2))
            key.append((w2.start_utc, w2.end_utc))
        else:
            if tuple(key) in seen:
                continue
            seen.add(tuple(key))
            db = copies.get(phones, rd.label)
            results = [c.run(m, db) for m in moved for c in checks if _applies(c, m)]  # type: ignore[attr-defined]
            out.runs += len(results) + 1
            got: set[tuple] = set()
            for c in checks:
                after = getattr(c, "after", None)
                if after is not None:
                    got |= {
                        (r.assumption_id, r.record_ids) for r in after(moved, tuple(results), db)
                    }
            keep = [n for n in keep if (n.assumption_id, n.record_ids) in got]
            if not keep:
                break
    return keep


# ---------------------------------------------------------------- the product


def product(conn: sqlite3.Connection, made: Sequence[Assumption]) -> tuple[list, list]:
    """The product's hold, run as core/pipeline.py runs it (eval/zone_hold_random.run_hold)."""
    from contextlib import nullcontext

    from core.audit import checks as checks_mod
    from core.audit import zone_hold

    hold = zone_hold.ZoneHold.build(conn)
    checks = checks_mod.create(conn)
    try:
        from core.audit.checks._common import reads_kept
    except ImportError:  # a code tree before the checks kept their reads
        reads_kept = None  # type: ignore[assignment]
    judge = getattr(hold, "judge", None)

    def run_all(ms: Sequence[Assumption]) -> list[CheckResult]:
        out = []
        for a in ms:
            for chk in checks:
                if _applies(chk, a):
                    out.append(judge(chk, a, conn) if judge else chk.run(a, conn))
        return out

    done: list[CheckResult] = []
    near: list[CheckResult] = []
    with reads_kept(conn) if reads_kept else nullcontext():
        for a in made:
            for chk in checks:
                if _applies(chk, a):
                    done.append(hold.check(chk, a, conn))
        for chk in checks:
            if getattr(chk, "after", None) is not None:
                near += hold.after(chk, made, tuple(done), conn, run_all)
    return done, near


# ---------------------------------------------------------------- invented logs


# Each variant: the phones' roles and how each assumption names phones. Roles: "same" (the file
# states the window's zone), "other" (it states another), "given_same" / "given_other" (no zone
# in the file; the examiner gave the window's zone / another), "none" (no zone at all).
VARIANTS: tuple[tuple[tuple[str, ...], tuple[str, ...]] | None, ...] = (
    None,  # eval.zone_hold_random.build_log as it is
    (("same", "same"), ("none", "one", "two")),
    (("same", "other"), ("one", "none", "two")),
    (("given_same", "same"), ("one_given", "none")),
    (("same", "other", "given_other"), ("two", "one", "none")),
    (("same", "same", "none"), ("one", "two", "none")),
    (("given_same", "same", "other"), ("given_and_other", "one_given", "none")),
    (("other", "same", "same"), ("one_other", "two", "none")),
    (("same", "none"), ("none", "one")),
    (("same", "same", "given_same"), ("none", "two", "one_given")),
    (("same", "covered"), ("none", "one", "two")),
    (("covered", "covered_out"), ("none", "one", "two")),
    (("covered", "same", "other"), ("none", "two", "one")),
)


def build(seed: int) -> tuple[sqlite3.Connection, list[Assumption], int, int]:
    """(conn, assumptions, variant, the seed build_log ran on) for this log."""
    from core.audit.assumptions import instantiate
    from core.review import actions
    from eval import zone_hold_random as zr

    v = seed % len(VARIANTS)
    spec = VARIANTS[v]
    if spec is None:
        conn, made = zr.build_log(seed)
        conn.commit()
        return conn, made, v, seed
    roles, modes = spec
    rng = random.Random(seed * 7 + 3)  # noqa: S311  (invented data)
    for k in range(10_000):
        bs = seed + k * 1_000_003
        conn, made = zr.build_log(bs)
        n = conn.execute("SELECT count(*) FROM devices").fetchone()[0]
        w = made[0].params.window if made else None
        if (
            n == len(roles)
            and w is not None
            and ("/" in w.tz or not any(r == "given_same" for r in roles))
        ):
            break
        conn.close()
    else:
        raise RuntimeError(f"no log with {len(roles)} phones for seed {seed}")
    zone = w.tz
    others = [z for z in zr.OTHER_ZONES if z != zone]
    devs = [d for (d,) in conn.execute("SELECT id FROM devices ORDER BY id")]
    given = []
    for did, role in zip(devs, roles, strict=True):
        stated = {"same": zone, "covered": zone, "covered_out": zone}.get(role)
        stated = stated or ({"other": rng.choice(others)}.get(role))
        conn.execute("UPDATE devices SET timezone = ? WHERE id = ?", (stated, did))
    ws = [a.params.window for a in made if a.params.window is not None]
    first, last = min(x.start_utc for x in ws), max(x.end_utc for x in ws)  # made[0] has one
    for did, role in zip(devs, roles, strict=True):
        if role.startswith("covered"):
            _records(conn, did, zone, first, last, role == "covered", rng)
    conn.commit()
    for did, role in zip(devs, roles, strict=True):
        if role.startswith("given"):
            gz = zone if role == "given_same" else rng.choice(others)
            actions.set_device_zone(conn, did, gz, zr.EXPERT)
            given.append(did)
    by_role = dict(zip(roles, devs, strict=False))
    remade = []
    for a in made:
        mode = rng.choice(modes)
        ids = {
            "none": [],
            "one": [rng.choice(devs)],
            "two": rng.sample(devs, 2),
            "one_given": given[:1],
            "given_and_other": [given[0], by_role.get("other", devs[-1])] if given else [],
            "one_other": [by_role["other"]] if "other" in by_role else [],
        }[mode]
        try:
            params = a.params.model_copy(update={"device_ids": tuple(ids)})
            remade.append(instantiate(a.claim_id, a.template_id, params, is_core=a.is_core))
        except (ValueError, KeyError):
            remade.append(a)
    for did, role in zip(devs, roles, strict=True):
        if role in ("same", "other", "covered", "covered_out"):
            answer = rng.choice((None, None, *ANSWERS))
            if answer is not None:
                try:
                    actions.answer_zone_question(conn, did, answer, zr.EXPERT)
                except actions.ReviewError:
                    pass
    conn.commit()
    return conn, remade, v, bs


def _records(
    conn: sqlite3.Connection,
    did: str,
    zone: str,
    first: datetime,
    last: datetime,
    cover: bool,
    rng: random.Random,
) -> None:
    """A LEAPP import's zone records, on the phone's own source (a source of its own, so that no
    other phone shares it): one zone, a record every few hours from two days before the log's
    first window to two days after its last when `cover`. Else one of: records that end a day
    or more before, one long before and one long after with none between, records with some days
    left out, or a clock not set yet (1970) before a record after the last window."""
    from core.zones import record_stretches

    (sid,) = conn.execute("SELECT source_id FROM devices WHERE id = ?", (did,)).fetchone()
    if conn.execute("SELECT count(*) FROM devices WHERE source_id = ?", (sid,)).fetchone()[0] > 1:
        new = f"{sid}:{did}"
        conn.execute(
            "INSERT INTO sources SELECT ?, kind, fidelity, extraction_type, file_name, ? || sha256,"
            " tool_name, tool_version, extracted_at_utc, imported_at_utc FROM sources WHERE id = ?",
            (new, did, sid),
        )
        conn.execute("UPDATE devices SET source_id = ? WHERE id = ?", (new, did))
        sid = new
    a, b = (first - timedelta(days=2), last + timedelta(days=2))
    how = "all" if cover else rng.choice(("before", "far", "holes", "unset"))
    if how == "before":
        a, b = first - timedelta(days=10), first - timedelta(days=1, hours=2)
    times, t = [], a
    while t <= b:
        times.append(t)
        t += timedelta(hours=rng.choice((3, 9, 17, 24)))
    times.append(b)
    if how == "far":
        times = [first - timedelta(days=60), last + timedelta(days=60)]
    elif how == "holes":
        out = {t.date() for t in times if rng.random() < 0.4}
        times = [t for t in times if t.date() not in out] or [b]
    elif how == "unset":
        times = [datetime(1970, 1, 1, tzinfo=UTC), last + timedelta(hours=5)]
    seen = [
        {
            "zone": zone,
            "first": min(times).isoformat(),
            "last": max(times).isoformat(),
            "rows": len(times),
        }
    ]
    stretches = [[x.isoformat(), y.isoformat()] for x, y in record_stretches(times)]
    device = {
        "timezone": zone,
        "zones_seen": seen,
        "zone_stretches": stretches,
        RECORDED: [t.isoformat() for t in times],
    }
    payload = {"leapp": {"device": device}}
    old = conn.execute("SELECT payload_json FROM source_coverage WHERE source_id = ?", (sid,))
    row = old.fetchone()
    if row is not None:
        payload = {**json.loads(row[0]), **payload}
    conn.execute(
        "INSERT OR REPLACE INTO source_coverage VALUES (?, 'leapp', 'reference', ?)",
        (sid, json.dumps(payload)),
    )


# ---------------------------------------------------------------- comparing


def one(seed: int) -> dict[str, Any]:
    from core.audit import zone_hold
    from core.contracts import CheckOutcome

    t0 = time.time()
    conn, made, variant, bs = build(seed)
    pristine = sqlite3.connect(":memory:")
    conn.backup(pristine)
    devices_of = {sid: set() for (sid,) in conn.execute("SELECT id FROM sources")}
    for did, sid in conn.execute("SELECT id, source_id FROM devices"):
        devices_of.setdefault(sid, set()).add(did)
    out: dict[str, Any] = {
        "seed": seed,
        "build_seed": bs,
        "variant": variant,
        "assumptions": len(made),
        "a": [],
        "b": [],
        "c": [],
        "fallback_held": [],
        "results": 0,
        "prod_held": 0,
        "ref_held": 0,
        "near_prod": 0,
        "near_ref": 0,
        "runs": 0,
        "raised": None,
    }
    perr = rerr = None
    try:
        done, near = product(conn, made)
    except Exception as exc:  # noqa: BLE001  (compared with the reference below)
        perr, done, near = f"{type(exc).__name__}: {exc}", [], []
    try:
        ref = reference(pristine, made)
    except Exception as exc:  # noqa: BLE001
        rerr, ref = f"{type(exc).__name__}: {exc}", RefOut()
    conn.close()
    pristine.close()
    if perr or rerr:
        out["raised"] = {"product": perr, "reference": rerr}
        if (perr is None) != (rerr is None):
            out["a"].append(f"only one raised: product {perr}, reference {rerr}")
        out["took"] = time.time() - t0
        return out
    out["runs"] = ref.runs
    if len(done) != len(ref.results):
        out["a"].append(f"{len(done)} product results, {len(ref.results)} reference results")
    for p, r in zip(done, ref.results, strict=False):
        out["results"] += 1
        p_held = bool(zone_hold.held_results([p]))
        r_out = CheckOutcome.INCONCLUSIVE if r.held else r.base.outcome
        out["prod_held"] += p_held
        out["ref_held"] += r.held
        line = (
            f"seed {seed} (variant {variant}, build_log {bs}) {p.check_name} on "
            f"{r.base.assumption_id[:24]}: product {p.outcome.value}{' held' if p_held else ''}"
            f", reference {r_out.value}{' held' if r.held else ''} (was {r.base.outcome.value};"
            f" phones in question {sorted(r.phones)} [{r.branch}]{'; ' + r.why if r.why else ''})"
        )
        if p.assumption_id != r.base.assumption_id or p.check_name != r.base.check_name:
            out["a"].append(f"results out of step: {line}")
            continue
        if p_held != r.held or p.outcome is not r_out:
            out["a"].append(line)
        if not p_held and p.outcome in (CheckOutcome.PASS, CheckOutcome.FAIL) and r.held:
            out["b"].append(line)
        if p_held:
            searched = set().union(*(devices_of.get(s, set()) for s in p.source_ids))
            if not r.phones:
                out["c"].append(f"{line}: no phone in question")
            elif not r.phones <= searched:
                unread = sorted(r.phones - searched)
                if r.branch == "fallback":
                    out["fallback_held"].append(f"{line}: {unread} not searched")
                else:
                    out["c"].append(f"{line}: {unread} not searched")
    pn = {(n.assumption_id, n.record_ids) for n in near}
    rn = {(n.assumption_id, n.record_ids) for n in ref.near}
    out["near_prod"], out["near_ref"] = len(pn), len(rn)
    for aid, rec in sorted(pn ^ rn):
        who = "product" if (aid, rec) in pn else "reference"
        out["a"].append(
            f"seed {seed} (variant {variant}): near miss on {aid[:24]} {list(rec)} kept by"
            f" {who} only"
        )
    out["took"] = time.time() - t0
    return out


def run(logs: int, seed: int, jobs: int) -> dict[str, Any]:
    seeds = list(range(seed, seed + logs))
    t0 = time.time()
    if jobs > 1 and "fork" in multiprocessing.get_all_start_methods():
        # fork only: each worker keeps the tree use_repo put first on sys.path (Windows has no
        # fork, so there the logs run one after another)
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            got = pool.map(one, seeds, chunksize=1)
    else:
        got = [one(s) for s in seeds]
    total: dict[str, Any] = {"logs": logs, "took": time.time() - t0, "per_log": got}
    for k in ("a", "b", "c", "fallback_held"):
        total[k] = sum(len(g[k]) for g in got)
        total[k + "_seeds"] = [g["seed"] for g in got if g[k]]
        total[k + "_lines"] = [x for g in got for x in g[k]]
    for k in ("assumptions", "results", "prod_held", "ref_held", "near_prod", "near_ref", "runs"):
        total[k] = sum(g[k] for g in got)
    total["raised"] = [g["seed"] for g in got if g["raised"]]
    return total


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--logs", type=int, default=300)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--repo", help="the code tree to judge (its root goes first on sys.path)")
    ap.add_argument("--pair-tz", choices=("start", "end"), default="start")
    ap.add_argument("--show", type=int, default=5, help="lines to print for each count")
    a = ap.parse_args(argv)
    use_repo(a.repo)
    global PAIR_TZ
    PAIR_TZ = a.pair_tz
    t = run(a.logs, a.seed, a.jobs)
    print(
        f"{t['logs']} logs, {t['assumptions']} assumptions, {t['results']} check results; "
        f"held: product {t['prod_held']}, reference {t['ref_held']}; near misses: product "
        f"{t['near_prod']}, reference {t['near_ref']}; reference check runs {t['runs']}; "
        f"logs whose checks raised: {len(t['raised'])} {t['raised'][:10]}; {t['took']:.0f} s"
    )
    names = {
        "a": "a. differences",
        "b": "b. decided though a zone of a phone in question changes them",
        "c": "c. held for a phone the check doesn't read",
        "fallback_held": "(not counted) held with phones in question by the fallback branch",
    }
    for k, name in names.items():
        print(f"{name}: {t[k]} (logs {t[k + '_seeds'][:30]})")
        for line in t[k + "_lines"][: a.show]:
            print(f"    {line}")
    return 1 if t["a"] or t["b"] or t["c"] else 0


if __name__ == "__main__":
    sys.exit(main())
