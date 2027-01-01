"""Two faults of the third blind run (core/audit/claim_counts.py, core/audit/claim_sentences.py).

A record with no usable time may belong to any period, so a count, a first or a longest over a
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
    assert "no usable time" not in RecordSearch(p.conn).run("calls", DAY).text
    gone = _undated(p, p.call("03-20 10:00", 66))
    said = RecordSearch(p.conn).run("calls", DAY).text
    assert "1 of the calls" in said and "no usable time" in said and gone in said
    assert "no usable time" not in RecordSearch(p.conn).run("messages", DAY).text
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
        assert ("no usable time" in got) is (with_undated and is_open), got
        if not with_undated:
            assert got == ""


def test_a_record_of_another_kind_or_app_leaves_the_count_alone():
    p = _phone()
    ids = _two_calls(p, "FaceTime")
    _undated(p, p.message("03-20 10:00", "hello there"))
    _undated(p, p.call("03-20 11:00", 66, app="Skype"))
    look = [used(p, "calls", **DAY)]
    claim = "Two FaceTime calls were made to NOOR on March 4, 2026."
    assert "no usable time" not in p.refused(claim, part(claim, "shown", *ids, searches=look))
    claim = "Two calls were made to NOOR on March 4, 2026."
    assert "no usable time" in p.refused(claim, part(claim, "shown", *ids, searches=look))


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
    assert "with no usable time" in p.refused(claim, part(claim, "shown", ids[1], searches=look))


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
    assert "no usable time" in p.refused(counted + longest, *parts)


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


@pytest.mark.parametrize("when", ["1970-01-01T00:00:00Z", "2087-03-04T15:00:00Z"])
def test_a_date_no_phone_can_have_written_is_no_time(when: str):
    """V-e's rule (core/usable_time.py): 1970, or a day after the import, places a record in no
    period. The record may be of any day, so a count of a searched period is open beside it."""
    claim = "QUILL called NOOR twice on March 4, 2026."
    p = _phone()
    ids = _two_calls(p)
    odd = p.call("03-20 10:00", 66)
    sent = p.message("03-20 10:00", "see you there")
    for table, rid in (("calls", odd), ("messages", sent)):
        p.conn.execute(f"UPDATE {table} SET ts_utc = ?, ts_raw = ? WHERE id = ?", (when, when, rid))
    search = RecordSearch(p.conn)
    around = {"after": when[:10], "before": when[:10]}
    for what, rid in (("calls", odd), ("messages", sent)):
        got = search.run(what, around)
        assert rid not in got.ids and "no usable time" in got.text
        assert rid in search.run(what, {}).ids  # still found, with the date as its file wrote it
        assert when[:4] in search.run(what, {}).text
    got = p.refused(claim, part(claim, "shown", *ids, searches=[used(p, "calls", **DAY)]))
    assert "no usable time" in got and odd in got


@pytest.mark.parametrize("stored", [None, "1970-01-01T00:00:00Z"])
@pytest.mark.parametrize("when", [
    "on March 4, 2026", "at 10:00 a.m.", "on Christmas Eve", "in the morning", "over the weekend",
    "in the fall of 2026", "before March 20, 2026", "the day before",
    "between March 2 and March 6, 2026", "At 10 PM", "at 10 A.M.", "AT TEN", "at ten o'clock",
    "at 1000 hours", "at 10:00 UTC", "On MARCH 4", "on march 4", "on MAR. 4", "on 4 MARCH",
    "in MARCH", "On SUNDAY", "on Sun.", "on the 4th", "on the fourth", "on CHRISTMAS EVE",
    "at thanksgiving", "on 3/4", "that NIGHT", "TODAY", "around ten",
])  # fmt: skip
def test_a_record_with_no_usable_time_says_nothing_of_when(when: str, stored: str | None):
    """Found at the join with main, 2026-12-31: no day or hour of the claim was compared with a
    record that holds none, so the date passed as shown."""
    claim = f"NOOR texted QUILL {when}, asking for $300."
    p = _phone()
    quote = "need 300 asap"
    a = p.message("03-04 10:00", quote)
    p.conn.execute("UPDATE messages SET ts_utc = ? WHERE id = ?", (stored, a))
    got = p.refused(claim, part(claim, "shown", (a, quote)))
    others = ("On MARCH 4", "TODAY", "on the 4th", "on 3/4")  # another check refuses these first
    assert got and ("no usable time" in got or when in others)
    who, what = "NOOR texted QUILL", "asking for $300."
    sides = part(who, "shown", (a, quote)), part(what, "shown", (a, quote))
    for finding, right in (("differs", False), ("shown", False), ("open", True)):
        cite = () if right else ((a, quote),)
        why = p.refused(claim, sides[0], part(f" {when},", finding, *cite), sides[1])
        assert (why == "") is right, (finding, why)


@pytest.mark.parametrize(("right", "wrong"), [
    ("on March 4", "on march 5"), ("at 10 P.M.", "at 11 P.M."), ("at ten", "at eleven"),
    ("at ten p.m.", "at ten a.m."), ("on the fourth", "on the fifth"), ("on the 4th", "on the 5th"),
    ("on Wed.", "on Sun."), ("in march", "in april"), ("in the evening", "on CHRISTMAS EVE"),
    ("at 10 p.m.", "at thanksgiving"), ("at half past ten", "at 10 PM Tokyo time"),
])  # fmt: skip
def test_a_time_in_words_or_capitals_is_held_to_a_record_that_has_one(right: str, wrong: str):
    p = _phone()
    half = "half past" in right
    a = p.message("03-04 22:30" if half else "03-04 22:00", "need 300 asap")
    for when, passes in ((right, True), (wrong, False)):
        claim = f"NOOR texted QUILL {when}, asking for $300."
        got = p.refused(claim, part(claim, "shown", (a, "need 300 asap")))
        assert (got == "") is passes, (claim, got)


def test_the_length_of_a_call_with_no_usable_time_is_still_shown():
    p = _phone()
    c = p.call("03-05 10:00", 300)
    p.conn.execute("UPDATE calls SET ts_utc = '1970-01-01T00:00:00Z' WHERE id = ?", (c,))
    claim = "QUILL's call with NOOR lasted 5 minutes."
    assert p.refused(claim, part(claim, "shown", c)) == ""
