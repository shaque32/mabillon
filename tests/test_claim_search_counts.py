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
    if claim.startswith("The log"):
        pass
    elif "LIND" not in claim:  # a record cited for a count is one of those counted
        ids = ids[3:4] if claim.startswith("ADEYEMI") else ids[:3]
    else:
        ids = [*ids[:3], ids[4]]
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
        ("incoming", 60, "ADEYEMI called QUILL and hung up.", "'hung up'"),
        ("incoming", 60, "ADEYEMI called QUILL for advice.", ""),
        ("incoming", 60, "ADEYEMI left QUILL a voicemail.", "is said to be a voicemail"),
        ("incoming", 60, "ADEYEMI called QUILL by video.", "said to be a video one"),
        ("unknown", 60, "QUILL called ADEYEMI.", "went the other way"),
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
        ("ADEYEMI's call log lists a call from ADEYEMI to QUILL.", "stands in the file of"),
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


def test_none_longer_compares_with_the_longest_found_and_reaches_over_the_file():
    p = _phone()
    c = p.call("03-04 10:00", 60)
    p.call("03-04 11:00", 600, far=OTTO)
    whole = "No call on QUILL's phone on March 4, 2026 lasted longer than four minutes."
    assert "no call it rests on lasted" in _says(p, whole, c, searches=[used(p, "calls", **DAY)])
    two = "No call between QUILL and ADEYEMI lasted longer than four minutes."
    assert "speaks for more" in _says(p, two, c, searches=[used(p, "calls", **{"with": NOOR})])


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


# ---------------------------------------------------------------- read for certain, or let go


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        # a person beside a word of keeping has no file for that; a phone or a log of hers would
        ("Two calls from ADEYEMI to QUILL were logged on March 4, 2026.", ""),
        ("Two calls from ADEYEMI to QUILL were logged on ADEYEMI's phone.", "in the file of"),
        ("ADEYEMI placed two calls to QUILL that show a length of one minute.", ""),
        # missed is said of the calls counted, or of some, or of none of them
        ("ADEYEMI and QUILL had three calls on March 4, 2026, the missed one included.", ""),
        ("ADEYEMI and QUILL had two calls on March 4, 2026, missed ones included.", "3 of"),
        ("There were three missed calls from ADEYEMI on March 4, 2026.", "1 of"),
        ("ADEYEMI called QUILL three times on March 4, 2026, and all were missed.", "missed"),
        # each of two shares by a way that names nobody
        ("Of the three calls with ADEYEMI on March 4, 2026, the handset took three and made"
         " none.", ""),
    ],
)  # fmt: skip
def test_a_word_beside_a_count_binds_only_where_it_is_said_of_it(claim: str, why: str):
    p = _phone()
    ids = [p.call(f"03-04 1{h}:00", way="incoming") for h in range(2)]
    if "Two calls" not in claim and "two calls to" not in claim:
        ids.append(p.call("03-04 15:00", 0, way="missed"))
    _agrees(_says(p, claim, *ids, searches=[used(p, "calls", **{"with": NOOR}, **DAY)]), why)


def test_two_more_are_two_beside_those_told_before():
    p = _phone()
    ids = [p.message(f"03-04 1{h}:00", f"lamp {h} is late") for h in range(4)]
    first = "Two texts from ADEYEMI came on March 4, 2026."
    for more in ("Two further notices followed.", "Two more texts followed.", "Two more followed."):
        parts = [
            part(w, "shown", *((ids[k], f"lamp {k} is late") for k in cited))
            for w, cited in ((first, (0, 1)), (more, (2, 3)))
        ]
        assert "Two" not in p.refused(f"{first} {more}", *parts).replace("Two texts", "")


@pytest.mark.parametrize(
    ("claim", "cited", "why"),
    [
        ("On March 4, 2026, ADEYEMI sent QUILL two messages in a row.", 2, ""),
        ("On March 4, 2026, ADEYEMI sent QUILL two messages mentioning a ladder.", 2, "hold 4 in"),
        ("On March 4, 2026, ADEYEMI sent QUILL four messages mentioning a ladder.", 4, ""),
        ("On March 4, 2026, ADEYEMI sent QUILL two messages about her ladder.", 2, ""),
        ("On March 4, 2026, ADEYEMI sent QUILL two messages.", 2, "4 of"),
        ("On March 4, 2026, ADEYEMI sent QUILL five messages in a row.", 4, "4 of"),
    ],
)
def test_words_that_keep_a_count_to_some_need_only_those(claim: str, cited: int, why: str):
    p = _phone()
    ids = [p.message(f"03-04 1{h}:00", f"ladder {h} is late") for h in range(4)]
    looked = [used(p, "messages", **{"with": NOOR}, **DAY)]
    _agrees(_says(p, claim, *ids[:cited], searches=looked), why)


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("On three consecutive mornings, March 4 to March 6, 2026, ADEYEMI called QUILL.", ""),
        ("On four consecutive mornings, March 4 to March 7, 2026, ADEYEMI called QUILL.", "3 of"),
        ("Beginning on March 4, 2026, ADEYEMI called QUILL three times.", ""),
    ],
)
def test_the_days_a_count_runs_over(claim: str, why: str):
    p = _phone()
    ids = [p.call(f"03-0{d} 10:00", way="incoming") for d in (4, 5, 6)]
    week = {"after": "2026-03-04", "before": "2026-03-07"}
    _agrees(_says(p, claim, *ids, searches=[used(p, "calls", **{"with": NOOR}, **week)]), why)


# ---------------------------------------------------------------- read only with certainty

ONE_DAY = {"after": "2026-03-04", "before": "2026-03-04"}


def _calls_of_two_days() -> tuple[Phone, list[str]]:
    p = _phone()
    p.message("03-01 09:00", "hello"), p.message("03-20 09:00", "hello")
    ids = [p.call(w, 0, way="missed") for w in ("03-04 09:00", "03-04 09:40", "03-05 22:00")]
    return p, ids


@pytest.mark.parametrize(
    ("claim", "cited", "right"),
    [
        ("ADEYEMI called QUILL twice on March 4 and 5, 2026.", 2, False),
        ("ADEYEMI called QUILL three times on March 4 and 5, 2026.", 3, True),
        ("ADEYEMI called QUILL twice on March 4, 2026.", 2, True),
    ],
)
def test_a_count_looks_past_a_search_that_ended_early(claim: str, cited: int, right: bool):
    p, ids = _calls_of_two_days()
    got = _says(p, claim, *ids[:cited], searches=[used(p, "calls", app="Phone", **ONE_DAY)])
    assert (got == "") is right, got


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("On March 4, 2026, ADEYEMI sent QUILL two texts mentioning a ladder.", "hold 3 in"),
        ("On March 4, 2026, ADEYEMI sent QUILL two of her texts mentioning a ladder.", ""),
        ("On March 4, 2026, ADEYEMI sent QUILL at least two texts mentioning a ladder.", ""),
    ],
)
def test_a_count_of_a_kind_finds_the_one_not_cited(claim: str, why: str):
    p = _phone()
    ids = [p.message(f"03-04 {h}:00", f"bring a ladder {n}") for n, h in ((1, 10), (2, 11))]
    p.message("03-04 15:00", "bring a ladder 3")
    got = _says(p, claim, *ids, searches=[used(p, "messages", app="SMS", **ONE_DAY)])
    assert why in got if why else got == "", got


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("ADEYEMI wrote again an hour and a quarter after her text of 10:00 a.m.", True),
        ("ADEYEMI wrote again an hour and three quarters after her text of 10:00 a.m.", False),
        ("ADEYEMI wrote again a little more than an hour after her text of 10:00 a.m.", True),
    ],
)
def test_a_gap_in_plain_words(claim: str, right: bool):
    p = _phone()
    later = "11:15" if "quarter" in claim else "11:06"
    a, b = p.message("03-04 10:00", "hello"), p.message(f"03-04 {later}", "still here")
    got = _says(p, claim, a, b)
    assert (got == "") is right, got


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("A call from ADEYEMI at two minutes before midnight on March 4, 2026.", True),
        ("A call from ADEYEMI at twenty minutes before midnight on March 4, 2026.", False),
    ],
)
def test_minutes_before_midnight_are_a_clock_time(claim: str, right: bool):
    p = _phone()
    got = _says(p, claim, p.call("03-04 23:58", 0, way="missed"))
    assert (got == "") is right, got


@pytest.mark.parametrize("words", ["Neither was picked up", "Both ended without a connection"])
@pytest.mark.parametrize(("seconds", "right"), [(0, True), (75, False)])
def test_two_calls_that_nobody_took(words: str, seconds: int, right: bool):
    p = _phone()
    way = "incoming" if seconds else "missed"
    ids = [p.call("03-04 09:00", 0, way="missed"), p.call("03-04 09:40", seconds, way=way)]
    claim = f"ADEYEMI called QUILL twice on March 4, 2026. {words}."
    got = _says(p, claim, *ids, searches=[used(p, "calls", app="Phone", **ONE_DAY)])
    assert (got == "") is right, got


@pytest.mark.parametrize(
    ("less", "right"), [("one second less", True), ("ninety seconds less", False)]
)
def test_a_call_some_seconds_shorter(less: str, right: bool):
    p = _phone()
    ids = [p.call("03-04 09:00", 80), p.call("03-04 09:40", 79)]
    got = _says(p, f"QUILL's 9:40 a.m. call to ADEYEMI lasted {less} than the 9:00 a.m. one.", *ids)
    assert (got == "") is right, got


@pytest.mark.parametrize(
    ("claim", "n", "right"),
    [
        ("Two texts came from ADEYEMI, one dated March 4, 2026 and the other March 6, 2026.", 2, 1),
        ("Two texts came from ADEYEMI, one dated March 4, 2026 and the other March 6, 2026.", 1, 0),
        ("Three texts came from ADEYEMI on March 4, 2026.", 1, 0),
    ],
)
def test_a_count_over_two_days_named_one_by_one(claim: str, n: int, right: int):
    p = _phone()
    ids = [p.message(f"03-0{d} 10:00", f"note {d}") for d in (4, 6)]
    got = _says(p, claim, *ids[:n])
    assert (got == "") is bool(right), got


@pytest.mark.parametrize(
    ("claim", "calls", "right"),
    [
        ("DFIR Two called ADEYEMI on March 4, 2026.", 1, True),
        ("DFIR Two placed two calls to ADEYEMI on March 4, 2026.", 2, True),
        ("DFIR Two placed two calls to ADEYEMI on March 4, 2026.", 3, False),
    ],
)
def test_a_number_in_somebodys_name_is_no_count(claim: str, calls: int, right: bool):
    p = _phone()
    p.person("vera", "DFIR Two")
    ids = [p.call(f"03-04 1{n}:00", 50) for n in range(calls)]
    got = _says(p, claim, *ids, searches=[used(p, "calls", app="Phone", **ONE_DAY)])
    assert (got == "") is right, got
