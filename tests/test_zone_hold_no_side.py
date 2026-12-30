"""The phone-zone hold beside a call stored with no side whose record names both parties (#398's
`naming_both`): a count read in the zone only the file states waits when another zone takes that
call into the window, an answer "Yes, it kept this zone" lets it stand, and the reads the hold
keeps for one claim give what reading the database each time gives. Invented data, no model."""

from __future__ import annotations

from datetime import datetime

from core.audit import zone_hold
from core.audit.assumptions import TEMPLATES, instantiate
from core.audit.checks import CHECKS
from core.audit.checks._common import reads_kept
from core.contracts import CheckOutcome
from core.review import actions
from tests.checks.helpers import window
from tests.checks.test_no_side_records import BOTH, NAMING_BOTH, call, calls

NY = "America/New_York"
# March 4 in New York; the call naming both is at 06:00 UTC on March 5, 1:00 a.m. there, so it is
# outside, and read in a zone five or more hours further west (Los Angeles: 10 p.m.) it is inside
MARCH_4, MARCH_5 = (
    window(datetime(2026, 3, d), datetime(2026, 3, d + 1), f"on March {d}, 2026", tz=NY)
    for d in (4, 5)
)


def _phone(tmp_path):
    conn = calls(tmp_path, call(*NAMING_BOTH["two callers"], day=5, hour=6))
    conn.execute("UPDATE devices SET timezone = ?", (NY,))  # the zone only the file states
    (device,) = conn.execute("SELECT id FROM devices").fetchone()
    return conn, device


def _none_between(device, w):
    return instantiate(
        "CT",
        "message_count",
        {"person_ids": BOTH, "device_ids": [device], "window": w, "channels": ["call"],
         "expected_count": 0, "count_op": "eq"},
    )  # fmt: skip


def _held(r) -> bool:
    return r.outcome is CheckOutcome.INCONCLUSIVE and zone_hold.HELD_MARK in r.detail


def test_a_count_beside_a_call_with_no_side_waits_until_the_zone_is_answered(tmp_path):
    conn, device = _phone(tmp_path)
    (name,) = TEMPLATES["message_count"].checks
    chk, a = CHECKS[name], _none_between(device, MARCH_4)
    assert chk.run(a, conn).outcome is CheckOutcome.PASS  # read in New York, the call is March 5
    hold = zone_hold.ZoneHold.build(conn)
    assert hold.phones(a) == [device]
    with reads_kept(conn):
        r = hold.check(chk, a, conn)
    assert _held(r) and f"read in {NY} it is pass" in r.detail
    assert "it would be inconclusive" in r.detail  # another zone takes the call naming both in

    actions.answer_zone_question(conn, device, zone_hold.KEPT, "expert:Dana Reyes")
    kept = zone_hold.ZoneHold.build(conn)
    with reads_kept(conn):
        r = kept.check(chk, a, conn)
    assert r.outcome is CheckOutcome.PASS and not _held(r)


def test_the_reads_kept_for_a_claim_give_what_each_read_gives_beside_a_call_with_no_side(
    tmp_path,
):
    conn, device = _phone(tmp_path)
    (name,) = TEMPLATES["message_count"].checks
    chk = CHECKS[name]
    made = [_none_between(device, w) for w in (MARCH_4, MARCH_5)]
    plain = [chk.run(a, conn) for a in made]
    assert [r.outcome for r in plain] == [CheckOutcome.PASS, CheckOutcome.INCONCLUSIVE]
    with reads_kept(conn):
        kept = [chk.run(a, conn) for a in made] + [chk.run(a, conn) for a in reversed(made)]
    assert kept == [*plain, *reversed(plain)]
