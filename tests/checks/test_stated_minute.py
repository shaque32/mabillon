"""The call that began in the minute a claim states (caller 1.2.0, nearest_record shape 4; rules
draft 3, Arsh, 2026-12-24), on small logs. Every value is invented."""

from __future__ import annotations

from datetime import UTC
from datetime import datetime as D
from typing import Any

import pytest

from core.audit.assumptions import instantiate
from core.audit.checks import run_checks
from core.audit.checks.nearest import NearestRecordCheck
from core.contracts import CheckOutcome as O
from core.contracts import CheckResult, TimeWindow
from tests.checks.helpers import stipulate, window
from tests.checks.test_reason_lines import LINKED, OTHER, OWN, OWNER, PLAIN, Y, case

START, END = D(2026, 6, 2, 11, 46), D(2026, 6, 2, 12, 2)
SAID = "On June 2, 2026, at about 11:54 a.m."


def at(minute: int, second: int = 30) -> str:
    return f"2026-06-02T{15 + minute // 60}:{minute % 60:02}:{second:02}Z"  # 11:MM in New York


def by_y(k: int, ts: str | None, **more: Any) -> dict[str, Any]:
    return {"id": f"c:{k}", "kind": "c", "from": LINKED, "to": OWN, "ts": ts,
            "way": "incoming", **more}  # fmt: skip


def by_owner(k: int, ts: str | None, **more: Any) -> dict[str, Any]:
    return {"id": f"c:{k}", "kind": "c", "from": OWN, "to": LINKED, "ts": ts,
            "way": "outgoing", **more}  # fmt: skip


def read(
    rows: list[dict[str, Any]], raw: str = SAID, start: D = START, end: D = END, **p: Any
) -> tuple[CheckResult, CheckResult | None]:
    """The caller check on "Y called the owner ..." and the near miss beside it, if any."""
    conn = case(rows)
    a = instantiate(
        "C1",
        "caller",
        {"person_ids": [OWNER, Y], "device_ids": ["dev:p1"], "channels": ["call"],
         "sent_by": [Y], "window": window(start, end, raw), **p},
    )  # fmt: skip
    (r,) = run_checks(a, conn)
    near = NearestRecordCheck().after([a], [r], conn)
    return r, near[0] if near else None


def test_the_call_placed_as_claimed_in_the_stated_minute_passes():
    r, near = read([by_y(1, at(54)), by_owner(2, at(57))])
    assert r.outcome is O.PASS and r.record_ids == ("c:1",) and near is None
    assert "that are or may be between them, only c:1 began in that minute" in r.detail
    assert "so 1 other call(s) in the window are not the one the claim names" in r.detail


@pytest.mark.parametrize(("clock", "hour"), [("EDT", 5), ("EST", 6)])
def test_the_minute_is_read_in_both_1_a_m_hours_of_the_night_the_clocks_go_back(clock, hour):
    # CodeRabbit on #391: a second added on the local clock moved the second hour to the first
    w = TimeWindow(
        start_utc=D(2026, 11, 1, hour, 46, tzinfo=UTC),
        end_utc=D(2026, 11, 1, hour + 1, 2, tzinfo=UTC),
        tz="America/New_York",
        raw=f"On November 1, 2026, at about 1:54 a.m. {clock}",
    )
    r, near = read(
        [
            by_y(1, f"2026-11-01T0{hour}:54:30Z"),
            by_owner(2, f"2026-11-01T0{hour}:57:30Z"),
        ],
        window=w,
    )
    assert r.outcome is O.PASS and r.record_ids == ("c:1",) and near is None
    assert "The claim states 01:54." in r.detail


def test_the_call_placed_the_other_way_is_named_and_decides_nothing():
    r, near = read([by_y(1, at(57)), by_owner(2, at(54))])
    assert r.outcome is O.INCONCLUSIVE
    assert near is not None and near.outcome is O.INCONCLUSIVE and near.record_ids == ("c:2",)
    assert "c:2 at 2026-06-02 11:54:30 EDT" in near.detail
    assert "It was placed by the other side" in near.detail
    # the claim may mean the call Y did place at 11:57, so the expert is told of it
    assert "1 other call in the claim's time range was placed as the claim says" in near.detail
    assert "c:1 at 2026-06-02 11:57:30 EDT" in near.detail


@pytest.mark.parametrize(
    "other",
    [
        by_y(9, at(50), way="unknown"),  # does not say who placed it
        by_y(9, at(50), **{"from": None, "to": None}),  # names neither side
        by_owner(9, at(50), to=None),  # names only the phone's own side
        by_y(9, at(50), **{"from": PLAIN}),  # Y's number in another spelling, perhaps
        by_y(9, at(50), to=PLAIN),  # may name one phone line twice
        by_owner(9, at(50), way="incoming"),  # its accounts sit on the wrong side for that
    ],
)
def test_the_near_miss_names_every_call_the_log_leaves_open(other):
    own, near = read([by_owner(2, at(54)), other])
    assert near is not None and near.record_ids == ("c:2",)
    assert (
        "The caller check says why it does not rule out 1 other call in the claim's time range: "
        "c:9 at 2026-06-02 11:50:30 EDT" in near.detail
    )
    assert "c:9" in own.detail  # and it does
    _, near = read([by_owner(2, at(54)), other, by_y(3, at(57))])
    assert near is not None and "c:9 at" in near.detail and "c:3 at" in near.detail
    _, near = read([by_owner(2, at(54)), by_y(3, at(57))])
    assert near is not None and "does not rule out" not in near.detail


def test_the_near_miss_says_the_length_and_app_it_was_read_for():
    for other in (by_y, by_owner):
        rows = [by_owner(2, at(54), s=300), other(9, at(50), s=None)]
        _, near = read(rows, duration_s=(270, 330))
        assert near is not None
        assert "One call lasting 270 to 330 s began in the minute the claim states" in near.detail
        assert "c:9 at 2026-06-02 11:50:30 EDT (no recorded length)" in near.detail
        assert "lasting 270 to 330 s" in near.searched
    # Y's own call of another length began in that minute too: which one is meant is open
    rows = [by_owner(2, at(54), s=300), by_y(9, at(54, 50), s=600), by_y(3, at(50), s=300)]
    assert read(rows, duration_s=(270, 330))[1] is None
    # somebody else's does not matter
    rows[1] = by_y(9, at(54, 50), s=600, **{"from": OTHER})
    assert read(rows, duration_s=(270, 330))[1] is not None


def test_a_call_that_names_no_one_in_the_minute_may_be_the_claims_whatever_its_length():
    # CodeRabbit on #391: the caller check leaves out a call of another length or app
    rows = [by_owner(2, at(54), s=300), by_y(3, at(57), s=300)]
    said = {"duration_s": (270, 330)}
    assert read(rows, **said)[1] is not None
    nobody = {"s": 600, "from": None, "to": None}
    assert read([*rows, by_y(9, at(54, 50), **nobody)], **said)[1] is None
    # one that began at another time is not it
    assert read([*rows, by_y(9, at(20), **nobody)], **said)[1] is not None


@pytest.mark.parametrize("phones", [{}, {"device_ids": ["dev:p1"]}])
def test_a_call_that_names_no_one_on_a_third_persons_phone_is_not_the_claims(phones):
    rows = [by_owner(2, at(54), s=300), by_y(3, at(57), s=300)]
    nobody = by_y(9, at(54, 50), **{"from": None, "to": None})
    conn = case([*rows, nobody])
    conn.execute("INSERT INTO devices SELECT 'dev:p2', source_id, locator, 'Item 2', NULL, NULL,"
                 " timezone FROM devices WHERE id = 'dev:p1'")  # fmt: skip
    conn.execute("UPDATE calls SET device_id = 'dev:p2' WHERE id = 'c:9'")
    stipulate(conn, "person:third", "THIRD", "dev:p2")
    a = instantiate(
        "C1",
        "caller",
        {"person_ids": [OWNER, Y], "channels": ["call"], "sent_by": [Y],
         "window": window(START, END, SAID), **phones},
    )  # fmt: skip
    assert NearestRecordCheck().after([a], run_checks(a, conn), conn)


def test_two_lengths_in_the_minute_are_not_one_call_logged_twice():
    rows = [by_owner(2, at(54, 5), s=1), by_owner(3, at(54, 40), s=300), by_y(1, at(58))]
    assert read(rows)[1] is None


def test_the_near_miss_names_all_of_them_not_only_the_first_ten():
    rows = [by_y(k, at(47, k), **{"from": None, "to": None}) for k in range(10, 25)]
    _, near = read([by_owner(2, at(54)), *rows])
    assert near is not None and "15 other calls in the claim's time range" in near.detail
    assert all(f"c:{k} at" in near.detail for k in range(10, 25))


def test_one_call_logged_twice_in_the_minute_is_one_near_miss():
    _, near = read([by_y(1, at(57)), by_owner(2, at(54, 5)), by_owner(3, at(54, 9))])
    assert near is not None and near.record_ids == ("c:2",)
    assert "c:3" in near.detail and "may be this call stored twice" in near.detail


@pytest.mark.parametrize("ts", [at(53, 0), at(53, 59), at(55, 0), at(55, 59), None])
@pytest.mark.parametrize(
    "other",
    [
        by_owner(9, None),
        by_y(9, None),
        by_y(9, None, way="unknown"),
        by_y(9, None, **{"from": None, "to": None}),  # names neither side
        by_owner(9, None, to=None),  # names the phone's own side only
        by_y(9, None, **{"from": PLAIN}),  # Y's number in another spelling, perhaps
        by_y(9, None, to=PLAIN),  # may name Y's line twice
    ],
)
@pytest.mark.parametrize("way", ["as claimed", "the other way"])
def test_nothing_is_read_when_another_call_is_beside_the_minute_or_undated(way, other, ts):
    one, far = (by_y, by_owner) if way == "as claimed" else (by_owner, by_y)
    r, near = read([one(1, at(54)), far(2, at(59)), {**other, "ts": ts}])
    assert r.outcome is O.INCONCLUSIVE and near is None


@pytest.mark.parametrize("ts", [at(52, 59), at(56, 0)])
def test_a_call_more_than_a_minute_away_does_not_stop_it(ts):
    r, _ = read([by_y(1, at(54)), by_y(9, ts, **{"from": PLAIN})])
    assert r.outcome is O.PASS and r.record_ids == ("c:1",)


def test_a_call_with_somebody_else_in_the_minute_is_not_between_them():
    r, _ = read([by_y(1, at(54)), by_owner(2, at(57)), by_y(3, at(54), **{"from": OTHER})])
    assert r.outcome is O.PASS and r.record_ids == ("c:1",)
    # and the line does not say that no other call began then
    assert "Of the calls that are or may be between them, only c:1 began" in r.detail


def test_the_line_says_when_only_calls_of_the_stated_length_were_read():
    rows = [by_y(1, at(54), s=60), by_owner(2, at(57), s=60), by_owner(3, at(55), s=900)]
    r, _ = read(rows, duration_s=(45, 75))
    assert r.outcome is O.PASS and r.record_ids == ("c:1",)
    assert "Of the calls of that length that are or may be between them, only c:1" in r.detail


@pytest.mark.parametrize(
    ("raw", "start", "end", "minute"),
    [
        ("On June 2, 2026, at 11:54 a.m.", START, END, 54),  # no "about"
        ("between about 11:46 a.m. and 12:02 p.m.", START, END, 54),  # a range
        ("at about 11:55 a.m.", D(2026, 6, 2, 11, 47), D(2026, 6, 2, 12, 3), 55),  # rounded
        ("at about 11:50 a.m.", D(2026, 6, 2, 11, 42), D(2026, 6, 2, 11, 58), 50),
        ("at about noon", D(2026, 6, 2, 11, 52), D(2026, 6, 2, 12, 8), 60),
        ("at about 11:54 p.m.", START, END, 54),  # not the window's middle
    ],
)
def test_other_ways_to_state_a_time_are_not_read_to_the_minute(raw, start, end, minute):
    rows = [by_y(1, at(minute)), by_owner(2, at(minute + 3))]
    r, near = read(rows, raw, start, end)
    assert r.outcome is O.INCONCLUSIVE and near is None
    rows = [by_owner(1, at(minute)), by_y(2, at(minute + 3))]
    assert read(rows, raw, start, end)[1] is None


def test_a_missed_call_or_an_unknown_direction_is_never_a_near_miss():
    for way in ("unknown", "missed"):
        rows = [by_owner(1, at(54), way=way), by_y(2, at(57))]
        r, near = read(rows)
        assert r.outcome is O.INCONCLUSIVE and near is None, way


def test_calls_all_one_way_read_as_before():
    r, near = read([by_owner(1, at(54)), by_owner(2, at(57))])
    assert r.outcome is O.FAIL and near is None
    r, near = read([by_y(1, at(54)), by_y(2, at(57))])
    assert r.outcome is O.PASS and r.record_ids == ("c:1", "c:2") and near is None
