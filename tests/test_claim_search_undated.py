"""Two faults of the third blind run (core/audit/claim_counts.py, core/audit/claim_sentences.py).

A record with no stored time may belong to any period, so a count, a first or a longest over a
period is open while one of that phone, kind and app is held. A sentence that states nothing a
record holds is not carried by the date and the quote of the sentence beside it. On the made-up
phone of tests/test_claim_search_checks.py.
"""

from __future__ import annotations

import pytest

from core.audit.record_search import RecordSearch
from tests.test_claim_search_checks import NOOR, Phone, part, used

DAY = {"after": "2026-03-04", "before": "2026-03-04"}


def _phone() -> Phone:
    p = Phone()
    p.person("noor", "Noor Hale")
    p.account(NOOR, tie="noor")
    p.account(NOOR, "Phone", tie="noor")
    return p


def _undated(p: Phone, rid: str) -> str:
    table = "calls" if rid.startswith("call:") else "messages"
    p.conn.execute(f"UPDATE {table} SET ts_utc = NULL WHERE id = ?", (rid,))
    return rid


def _two_calls(p: Phone, app: str = "Phone") -> list[str]:
    """Two calls on March 4, in a log that begins before that day and ends after it."""
    p.call("03-01 10:00", 30, app=app)
    p.call("03-28 10:00", 30, app=app)
    return [p.call("03-04 10:00", 60, app=app), p.call("03-04 11:00", 300, app=app)]


def test_a_search_over_a_period_says_how_many_records_have_no_time():
    p = _phone()
    _two_calls(p)
    assert "no stored time" not in RecordSearch(p.conn).run("calls", DAY).text
    gone = _undated(p, p.call("03-20 10:00", 66))
    said = RecordSearch(p.conn).run("calls", DAY).text
    assert "1 of the calls" in said and "no stored time" in said and gone in said
    assert "no stored time" not in RecordSearch(p.conn).run("messages", DAY).text
    assert "may belong to this period" not in RecordSearch(p.conn).run("calls", {}).text


@pytest.mark.parametrize(
    ("claim", "is_open"),
    [
        ("QUILL called NOOR twice on March 4, 2026.", True),
        ("QUILL called NOOR at least twice on March 4, 2026.", False),
        ("QUILL called NOOR on March 4, 2026.", False),
    ],
)
def test_a_count_of_a_day_is_open_while_a_call_has_no_time(claim: str, is_open: bool):
    for with_undated in (False, True):
        p = _phone()
        ids = _two_calls(p)
        if with_undated:
            _undated(p, p.call("03-20 10:00", 66))
        got = p.refused(claim, part(claim, "shown", *ids, searches=[used(p, "calls", **DAY)]))
        assert ("no stored time" in got) is (with_undated and is_open), got
        if not with_undated:
            assert got == ""


def test_a_record_of_another_kind_or_app_leaves_the_count_alone():
    p = _phone()
    ids = _two_calls(p, "FaceTime")
    _undated(p, p.message("03-20 10:00", "hello there"))
    _undated(p, p.call("03-20 11:00", 66, app="Skype"))
    look = [used(p, "calls", **DAY)]
    claim = "Two FaceTime calls were made to NOOR on March 4, 2026."
    assert "no stored time" not in p.refused(claim, part(claim, "shown", *ids, searches=look))
    claim = "Two calls were made to NOOR on March 4, 2026."
    assert "no stored time" in p.refused(claim, part(claim, "shown", *ids, searches=look))


@pytest.mark.parametrize("claim", ["The longest call on QUILL's phone{} was with NOOR.",
                                   "The last call from QUILL{} came on March 4."])  # fmt: skip
def test_an_end_of_a_period_is_open_while_a_call_has_no_time(claim: str):
    claim = claim.format(" between March 2, 2026 and March 6, 2026")
    week = {"app": "Phone", "after": "2026-03-02", "before": "2026-03-06"}
    p = _phone()
    ids = _two_calls(p)
    look = [used(p, "calls", **week)]
    assert p.refused(claim, part(claim, "shown", ids[1], searches=look)) == ""
    _undated(p, p.call("03-20 10:00", 66))
    look = [used(p, "calls", **week)]
    assert "with no time" in p.refused(claim, part(claim, "shown", ids[1], searches=look))


@pytest.mark.parametrize(
    "longest", [" the longest at 11:00 a.m.", " the last at 11:00 a.m.",
                " the longest lasting five minutes."])  # fmt: skip
def test_the_longest_of_the_calls_just_counted_is_open_too(longest: str):
    p = _phone()
    ids = _two_calls(p)
    counted = "QUILL called NOOR twice on March 4, 2026,"
    look = [used(p, "calls", **DAY)]
    parts = part(counted, "open", searches=look), part(longest, "shown", ids[1], searches=look)
    assert p.refused(counted + longest, *parts) == ""
    _undated(p, p.call("03-20 10:00", 66))
    look = [used(p, "calls", **DAY)]
    parts = part(counted, "open", searches=look), part(longest, "shown", ids[1], searches=look)
    assert "no stored time" in p.refused(counted + longest, *parts)


@pytest.mark.parametrize(
    ("beside", "alone"),
    [
        ("The records are damning.", True),
        ("SUBJECT-3 cannot be written out of this.", True),
        ("Exhibit 4 leaves no doubt.", True),
        ("QUILL called NOOR first.", False),
        ("The call was outgoing.", False),
        ("It lasted five minutes.", False),
    ],
)
def test_a_sentence_that_states_no_record_fact_needs_its_own_part(beside: str, alone: bool):
    p = _phone()
    c = p.call("03-04 11:00", 300)
    fact = "QUILL called NOOR at 11:00 a.m. on March 4, 2026."
    claim = f"{beside} {fact}"
    got = p.refused(claim, part(claim, "shown", c))
    assert ("it holds the sentence" in got) is alone, got
    if alone:
        assert p.refused(claim, part(beside, "open"), part(fact, "shown", c)) == ""


def test_a_sentence_cut_by_the_part_is_read_whole():
    p = _phone()
    c = p.call("03-04 11:00", 300)
    lead, rest = (
        "They still talked past midnight. As the log shows",
        ", QUILL called NOOR at 11:00 a.m.",
    )
    assert "it holds the sentence" not in p.refused(
        lead + rest, part(lead, "shown", c), part(rest, "shown", c)
    )
    remark, fact = "The records are", " damning. QUILL called NOOR at 11:00 a.m. on March 4, 2026."
    got = p.refused(remark + fact, part(remark, "open"), part(fact, "shown", c))
    assert "it holds the sentence 'The records are damning.'" in got


def test_the_end_of_a_sentence_is_not_a_title_a_clock_or_a_quote():
    p = _phone()
    m = p.message("03-04 11:00", "Stop. Go home. Now", out=True)
    for claim in (
        'At 11:00 a.m. Eastern on Mar. 4, 2026, QUILL wrote "Stop. Go home. Now" to Ms. Hale.',
        '68. On March 4, 2026, QUILL wrote "Stop. Go home. Now" to Noor Hale.',
    ):
        got = p.refused(claim, part(claim, "shown", (m, "Stop. Go home. Now")))
        assert "it holds the sentence" not in got, got
