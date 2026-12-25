"""A call nobody is shown to have answered is not plainly contact: beside it, "no communication
with X" is neither contradicted nor shown, and the call is named for the examiner. A claim about
calls alone still fails on it. Invented data."""

from __future__ import annotations

from datetime import datetime as D

import pytest

from core.contracts import CheckOutcome
from tests.checks.helpers import check, window
from tests.checks.test_unit import A, B, build, without_undated_row

PASS, FAIL, OPEN = CheckOutcome.PASS, CheckOutcome.FAIL, CheckOutcome.INCONCLUSIVE
APRIL = window(D(2026, 4, 1), D(2026, 4, 10), "April 1 to 9")


def phone(*calls):
    """(id, direction, seconds) calls from B to A, or from A when outgoing, on April 5."""
    conn = without_undated_row(build())
    for cid, direction, seconds in calls:
        sides = ("a:p1:own", "a:p1:b") if direction == "outgoing" else ("a:p1:b", "a:p1:own")
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES (?, 'p1', 'x', 'dev:p1',"
            " 'SMS', ?, ?, ?, '2026-04-05T12:00:00Z', ?)",
            (cid, *sides, direction, seconds),
        )
    return conn


def absent(conn, *channels):
    return check(conn, "no_contact", person_ids=[A, B], window=APRIL, channels=list(channels))


UNANSWERED = [
    ("missed", 0),
    ("missed", None),
    ("missed", 31),  # logged missed, whatever its length: a ring, or a voicemail left
    ("incoming", 0),
    ("outgoing", 0),
    ("incoming", None),
    ("outgoing", None),
    ("unknown", None),
]


@pytest.mark.parametrize(("direction", "seconds"), UNANSWERED)
@pytest.mark.parametrize("channels", [(), ("SMS",)])
def test_a_call_not_shown_answered_holds_no_contact_open_and_is_named(direction, seconds, channels):
    r = absent(phone(("call:1", direction, seconds)), *channels)
    assert r.outcome is OPEN, r.detail
    assert r.record_ids == ("call:1",) and "call:1" in r.detail
    assert "answered" in r.detail


@pytest.mark.parametrize(("direction", "seconds"), UNANSWERED)
def test_no_calls_still_fails_on_it(direction, seconds):
    assert absent(phone(("call:1", direction, seconds)), "call").outcome is FAIL


@pytest.mark.parametrize("direction", ["incoming", "outgoing", "unknown"])
def test_a_call_with_a_length_is_contact(direction):
    r = absent(phone(("call:1", direction, 1), ("call:2", "missed", 0)))
    assert r.outcome is FAIL
    assert r.record_ids == ("call:1", "call:2")  # the missed call is shown beside it


def test_a_message_is_contact_beside_an_unanswered_call():
    conn = phone(("call:1", "missed", 0))
    r = check(conn, "no_contact", person_ids=[A, B],
              window=window(D(2026, 3, 1), D(2026, 4, 10), "March 1 to April 9"))  # fmt: skip
    assert r.outcome is FAIL
    assert any(i.startswith("msg:") for i in r.record_ids)


def test_with_no_call_the_absence_passes_as_before():
    assert absent(phone()).outcome is PASS
