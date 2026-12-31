"""The time check never says the claim's time is wrong while a record it cannot read may be the
one the claim is about. Each test here fails when its one guard is taken out."""

from __future__ import annotations

import pytest

from core.contracts import CheckOutcome
from core.enrich.records import TEXTS_APART
from tests.checks.test_unit import _P1_WINDOW, A, B, _side_call, _with_calls, build, check


@pytest.mark.parametrize("length", [None, 90])  # no length either, or one the claim allows
def test_an_undated_call_that_may_be_the_one_claimed_holds_the_length_open(length):
    """One call in the window, 0 seconds long, and one whose time the phone does not give. The
    claim's call lasted one to two minutes."""
    conn = _with_calls(build(), ["2026-03-10T15:00:00Z"], [0])
    both = dict(person_ids=[A, B], device_ids=["dev:p1"], window=_P1_WINDOW, channels=["call"])
    r = check(conn, "record_time", duration_s=(60, 120), **both)
    assert r.outcome is CheckOutcome.FAIL, r.detail  # with every call dated
    _side_call(conn, "call:p1:undated", "a:p1:own", "a:p1:b", None, length)
    r = check(conn, "record_time", duration_s=(60, 120), **both)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, r.detail


@pytest.mark.parametrize(
    ("inside", "outcome"),
    [
        (f"see you at noon{TEXTS_APART}not coming", CheckOutcome.INCONCLUSIVE),
        ("not coming", CheckOutcome.FAIL),
    ],
)
def test_a_record_holding_two_texts_for_one_message_holds_the_time_open(inside, outcome):
    """The quoted words stand alone in a message outside the window. Inside it, the export gives
    one message two texts, and one of them is the quote: that may be the message claimed."""
    conn = build()
    quoted, other = "see you at noon", "msg:p1:5"
    conn.execute("UPDATE messages SET ts_utc = '2026-01-01T12:00:00Z' WHERE body = ?", (quoted,))
    n = conn.execute(
        "UPDATE messages SET body = ?, ts_utc = '2026-03-10T15:00:00Z' WHERE id = ?",
        (inside, other),
    ).rowcount
    assert n == 1
    r = check(conn, "record_time", quoted_text=quoted, window=_P1_WINDOW)
    assert r.outcome is outcome, r.detail
    assert (other in r.record_ids) is (outcome is CheckOutcome.INCONCLUSIVE)
