"""The phone-zone hold (core/audit/zone_hold.py, signed 2026-12-25): a check result read in a
zone only the file states waits when another zone would change it. Synthetic case01 and a
synthetic LAVA phone only, built here; no model."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import eval.run_pipeline as rp
from core import pipeline, zones
from core.audit import zone_hold
from core.audit.assumptions import Proposal, from_proposal
from core.audit.checks._common import result
from core.bundle import export
from core.bundle.verify import failed, verify_bundle
from core.contracts import Assumption, CheckOutcome, CheckResult, GoldClaim, TimeWindow, Verdict
from core.db import apply_schema
from core.ingest.leapp import LeappImporter
from core.review import actions
from core.review.status import STALE_AUDIT, claim_state
from eval.run_eval import load_jsonl
from eval.synthetic.leapp import Lava

NY = "America/New_York"
EXAMINER = "expert:Dana Reyes"
PHONES = ("dev:item1", "dev:item2")  # both case01 phones: their files state New York
MONTH = TimeWindow(
    start_utc=datetime(2026, 3, 10, 4, tzinfo=UTC),
    end_utc=datetime(2026, 4, 1, 3, 59, 59, 999999, tzinfo=UTC),
    tz=NY,
    raw="From March 10 through March 31, 2026",
)
MINUTE = TimeWindow(
    start_utc=datetime(2026, 3, 5, 7, 31, tzinfo=UTC),
    end_utc=datetime(2026, 3, 5, 7, 31, 59, 999999, tzinfo=UTC),
    tz=NY,
    raw="At 2:31 a.m. on March 5, 2026",
)


# ---------------------------------------------------------------- a check made up here


class Fake:
    """A check whose outcome `decide(window, zone read as)` gives, recording every run."""

    name, version = "fake_zone", "0"

    def __init__(self, decide: Callable[[TimeWindow, str | None], CheckOutcome]) -> None:
        self.decide = decide
        self.seen: list[tuple[TimeWindow, str | None]] = []

    def run(self, a: Assumption, conn: sqlite3.Connection) -> CheckResult:
        w, z = a.params.window, zones.reading_as()
        assert w is not None
        self.seen.append((w, z))
        return result(a.id, self.name, self.version, self.decide(w, z), "searched", "Checked.")


def _flips(w: TimeWindow, z: str | None) -> CheckOutcome:
    """Passes read in the file's zone, fails read in any other."""
    return CheckOutcome.PASS if z in (None, NY) else CheckOutcome.FAIL


def _alike(w: TimeWindow, z: str | None) -> CheckOutcome:
    return CheckOutcome.PASS


def _asm(w: TimeWindow, devices: tuple[str, ...] = ()) -> Assumption:
    params: dict = {"quoted_text": "its done", "person_ids": ["person:petrov"], "window": w}
    if devices:
        params["device_ids"] = list(devices)
    return from_proposal("C10", Proposal("record_time", params))


@pytest.fixture
def case01(tmp_path: Path):  # noqa: ANN201
    conn = rp.build_case("case01", tmp_path / "case01.db")
    yield conn
    conn.close()


def _held(r: CheckResult) -> bool:
    return r.outcome is CheckOutcome.INCONCLUSIVE and zone_hold.HELD_MARK in (r.detail or "")


# ---------------------------------------------------------------- a: what waits


def test_a_result_another_zone_would_flip_waits(case01):
    hold, chk = zone_hold.ZoneHold.build(case01), Fake(_flips)
    assert hold.stated == dict.fromkeys(PHONES, NY)
    r = hold.check(chk, _asm(MINUTE), case01)
    assert _held(r)
    assert f"read in {NY} it is pass; read in " in r.detail and "it would be fail" in r.detail
    assert r.id in hold.held
    # it stops at the first zone that differs
    assert len(chk.seen) == 2 and chk.seen[1][1] in zone_hold.reps("2026-03-05")


def test_a_result_every_zone_gives_alike_does_not_wait(case01):
    hold, chk = zone_hold.ZoneHold.build(case01), Fake(_alike)
    r = hold.check(chk, _asm(MONTH), case01)
    assert r.outcome is CheckOutcome.PASS and zone_hold.HELD_MARK not in r.detail
    assert not hold.held
    # every other offset that day, and every pair of ends, was tried
    assert len(chk.seen) == 1 + len(hold.others(MONTH)) + len(hold.pairs(MONTH))
    assert hold.reruns == len(chk.seen) - 1


def test_an_open_result_is_never_rerun(case01):
    hold = zone_hold.ZoneHold.build(case01)
    chk = Fake(lambda w, z: CheckOutcome.INCONCLUSIVE)
    r = hold.check(chk, _asm(MINUTE), case01)
    assert r.outcome is CheckOutcome.INCONCLUSIVE and len(chk.seen) == 1


def test_a_claim_that_writes_its_own_zone_never_waits(case01):
    own = MINUTE.model_copy(update={"raw": "At 2:31 a.m. EST on March 5, 2026"})
    hold, chk = zone_hold.ZoneHold.build(case01), Fake(_flips)
    assert hold.phones(_asm(own)) == []
    r = hold.check(chk, _asm(own), case01)
    assert r.outcome is CheckOutcome.PASS and len(chk.seen) == 1


def test_a_window_read_in_a_zone_the_examiner_gave_never_waits(case01):
    with case01:
        case01.execute("UPDATE devices SET timezone = NULL")
    for did in PHONES:
        actions.set_device_zone(case01, did, NY, EXAMINER)
    assert zones.device_zones(case01) == dict.fromkeys(PHONES, NY)
    hold, chk = zone_hold.ZoneHold.build(case01), Fake(_flips)
    assert zone_hold.asked(case01) == [] and hold.stated == {}
    r = hold.check(chk, _asm(MINUTE), case01)
    assert r.outcome is CheckOutcome.PASS and len(chk.seen) == 1


def test_a_named_phone_is_the_one_read(case01):
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.phones(_asm(MINUTE)) == list(PHONES)
    assert hold.phones(_asm(MINUTE, ("dev:item2",))) == ["dev:item2"]


# ---------------------------------------------------------------- the real checks, audited


def _components(conn: sqlite3.Connection, on: bool = True) -> pipeline.Components:
    gold = load_jsonl(rp.gold_path("case01"), GoldClaim)
    comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    comps.zone_hold = on
    return comps


def _audit(conn: sqlite3.Connection, on: bool = True) -> None:
    pipeline.run_audit(conn, _components(conn, on), claim_ids=["C03", "C10"])


def _waits(conn: sqlite3.Connection, claim_id: str) -> bool:
    st = claim_state(conn, claim_id)
    assert st is not None
    return bool(zone_hold.held_results(st.checks))


def _verdict(conn: sqlite3.Connection, claim_id: str) -> Verdict:
    st = claim_state(conn, claim_id)
    assert st is not None and st.decision is not None
    return st.decision.verdict


def test_the_audit_holds_a_time_another_zone_would_read_otherwise(case01, tmp_path):
    # C10: "At 2:31 a.m. on March 5, 2026" fails in New York; read in UTC the record is there.
    _audit(case01)
    assert _waits(case01, "C10") and _verdict(case01, "C10") is Verdict.UNPROVEN
    st = claim_state(case01, "C10")
    assert st is not None
    held = zone_hold.held_results(st.checks)
    assert all(r.outcome is CheckOutcome.INCONCLUSIVE for r in held)
    assert zone_hold.waits_lines(case01, st.assumptions, st.checks) == [
        zone_hold.WAITS_LINE.format(zone=NY, date="March 5, 2026")
    ]
    # C03 counts 13 rows from March 10 through March 31 in every zone and pair of zones
    assert not _waits(case01, "C03")
    off = rp.build_case("case01", tmp_path / "off.db")
    try:
        _audit(off, on=False)
        assert _verdict(off, "C10") is Verdict.CONTRADICTED and not _waits(off, "C10")
        assert _verdict(off, "C03") == _verdict(case01, "C03")
    finally:
        off.close()


# ---------------------------------------------------------------- b: a LEAPP phone's own records


def _leapp(tmp_path: Path) -> sqlite3.Connection:
    """An Android phone that recorded New York, and only New York, each day from March 1 to 10,
    2024."""
    lv = Lava(leapp="ALEAPP")
    for day in range(1, 11):
        at = f"2024-03-{day:02d}T12:00:00Z"
        lv.add("get_battery_usage_v4", **{"Timestamp": at, "Timezone": NY})
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    LeappImporter(source_id="p").import_source(lv.write_zip(tmp_path / "p.zip"), conn)
    return conn


def _day(y: int, m: int, d: int, tz: str = NY, raw: str | None = None) -> TimeWindow:
    from core.audit.assumptions import local_window

    start = datetime(y, m, d)
    return local_window(start, start + timedelta(days=1), tz, raw or f"On {start:%B} {d}, {y}")


def test_a_leapp_phone_whose_own_zone_records_cover_the_window_never_waits(tmp_path):
    from core.ingest import coverage

    conn = _leapp(tmp_path)
    device = coverage.load(conn, "p").payload["leapp"]["device"]
    assert device["timezone"] and device["zones_seen"] and "zone_spans" not in device
    (did,) = conn.execute("SELECT id FROM devices").fetchone()
    hold = zone_hold.ZoneHold.build(conn)
    assert hold.stated == {did: NY} and did in hold.covered
    inside, outside = _asm(_day(2024, 3, 5)), _asm(_day(2024, 4, 5))
    chk = Fake(_flips)
    r = hold.check(chk, inside, conn)
    assert r.outcome is CheckOutcome.PASS and len(chk.seen) == 1
    assert _held(hold.check(chk, outside, conn))
    # a window that runs past the last record is outside them too
    past = _asm(_day(2024, 3, 10))
    assert hold.phones(past) == [did] and _held(hold.check(Fake(_flips), past, conn))
    conn.close()


# ---------------------------------------------------------------- c: the pair rule


def _only_pairs(w0: TimeWindow) -> Callable[[TimeWindow, str | None], CheckOutcome]:
    """Fails only on a window whose ends were read in two zones: a pair is read in the window's
    own zone with another range; a single zone is read as that zone."""

    def decide(w: TimeWindow, z: str | None) -> CheckOutcome:
        moved = (w.start_utc, w.end_utc) != (w0.start_utc, w0.end_utc)
        return CheckOutcome.FAIL if z == w0.tz and moved else CheckOutcome.PASS

    return decide


def test_a_window_over_an_hour_waits_when_only_two_zones_at_its_ends_change_it(case01):
    hold, chk = zone_hold.ZoneHold.build(case01), Fake(_only_pairs(MONTH))
    pairs = hold.pairs(MONTH)
    assert pairs  # case01 holds records near both ends
    for x in pairs:  # each pair holds a set of records no single zone gives
        assert hold._sig(x) not in {
            hold._sig(zone_hold.reread(MONTH, z)) for z in hold.others(MONTH)
        }
    r = hold.check(chk, _asm(MONTH), case01)
    assert _held(r) and "read with its start and its end in two zones it would be fail" in r.detail
    # every single zone ran first, and passed
    singles = [z for _w, z in chk.seen[1:] if z != NY]
    assert singles == hold.others(MONTH)


def test_a_window_of_an_hour_or_less_never_gets_pairs(case01):
    hour = TimeWindow(
        start_utc=datetime(2026, 3, 19, 18, tzinfo=UTC),
        end_utc=datetime(2026, 3, 19, 18, 59, 59, 999999, tzinfo=UTC),
        tz=NY,
        raw="Between 2 and 3 p.m. on March 19, 2026",
    )
    exactly = hour.model_copy(update={"end_utc": datetime(2026, 3, 19, 19, tzinfo=UTC)})
    hold = zone_hold.ZoneHold.build(case01)
    for w in (MINUTE, hour, exactly):
        assert w.end_utc - w.start_utc <= zone_hold.PAIR_LONG
        assert hold.pairs(w) == []
        chk = Fake(_only_pairs(w))
        r = hold.check(chk, _asm(w), case01)
        assert r.outcome is CheckOutcome.PASS
        assert len(chk.seen) == 1 + len(hold.others(w))
    longer = hour.model_copy(update={"end_utc": datetime(2026, 3, 19, 19, 0, 1, tzinfo=UTC)})
    assert hold.pairs(longer)


# ---------------------------------------------------------------- d: the examiner's answer


def _answer(conn: sqlite3.Connection, answer: str) -> None:
    for did in PHONES:
        actions.answer_zone_question(conn, did, answer, EXAMINER)


def test_kept_stops_the_wait_on_the_next_audit_and_other_answers_keep_it(case01):
    _audit(case01)
    assert _waits(case01, "C10")
    st = claim_state(case01, "C10")
    assert st is not None and not st.stale

    _answer(case01, zone_hold.KEPT)
    st = claim_state(case01, "C10")
    assert st is not None and st.stale and STALE_AUDIT in st.explain_lines()  # "Not current"
    assert _waits(case01, "C10")  # the stored result still waits until the next audit
    _audit(case01)
    st = claim_state(case01, "C10")
    assert st is not None and not st.stale
    assert not _waits(case01, "C10") and _verdict(case01, "C10") is Verdict.CONTRADICTED

    for answer in (zone_hold.OTHER, zone_hold.UNKNOWN):
        _answer(case01, answer)
        st = claim_state(case01, "C10")
        assert st is not None and st.stale and STALE_AUDIT in st.explain_lines()
        _audit(case01)
        assert _waits(case01, "C10") and _verdict(case01, "C10") is Verdict.UNPROVEN
        st = claim_state(case01, "C10")
        assert st is not None and not st.stale


def test_an_answer_for_a_zone_the_file_no_longer_states_is_ignored(case01):
    _answer(case01, zone_hold.KEPT)
    assert set(zone_hold.answers(case01)) == set(PHONES)
    assert zone_hold.ZoneHold.build(case01).kept == set(PHONES)
    chicago = "America/Chicago"
    with case01:  # a new import states another zone for the phones
        case01.execute("UPDATE devices SET timezone = ?", (chicago,))
    assert zone_hold.answers(case01) == {}
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.kept == set() and hold.stated == dict.fromkeys(PHONES, chicago)
    w = MINUTE.model_copy(update={"tz": chicago})
    chk = Fake(lambda x, z: CheckOutcome.PASS if z in (None, chicago) else CheckOutcome.FAIL)
    assert _held(hold.check(chk, _asm(w), case01))


def test_a_kept_answer_for_one_phone_leaves_the_other_waiting(case01):
    actions.answer_zone_question(case01, "dev:item1", zone_hold.KEPT, EXAMINER)
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.phones(_asm(MINUTE, ("dev:item1",))) == []
    assert hold.phones(_asm(MINUTE)) == ["dev:item2"]  # the kept phone is left out
    assert _held(hold.check(Fake(_flips), _asm(MINUTE), case01))


def test_an_answer_outside_the_three_or_for_a_phone_not_asked_is_refused(case01):
    with pytest.raises(actions.ReviewError, match="three answers"):
        actions.answer_zone_question(case01, "dev:item1", "maybe", EXAMINER)
    with pytest.raises(actions.ReviewError, match="no phone"):
        actions.answer_zone_question(case01, "dev:nope", zone_hold.KEPT, EXAMINER)


# ---------------------------------------------------------------- e: the bundle


@pytest.mark.parametrize("answer", [zone_hold.KEPT, zone_hold.OTHER, zone_hold.UNKNOWN])
def test_the_bundle_verifies_with_each_answer(case01, tmp_path, answer):
    _audit(case01)
    _answer(case01, answer)
    _audit(case01)
    assert _waits(case01, "C10") is (answer != zone_hold.KEPT)
    path = export.export_bundle(
        case01, tmp_path / "bundle.zip", EXAMINER, counsel_confirmed=True, include="all"
    ).path
    findings = verify_bundle(path)
    assert not failed(findings), [f"{f.check}: {f.detail}" for f in findings if f.level == "FAIL"]


# ---------------------------------------------------------------- f: the near miss


NEAR_QUOTE = "dont call me about it, use telegram"  # the record says "text"


def _near_case(
    folder: Path, name: str, on: bool = True, days: int = 1, kept: bool = False
) -> sqlite3.Connection:
    """C12 edited to quote the record nearly right (tests/test_near_miss.py): the record was
    sent at 2:22 p.m. on March 19, 2026 in New York. The claim's window starts on March 19 and
    lasts `days` days."""
    from core.audit.assumptions import local_window
    from core.contracts import ClaimStatus
    from eval.pipeline_fakes import FAKE_REVIEW_RUN, FAKE_STANCE_RUN, FakeReviewer, PhraseLabeler

    conn = rp.build_case("case01", folder / f"{name}.db")
    raw = "On March 19, 2026" if days == 1 else f"From March 18 through March {17 + days}, 2026"
    first = datetime(2026, 3, 19 if days == 1 else 18)
    actions.set_claim_status(
        conn,
        "C12",
        ClaimStatus.EDITED,
        EXAMINER,
        text=f'{raw}, PETROV texted REYES: "{NEAR_QUOTE}".',
    )
    if kept:
        _answer(conn, zone_hold.KEPT)
    day = local_window(first, first + timedelta(days=days), NY, raw)
    people = ["person:dev:item1:owner", "person:dev:item2:owner"]
    rows = [
        Proposal("sender", {"quoted_text": NEAR_QUOTE, "person_ids": people[:1]}),
        Proposal("record_time", {"quoted_text": NEAR_QUOTE, "person_ids": people, "window": day}),
    ]
    comps = pipeline.real_components(
        conn,
        replace={"labeler": PhraseLabeler(), "reviewer": FakeReviewer(False)},
        filler=lambda claim, _allowed: rows,
    )
    comps.reviewable = lambda item: False
    comps.model_runs = (*comps.model_runs, FAKE_STANCE_RUN, FAKE_REVIEW_RUN)
    comps.zone_hold = on
    pipeline.run_audit(conn, comps, claim_ids=["C12"])
    return conn


def _near(conn: sqlite3.Connection) -> list[CheckResult]:
    st = claim_state(conn, "C12")
    assert st is not None
    return [r for r in st.checks if r.check_name == "nearest_record"]


def test_a_near_miss_every_zone_gives_alike_is_kept(tmp_path):
    # From March 18 through March 20: 2:22 p.m. on March 19 in New York is inside the window
    # read in every zone, and with its ends in any two.
    conn = _near_case(tmp_path, "three-days", days=3)
    try:
        assert len(_near(conn)) == 2  # the sender row and the time row
    finally:
        conn.close()


def test_the_near_miss_is_dropped_when_another_zone_gives_another_nearest_record(tmp_path):
    # On March 19 read 14 hours ahead of UTC (Pacific/Kiritimati) ends before 2:22 p.m. New
    # York time, so read there the day holds no near record.
    off = _near_case(tmp_path, "off", on=False)
    on = _near_case(tmp_path, "on")
    kept = _near_case(tmp_path, "kept", kept=True)
    try:
        assert len(_near(off)) == 2
        assert _near(on) == []
        st = claim_state(on, "C12")
        assert st is not None and st.near == []
        # the examiner's "Yes, it kept this zone" lets it stand
        assert [r.id for r in _near(kept)] == [r.id for r in _near(off)]
    finally:
        for c in (off, on, kept):
            c.close()


def test_a_result_read_in_a_file_that_says_utc_waits_like_any_other(case01):
    with case01:
        case01.execute("UPDATE devices SET timezone = 'UTC'")
    a = _asm(MINUTE)
    a = a.model_copy(
        update={
            "params": a.params.model_copy(
                update={"window": a.params.window.model_copy(update={"tz": "UTC"})}
            )
        }
    )
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.check(Fake(_flips), a, case01).outcome is CheckOutcome.INCONCLUSIVE
    for did in PHONES:
        actions.answer_zone_question(case01, did, zone_hold.KEPT, EXAMINER)
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.check(Fake(_flips), a, case01).outcome is CheckOutcome.PASS


# ---------------------------------------------------------------- the near miss's tries
# (Claude review of #403: only held windows move, and every held window's zones and pairs)


def test_the_near_miss_tries_never_move_a_window_that_writes_its_own_zone(case01):
    own = TimeWindow(
        start_utc=datetime(2026, 3, 5, 2, 14, tzinfo=UTC),
        end_utc=datetime(2026, 3, 5, 2, 14, 59, 999999, tzinfo=UTC),
        tz=NY,
        raw="At 9:14 p.m. EST on March 4, 2026",
    )
    a1, a2 = _asm(own), _asm(MINUTE)
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.phones(a1) == [] and hold.phones(a2)
    tries = zone_hold.near_tries(hold, [a1, a2])
    assert tries
    for _zone, move in tries:
        assert move(a1) == a1  # its own zone: never read in another
    assert any(move(a2) != a2 for _zone, move in tries)


def test_the_near_miss_tries_every_held_window_s_zones_and_pairs(case01):
    a1, a2 = _asm(MINUTE), _asm(MONTH)
    hold = zone_hold.ZoneHold.build(case01)
    tries = zone_hold.near_tries(hold, [a1, a2])
    zones_tried = {z for z, move in tries if move(a1) != a1}
    assert set(hold.others(MINUTE)) | set(hold.others(MONTH)) <= zones_tried
    pairs = {move(a2).params.window for _z, move in tries if move(a1) == a1 and move(a2) != a2}
    assert pairs >= set(hold.pairs(MONTH)) and hold.pairs(MONTH)


# ---------------------------------------------------------------- which phones (overseer 12-29)
# Only the phones an assumption names are held; every phone whose file states the window's zone
# only when it names none of them, and never when the examiner gave that zone for one it names.
# A rerun moves only the phones in question. The independent proof is
# tests/test_zone_hold_signed.py.


def _no_zone(conn: sqlite3.Connection, did: str, given: str | None = None) -> None:
    with conn:
        conn.execute("UPDATE devices SET timezone = NULL WHERE id = ?", (did,))
    if given:
        actions.set_device_zone(conn, did, given, EXAMINER)


def test_only_the_named_phone_is_in_question(case01):
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.phones(_asm(MINUTE)) == list(PHONES)
    assert hold.phones(_asm(MINUTE, ("dev:item2",))) == ["dev:item2"]


def test_a_named_phone_whose_zone_the_examiner_gave_never_waits(case01):
    _no_zone(case01, "dev:item2", NY)
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.phones(_asm(MINUTE, ("dev:item2",))) == []
    # naming a phone with no zone at all falls back to the phone whose file states the zone
    actions.set_device_zone(case01, "dev:item2", "", EXAMINER)  # the given zone cleared
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.phones(_asm(MINUTE, ("dev:item2",))) == ["dev:item1"]


def test_a_rerun_moves_only_the_phones_in_question(case01):
    _no_zone(case01, "dev:item2", "America/Chicago")
    with zones.read_as("Asia/Tokyo", ["dev:item1"]):
        got = zones.device_zones(case01)
    assert got == {"dev:item1": "Asia/Tokyo", "dev:item2": "America/Chicago"}
    assert zones.device_zones(case01)["dev:item1"] == NY  # outside, as stored
    hold = zone_hold.ZoneHold.build(case01)
    assert hold.moving(_asm(MINUTE)) == ["dev:item1"]


class PhoneZone(Fake):
    """A check whose outcome reads a phone's own zone (as the weekday check reads a record's date
    in it), not its window's: it passes while dev:item1 reads as New York."""

    def run(self, a: Assumption, conn: sqlite3.Connection) -> CheckResult:
        z = zones.device_zones(conn)["dev:item1"]
        self.seen.append((a.params.window, z))  # type: ignore[arg-type]
        ok = CheckOutcome.PASS if z == NY else CheckOutcome.FAIL
        return result(a.id, self.name, self.version, ok, "searched", "Checked.")


def test_every_rerun_moves_the_phones_of_the_assumption_it_reruns(case01):
    """A reread window names another zone, which no phone states: the phones in question are
    still the original assumption's, so a check that reads the phone's zone is held too (Claude
    review of e0e6013f)."""
    _no_zone(case01, "dev:item2", "America/Chicago")
    hold, chk = zone_hold.ZoneHold.build(case01), PhoneZone(_alike)
    r = hold.check(chk, _asm(MINUTE, ("dev:item1",)), case01)
    assert _held(r) and "it would be fail" in r.detail
    assert chk.seen[1][1] != NY  # the rerun read dev:item1 in another zone


def _leapp_and_another(tmp_path: Path) -> tuple[sqlite3.Connection, str, str]:
    """The LEAPP phone above, whose own records cover March 1 to 10, 2024, and a second phone
    whose file states New York too, with no dated zone records."""
    conn = _leapp(tmp_path)
    (covered,) = conn.execute("SELECT id FROM devices").fetchone()
    conn.execute(
        "INSERT INTO sources SELECT 'q', kind, fidelity, extraction_type, 'q.ufdr', 'f' || sha256,"
        " tool_name, tool_version, extracted_at_utc, imported_at_utc FROM sources WHERE id = 'p'"
    )  # another phone's file, of another kind of import: no dated zone records
    conn.execute(
        "INSERT INTO devices VALUES ('dev:other', 'q', 'x', 'phone', NULL, NULL, ?)", (NY,)
    )
    return conn, covered, "dev:other"


@pytest.mark.parametrize("answer", [None, zone_hold.KEPT, zone_hold.OTHER, zone_hold.UNKNOWN])
def test_a_covered_leapp_phone_never_waits_beside_another_phone_of_its_zone(tmp_path, answer):
    """Kept and covered phones are left out one at a time, so a mix of the two never holds the
    covered one, nor lists it as not answered (Claude duet on e0e6013f)."""
    conn, covered, other = _leapp_and_another(tmp_path)
    if answer is not None:
        actions.answer_zone_question(conn, other, answer, EXAMINER)
    hold = zone_hold.ZoneHold.build(conn)
    assert hold.stated == {covered: NY, other: NY} and covered in hold.covered
    a = _asm(_day(2024, 3, 5))  # names neither phone
    r = hold.check(Fake(_flips), a, conn)
    if answer == zone_hold.KEPT:
        assert hold.phones(a) == [] and r.outcome is CheckOutcome.PASS
        assert zone_hold.zone_lines(conn, [a], [r]) == []
        return
    assert hold.phones(a) == hold.moving(a) == [other]
    assert r.outcome is CheckOutcome.INCONCLUSIVE and r.id in hold.held
    assert zone_hold.held_phones(conn, [([a], [r])]) == {other}  # Limitations: never the covered
    (line, waits), *rest = zone_hold.zone_lines(conn, [a], [r])
    assert not rest and waits is (answer is None)
    want = zone_hold.HELD_MARK if answer is None else zone_hold.NOT_USED_MARK
    assert hold.mark(a).startswith(want) and want in r.detail
