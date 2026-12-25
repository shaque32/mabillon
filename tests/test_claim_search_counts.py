"""What a part may rest on: a count is the different records that fit what is counted, a call's
end is what a log can say, a number or phone is the record's own, and a time told in a message or
the time between two records is not a record's hour or a call's length. Every name, number and
text is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_calls import without_untaken
from tests.test_claim_search_checks import NOOR, OTTO, VERA, Phone, part, used

DAY = {"after": "2026-03-04 00:00", "before": "2026-03-05 00:00"}


def _phone(**kw: str) -> Phone:
    p = Phone(**kw)
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    p.account(NOOR, tie="noor")
    p.account(OTTO, tie="otto")
    return p


def _says(p: Phone, claim: str, *ids: str, finding: str = "shown", **kw: object) -> str:
    """Why code refuses the claim as one part; messages are cited with their whole text."""
    texts = {i: p.conn.execute("SELECT body FROM messages WHERE id = ?", (i,)) for i in ids}
    cited = [(i, (rows.fetchone() or ("",))[0] or "") for i, rows in texts.items()]
    return p.refused(claim, part(claim, finding, *cited, **kw))


def _agrees(got: str, why: str) -> None:
    assert why in got if why else got == ""


# ---------------------------------------------------------------- counts


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("QUILL called ADEYEMI three times on March 4, 2026.", ""),
        ("QUILL called ADEYEMI five times on March 4, 2026.", "3 of the records it rests on"),
        ("QUILL called ADEYEMI two times on March 4, 2026.", "3 of the records it rests on"),
        ("ADEYEMI called QUILL four times on March 4, 2026.", "1 of the records it rests on"),
        ("There were five calls on March 4, 2026.", ""),
        ("The log holds one incoming and four outgoing calls on March 4, 2026.", ""),
        (
            "The log holds two incoming and three outgoing calls on March 4, 2026.",
            "'three outgoing",
        ),
        ("QUILL called ADEYEMI three times and LIND once on March 4, 2026.", ""),
        ("QUILL placed three calls to ADEYEMI and two to LIND on March 4, 2026.", "two to LIND"),
    ],
)
def test_a_count_is_of_the_records_that_fit_what_is_counted(claim: str, why: str):
    p = _phone()
    ids = [p.call(f"03-04 1{h}:00") for h in range(3)]
    ids += [p.call("03-04 15:00", way="incoming"), p.call("03-04 16:00", far=OTTO)]
    _agrees(_says(p, claim, *ids, searches=[used(p, "calls", **DAY)]), why)


def test_searches_that_overlap_are_not_added_up():
    p = _phone()
    ids = [p.call(f"03-04 1{h}:00") for h in range(3)]
    both = [used(p, "calls", **DAY), used(p, "calls", **{"with": NOOR})]
    assert _says(p, "QUILL called ADEYEMI three times.", *ids, searches=both) == ""
    got = _says(p, "QUILL called ADEYEMI six times.", *ids, searches=both)
    assert "3 of the records it rests on fit that" in got


def test_a_count_is_not_the_number_of_records_cited():
    p = _phone()
    ids = [p.call(f"03-04 1{h}:00") for h in range(4)]
    claim = "QUILL called ADEYEMI two times on March 4, 2026."
    assert "4 of the" in _says(p, claim, *ids[:2], searches=[used(p, "calls", **DAY)])
    assert "4 of the" in _says(p, claim, *ids[:2])  # the code counts them when no search is given


def test_a_blank_side_opens_a_count_that_names_a_person_and_no_other():
    p = _phone()
    ids = [p.call("03-04 10:00", way="incoming"), p.call("03-04 11:00", way="incoming", far=None)]
    s = [used(p, "calls", **DAY)]
    assert _says(p, "The log holds two incoming calls on March 4, 2026.", *ids, searches=s) == ""
    for who in ("ADEYEMI", "(646) 555-0122"):
        claim = f"The log holds two incoming calls from {who} on March 4, 2026."
        assert _says(p, claim, *ids, searches=s) != ""


# ---------------------------------------------------------------- how a call ended


@pytest.mark.parametrize(
    ("way", "seconds", "claim", "why"),
    [
        ("missed", None, "QUILL did not answer a call from ADEYEMI.", ""),
        ("missed", None, "A call from ADEYEMI to QUILL went unanswered.", ""),
        ("incoming", 60, "QUILL answered a call from ADEYEMI.", ""),
        ("outgoing", 60, "ADEYEMI answered a call from QUILL.", "only an incoming call"),
        ("incoming", 0, "QUILL answered a call from ADEYEMI.", "only an incoming call"),
        ("incoming", 60, "QUILL missed a call from ADEYEMI.", "marked as missed"),
        ("missed", None, "QUILL declined a call from ADEYEMI.", "no call record"),
        ("missed", None, "QUILL ignored a call from ADEYEMI.", "no call record"),
        ("incoming", 60, "ADEYEMI called QUILL and hung up.", "no call record holds 'hung'"),
        ("incoming", 60, "ADEYEMI called QUILL for advice.", "no call record holds 'advice'"),
        ("incoming", 60, "ADEYEMI left QUILL a voicemail.", "is said to be a voicemail"),
        ("incoming", 60, "ADEYEMI called QUILL by video.", "said to be a video one"),
        ("unknown", 60, "QUILL called ADEYEMI.", "every record it cites went the other way"),
    ],
)
def test_a_call_shows_only_what_a_log_holds(way: str, seconds: int | None, claim: str, why: str):
    p = _phone()
    _agrees(_says(p, claim, p.call("03-04 10:00", seconds, way=way)), why)


@pytest.mark.parametrize("word", ["called ADEYEMI back", "called ADEYEMI again"])
def test_a_second_call_needs_the_earlier_one_cited(word: str):
    p = _phone()
    first = p.call("03-04 10:00", way="incoming" if "back" in word else "outgoing")
    then = p.call("03-04 10:20")
    claim = f"QUILL {word} at 10:20 a.m. on March 4, 2026."
    assert "cite that one too" in _says(p, claim, then)
    assert _says(p, claim, first, then) == ""


def test_a_call_of_no_known_direction_with_a_blank_side_neither_shows_nor_differs():
    p = _phone()
    c = p.call("03-04 10:00", way="unknown", far=None)
    for finding in ("shown", "differs"):
        assert _says(p, "QUILL called ADEYEMI.", c, finding=finding) != ""


def test_an_hour_is_not_taken_for_a_length():
    p = _phone()
    claim = "QUILL called ADEYEMI at 1:00 p.m. on March 4, 2026."
    assert "minutes of 1:00 p.m." in _says(p, claim, p.call("03-04 14:00", 60))


def test_a_not_before_a_word_of_taking_a_call_speaks_of_a_missed_one():
    left = without_untaken("QUILL did not answer, and ADEYEMI picked up")
    assert "answer" not in left and "picked up" in left


# ---------------------------------------------------------------- which number, which phone


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("The number ending 0122 called QUILL.", ""),
        ("The number ending 0133 called QUILL.", "0133"),
        ("Both phones logged a call from ADEYEMI to QUILL.", "in the file of one phone"),
        ("ADEYEMI's call log lists a call from ADEYEMI to QUILL.", "in another phone's file"),
        ("QUILL's call log lists a call from ADEYEMI to QUILL.", ""),
    ],
)
def test_the_number_and_the_phone_named_are_the_records(claim: str, why: str):
    p = _phone()
    _agrees(_says(p, claim, p.call("03-04 10:00", way="incoming")), why)


# ---------------------------------------------------------------- told times and bounds


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("ADEYEMI told QUILL to bring the lamp on march 12 at 6am.", ""),
        ("On March 4, 2026, ADEYEMI told QUILL to bring the lamp on march 12.", ""),
        ("On March 12, 2026, ADEYEMI texted QUILL about the lamp.", "is dated March 12, 2026"),
        ("At 6:00 a.m. ADEYEMI texted QUILL about the lamp.", "6:00 a.m."),
    ],
)
def test_a_time_a_message_tells_is_not_its_own(claim: str, why: str):
    p = _phone()
    m = p.message("03-04 14:00", "bring the lamp march 12 at 6am")
    got = _says(p, claim, m)
    assert (why in got) if why else ("dated" not in got and "minutes of" not in got)


@pytest.mark.parametrize(
    ("bound", "fits"),
    [
        ("before March 5, 2026", True),
        ("before March 4, 2026", False),
        ("after March 3, 2026", True),
        ("after March 4, 2026", False),
        ("after 1:00 p.m. on March 4, 2026", True),
        ("after 3:00 p.m. on March 4, 2026", False),
        ("by 3:00 p.m. on March 4, 2026", True),
        ("by 1:00 p.m. on March 4, 2026", False),
    ],
)
def test_a_bound_is_compared_as_a_bound(bound: str, fits: bool):
    p = _phone()
    got = _says(p, f"QUILL called ADEYEMI {bound}.", p.call("03-04 14:00"))
    _agrees(got, "" if fits else "on that side of")


def test_a_search_of_the_claimed_day_does_not_excuse_a_record_of_another():
    p = _phone()
    p.call("03-04 14:00")
    other = p.call("03-05 14:00")
    s = [used(p, "calls", **DAY)]
    got = _says(p, "QUILL called ADEYEMI on March 4, 2026.", other, searches=s)
    assert "is dated March 4, 2026" in got


# ---------------------------------------------------------------- between two records, how long


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("ADEYEMI called QUILL, who called back within about four minutes.", ""),
        ("ADEYEMI called QUILL, who called back half an hour later.", "stand 'half an hour"),
    ],
)
def test_minutes_between_two_calls_are_no_call_length(claim: str, why: str):
    p = _phone()
    ids = [p.call("03-04 10:00", 20, way="incoming"), p.call("03-04 10:04", 45)]
    _agrees(_says(p, claim, *ids), why)


def test_a_gap_needs_both_records_cited():
    p = _phone()
    p.call("03-04 10:00", 20)
    then = p.call("03-04 15:00", 45)
    got = _says(p, "Five hours later QUILL called ADEYEMI.", then)
    assert "stands between two records: cite both" in got


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("No call between QUILL and ADEYEMI lasted longer than four minutes.", True),
        ("No call between QUILL and ADEYEMI lasted longer than two minutes.", False),
    ],
)
def test_none_longer_compares_with_the_longest_found(claim: str, right: bool):
    p = _phone()
    ids = [p.call("03-04 10:00", 60), p.call("03-04 11:00", 200)]
    s = [used(p, "calls", **{"with": NOOR})]
    assert (_says(p, claim, ids[0], ids[1], searches=s) == "") is right
    assert _says(p, claim, ids[0]) != ""  # no search says that there was no other


@pytest.mark.parametrize("hide", [{"with": NOOR}, {"max_seconds": "200"}])
def test_none_longer_on_a_phone_is_not_said_of_one_person_or_of_short_calls(hide: dict[str, str]):
    p = _phone()
    c = p.call("03-04 10:00", 60)
    p.call("03-04 11:00", 600, far=OTTO)
    s = [used(p, "calls", **DAY, **hide)]
    whole = "No call on QUILL's phone on March 4, 2026 lasted longer than four minutes."
    two = "No call between QUILL and ADEYEMI on March 4, 2026 lasted longer than four minutes."
    assert "no call it rests on lasted" in _says(p, whole, c, searches=s)
    assert _says(p, two, c, searches=s) == ""


def test_two_records_of_one_sentence_are_each_checked_at_their_own_time():
    p = _phone()
    c = p.call("03-04 23:50", 60)
    m = p.message("03-04 23:58", "bring the lamp", out=True)
    said = (
        "QUILL's call to ADEYEMI at 11:50 p.m. on March 4, 2026 was followed about {} minutes"
        ' later by a text to ADEYEMI reading "bring the lamp".'
    )
    assert _says(p, said.format("eight"), c, m) == ""
    assert "apart" in _says(p, said.format("twenty"), c, m)


# ---------------------------------------------------------------- differs and confirm


def test_a_time_differs_only_when_no_other_record_fits_it():
    p = _phone()
    p.call("03-04 14:00", 60)
    other = p.call("03-04 17:00", 60)
    at = "QUILL called ADEYEMI at {} on March 4, 2026."
    assert _says(p, at.format("2:00 p.m."), other, finding="differs") != ""


def test_a_length_differs_only_from_a_call_that_stores_one():
    p = _phone()
    claim = "QUILL's call to ADEYEMI at 2:00 p.m. on March 4, 2026 lasted five minutes."
    blank = p.call("03-04 14:00", None)
    assert _says(p, claim, blank, finding="differs") != ""
    q = _phone()
    assert _says(q, claim, q.call("03-04 14:00", 60), finding="differs") == ""


def test_an_account_tied_to_somebody_else_does_not_wait_to_be_confirmed():
    p = _phone()
    m = p.message("03-04 10:00", "bring the lamp")
    claim = "LIND texted QUILL on March 4, 2026."
    tie = {"account": NOOR, "person": "LIND", "because": "The account wrote."}
    got = _says(p, claim, m, finding="confirm", confirm=tie)
    assert "an expert tied" in got and "Noor Adeyemi" in got
    assert VERA not in got
