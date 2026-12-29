"""A call nobody is shown to have answered is not plainly contact: beside it, "no communication
with X" is neither contradicted nor shown, and the call is named for the examiner. A claim about
calls alone still fails on it. Invented data."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime as D

import pytest

from core.contracts import CheckOutcome
from eval.fidelity.check_statements import Statements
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


def counted(conn, op, n):
    return check(conn, "message_count", person_ids=[A, B], device_ids=["dev:p1"], window=APRIL,
                 channels=["call"], expected_count=n, count_op=op)  # fmt: skip


def at_least_two(conn):
    return counted(conn, "ge", 2)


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


def on_disk(conn, path):
    disk = sqlite3.connect(path)
    conn.commit()
    conn.backup(disk)
    disk.close()


def listed(conn, **calls: list[str]):
    return listing(conn, calls_with_two_lengths=calls)


def listing(conn, **lists):
    payload = json.dumps(lists)
    conn.execute("DELETE FROM source_coverage WHERE source_id = 'p1'")
    conn.execute(
        "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
        " VALUES ('p1', 'ufdr', '1', ?)",
        (payload,),
    )
    return conn


def test_a_call_written_with_two_lengths_above_none_was_answered():
    """The record writes 1:00 and 1:15, so no length is stored; either way it was answered."""
    conn = phone(("call:1", "incoming", None))
    assert absent(conn).outcome is OPEN
    r = absent(listed(conn, answered=["call:1"], open=[]))
    assert r.outcome is FAIL and r.record_ids == ("call:1",)
    # logged missed, it is not shown answered whatever it writes
    conn = listed(phone(("call:1", "missed", None)), answered=["call:1"], open=[])
    assert absent(conn).outcome is OPEN


def test_a_call_written_with_two_lengths_above_none_connected():
    """The count check reads it as the absence check does: it was answered, whichever is right."""
    conn = phone(("call:1", "incoming", 60), ("call:2", "incoming", None))
    conn.execute("UPDATE calls SET ts_utc = '2026-04-06T12:00:00Z' WHERE id = 'call:2'")
    assert at_least_two(conn).outcome is OPEN
    r = at_least_two(listed(conn, answered=["call:2"], open=[]))
    assert r.outcome is PASS, r.detail
    conn.execute("UPDATE calls SET direction = 'missed' WHERE id = 'call:2'")
    assert at_least_two(conn).outcome is OPEN
    r = at_least_two(listed(conn, answered=[], open=["call:2"]))
    assert r.outcome is OPEN
    assert "1 counted call writes two different lengths and may not have connected" in r.detail
    assert "no length" not in r.detail


@pytest.mark.parametrize(("op", "n"), [("eq", 1), ("eq", 2), ("le", 1), ("le", 0), ("ge", 1)])
def test_one_call_of_two_lengths_counts_as_one_of_a_plain_length(op, n):
    plain = counted(phone(("call:1", "incoming", 75)), op, n)
    two = counted(listed(phone(("call:1", "incoming", None)), answered=["call:1"], open=[]), op, n)
    assert (two.outcome, two.detail) == (plain.outcome, plain.detail)


def test_a_call_whose_two_lengths_disagree_on_an_answer_says_so():
    r = absent(listed(phone(("call:1", "incoming", None)), answered=[], open=["call:1"]))
    assert r.outcome is OPEN and r.record_ids == ("call:1",)
    assert "call:1 writes two different lengths, so whether it was answered is open" in r.detail


ASKED = dict(person_ids=[A, B], device_ids=["dev:p1"], window=APRIL, channels=["call"])
ANSWERED_CALL = (1, 86400)  # the range the filler gives "answered"


def of_two(direction="incoming", kind="answered"):
    lengths = {"answered": [], "open": [], kind: ["call:1"]}
    return listed(phone(("call:1", direction, None)), **lengths)


def by_b(conn, **length):
    """The caller check: person B placed the call."""
    return check(conn, "caller", sent_by=[B], **{**ASKED, "person_ids": [B, A]}, **length)


@pytest.mark.parametrize("kind", ["answered", "open"])
@pytest.mark.parametrize("span", [(60, 90), (300, 400), (2, 86400), (1, 59)])
def test_a_claim_about_the_length_of_a_call_of_two_lengths_stays_open(kind, span):
    """Answered is all that two lengths above 0 agree on: neither settles how long it was."""
    assert check(phone(("call:1", "incoming", 75)), "record_time", duration_s=(60, 90),
                 **ASKED).outcome is PASS  # fmt: skip
    conn = of_two(kind=kind)
    for r in (check(conn, "record_time", duration_s=span, **ASKED), by_b(conn, duration_s=span)):
        assert r.outcome is OPEN and r.record_ids == ("call:1",)
        assert "two different lengths" in r.detail and "None found" not in r.detail


@pytest.mark.parametrize("direction", ["incoming", "outgoing", "missed", "unknown"])
def test_a_claim_that_a_call_was_answered_reads_two_lengths_as_one(direction):
    """As a call of one length above 0, in the time check and the caller check."""
    plain = phone(("call:1", direction, 75))
    for ask in (
        lambda c: check(c, "record_time", duration_s=ANSWERED_CALL, **ASKED),
        lambda c: by_b(c, duration_s=ANSWERED_CALL),
    ):
        was, now = ask(plain), ask(of_two(direction))
        assert (now.outcome, now.record_ids) == (was.outcome, was.record_ids)
        assert now.detail == was.detail.replace("75 s", "two different lengths")
        assert " None s" not in now.detail
        if direction == "incoming":
            assert now.outcome is PASS


def test_one_length_of_0_leaves_a_claim_that_the_call_was_answered_open():
    conn = of_two(kind="open")
    for r in (check(conn, "record_time", duration_s=ANSWERED_CALL, **ASKED),
              by_b(conn, duration_s=ANSWERED_CALL)):  # fmt: skip
        assert r.outcome is OPEN and "two different lengths" in r.detail


def test_a_call_of_two_lengths_beside_one_that_fits_leaves_the_fitting_one_to_decide():
    plain, two = ("call:2", "incoming", 75), ("call:1", "incoming", None)
    alone = check(phone(plain), "record_time", duration_s=(60, 90), **ASKED)
    for kind in ("answered", "open"):
        conn = listed(phone(two, plain), **{"answered": [], "open": [], kind: ["call:1"]})
        r = check(conn, "record_time", duration_s=(60, 90), **ASKED)
        assert (r.outcome, r.record_ids, r.detail) == (PASS, ("call:2",), alone.detail)


def test_a_call_of_two_lengths_in_the_window_is_named_beside_a_fitting_one_outside_it():
    conn = phone(("call:1", "incoming", None), ("call:2", "incoming", 75))
    conn.execute("UPDATE calls SET ts_utc = '2026-06-05T12:00:00Z' WHERE id = 'call:2'")
    for kind in ("answered", "open"):
        listed(conn, **{"answered": [], "open": [], kind: ["call:1"]})
        r = check(conn, "record_time", duration_s=(60, 90), **ASKED)
        assert r.outcome is OPEN and set(r.record_ids) == {"call:1", "call:2"}
        assert r.detail.count("Writes two different lengths in one record") == 1
        assert "Outside the window: call:2" in r.detail


def test_a_call_whose_side_is_left_empty_for_naming_several_says_so(tmp_path):
    """A group call stores no one on the side of several: no check may let it read as a record
    that names no one there."""
    conn = phone(("call:p1:1", "incoming", 75), ("call:p1:2", "incoming", 75))
    conn.execute("UPDATE calls SET from_account_id = NULL WHERE id = 'call:p1:1'")
    conn.execute("UPDATE calls SET ts_utc = '2026-06-05T12:00:00Z' WHERE id = 'call:p1:2'")
    said = (
        "More than one caller or callee is, or may be, named, so no one is stored on that side:"
        " call:p1:1. "
    )
    asks = (
        lambda: absent(conn),
        lambda: absent(conn, "call"),
        lambda: counted(conn, "ge", 1),
        lambda: by_b(conn),
        lambda: check(conn, "record_time", **ASKED),
    )
    before = [ask() for ask in asks]
    assert not any("More than one caller" in r.detail for r in before)
    listing(conn, calls_naming_several_on_a_side=["call:p1:1"])
    after = [ask() for ask in asks]
    for was, now in zip(before, after, strict=True):
        assert "call:p1:1" in was.detail
        assert now.detail.startswith(was.detail) and said in now.detail[len(was.detail) :]
        assert (now.outcome, now.record_ids) == (was.outcome, was.record_ids)
    # the tracer reads the line against the import's list
    on_disk(conn, tmp_path / "case.db")
    s = Statements(tmp_path / "case.db")
    for r in after:
        s.check("C1 x", r.detail, r.searched, list(r.record_ids))
    assert s.bad == [] and s.read["calls that name several people on one side"] == len(after)
    s.check("C1 x", said.replace("p1:1", "p1:2"), "", [])
    assert len(s.bad) == 1
    s.close()


def test_the_tracer_reads_the_counts_of_calls_with_no_length_and_of_two(tmp_path):
    """Its own reading of the count check's lines, against the case the check read."""
    conn = phone(*((f"call:p1:{k}", "incoming", None) for k in range(1, 5)))
    for k in range(2, 5):
        conn.execute("UPDATE calls SET ts_utc = ? WHERE id = ?",
                     (f"2026-04-0{k + 4}T12:00:00Z", f"call:p1:{k}"))  # fmt: skip
    listed(conn, answered=["call:p1:1"], open=["call:p1:2"])
    r = counted(conn, "ge", 4)
    said = ("1 counted call writes two different lengths and may not have connected",
            "2 counted calls have no length or a zero length")  # fmt: skip
    assert r.outcome is OPEN and all(x in r.detail for x in said), r.detail
    on_disk(conn, tmp_path / "case.db")
    for detail, wrong in (
        (r.detail, 0),
        (r.detail.replace(said[0], said[0].replace("1", "2", 1)), 1),
        (r.detail.replace(said[1], said[1].replace("2", "4", 1)), 1),
    ):
        s = Statements(tmp_path / "case.db")
        s.check("C1 x", detail, r.searched, list(r.record_ids))
        assert len(s.bad) == wrong, s.bad
        s.close()
