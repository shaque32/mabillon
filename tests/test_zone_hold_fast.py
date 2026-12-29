"""The phone-zone hold made fast (core/audit/zone_hold.py ZoneHold.judge, core/audit/checks/
_trace.py, the checks' kept reads): it judges every zone and pair as the signed hold does, and
gives the results the checks give when run. Synthetic case01 and invented logs only; no model."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import eval.run_pipeline as rp
from core import zones
from core.audit import zone_hold
from core.audit.checks import _trace, create
from core.audit.checks._common import local_str, reads_kept, window_str
from core.contracts import TimeWindow
from eval import zone_hold_random
from eval.simulated_expert import GoldKey

T0 = datetime(2026, 3, 10, 4, tzinfo=UTC)


def test_a_traced_end_answers_as_the_plain_one_and_notes_what_it_is_compared_with():
    trace = _trace.Trace()
    start = _trace.End(T0, trace, "start")
    end = _trace.End(T0 + timedelta(days=1), trace, "end")
    x = T0 + timedelta(hours=5)
    with trace.on():
        assert start <= x <= end and not x < start and start < end and start == T0
        assert sorted([end, x, start])[0] is start
    assert trace.seen["start"] == {x, T0} and x in trace.seen["end"]
    assert ("start", "__lt__", "end") in trace.both
    assert not trace.window_used and not trace.zone_used
    shape = trace.shape()
    assert shape is not None
    day = T0 + timedelta(days=1)
    hour = timedelta(hours=1)
    # ends between the same values compared with answer every comparison alike
    assert shape.key(T0 + 2 * hour, day) == shape.key(T0 + 3 * hour, day)
    # an end on the other side of one gives another key
    assert shape.key(T0 + 6 * hour, day) != shape.key(T0 + 3 * hour, day)
    assert shape.key(T0, day) != shape.key(T0 + 3 * hour, day)


@pytest.mark.parametrize(
    "use",
    [
        lambda s: s - timedelta(hours=1),
        lambda s: s.date(),
        lambda s: s.astimezone(UTC),
        lambda s: hash(s),
        lambda s: f"{s}",
        lambda s: s.tzinfo,
        lambda s: T0 - s,
    ],
)
def test_any_other_use_of_an_end_makes_the_run_stand_only_for_itself(use):
    trace = _trace.Trace()
    start = _trace.End(T0, trace, "start")
    with trace.on():
        use(start)
    assert trace.window_used and trace.shape() is None


def test_words_for_the_detail_leave_the_run_standing_for_others():
    trace = _trace.Trace()
    values = _trace.traced_window_values(T0, T0 + timedelta(days=1), "America/New_York", trace)
    w = TimeWindow(
        start_utc=T0, end_utc=T0 + timedelta(days=1), tz="America/New_York", raw="that day"
    ).model_copy(update=values)
    with trace.on():
        window_str(w)
    assert not trace.window_used and not trace.zone_used
    with trace.on():
        assert w.tz == "America/New_York"  # a zone compared outside the words is a use
    assert trace.zone_used


def test_a_formatted_end_compared_with_text_is_noted():
    trace = _trace.Trace()
    start = _trace.End(T0, trace, "start")
    with trace.on():
        assert start.strftime("%Y-%m-%dT%H:%M:%SZ") > "2026-03-09T00:00:00Z"
    assert trace.texts == {("start", "%Y-%m-%dT%H:%M:%SZ"): {"2026-03-09T00:00:00Z"}}
    assert not trace.window_used


@pytest.fixture(scope="module")
def case01(tmp_path_factory: pytest.TempPathFactory):  # noqa: ANN201
    conn = rp.build_case("case01", Path(tmp_path_factory.mktemp("case01")) / "case01.db")
    gold = GoldKey(rp.load_jsonl(rp.gold_path("case01"), rp.GoldClaim))
    comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    from core.pipeline import load_claims

    made = [a for c in load_claims(conn) for a in comps.assumptions.build(c)]
    yield conn, made
    conn.close()


def _row(r):  # noqa: ANN001, ANN202
    return (r.id, r.outcome, r.searched, r.record_ids, r.source_ids, r.detail)


def test_kept_reads_give_the_results_of_reading_the_case_each_time(case01):
    conn, made = case01
    checks = create(conn)
    plain = [_row(c.run(a, conn)) for a in made for c in checks if c.applies_to(a)]
    with reads_kept(conn):
        kept = [_row(c.run(a, conn)) for a in made for c in checks if c.applies_to(a)]
        again = [_row(c.run(a, conn)) for a in made for c in checks if c.applies_to(a)]
    assert plain == kept == again and len(plain) > 20


def test_each_zone_and_pair_judged_gives_the_outcome_and_records_of_running_it(case01):
    conn, made = case01
    hold = zone_hold.ZoneHold.build(conn)
    checks = create(conn)
    tried = 0
    with reads_kept(conn):
        for a in made:
            w = a.params.window
            if w is None:
                continue
            tries = [(z, zone_hold.reread(w, z)) for z in hold.others(w)]
            tries += [(w.tz, x) for x in hold.pairs(w)[:60]]
            for chk in checks:
                if not chk.applies_to(a):
                    continue
                for zone, x in tries:
                    moved = zone_hold.with_window(a, x)
                    with zones.read_as(zone, hold.moving(a)):
                        got, want = hold.judge(chk, moved, conn), chk.run(moved, conn)
                    assert (got.outcome, got.record_ids, got.source_ids) == (
                        want.outcome,
                        want.record_ids,
                        want.source_ids,
                    )
                    tried += 1
    assert tried > 1000 and hold.ran < tried / 3  # most were given by an earlier run


def test_invented_logs_hold_alike_with_the_hold_as_first_built():
    for seed in range(1, 61):
        got = zone_hold_random.one(seed)
        assert got["same"], seed


def test_the_detail_words_never_decide_an_outcome():
    """The functions marked text-only return words alone (core/audit/checks/_trace.py)."""
    assert window_str.__code__ in _trace._TEXT_ONLY  # noqa: SLF001
    assert local_str.__code__ in _trace._TEXT_ONLY  # noqa: SLF001
