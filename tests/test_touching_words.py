"""The words that touch a date or a call length in a claim (filler 35).

Two days are one range only where the claim writes one, and a date, a month or a length is read
only when the words beside it are on a short list that leaves it as it is. The faults were found
by a second reader on synthetic case01: "On March 17 and March 24, 2026, PETROV and REYES
exchanged 4 WhatsApp messages" is true (2 and 2), and was read as the eight days from one to the
other, counted 5 and said Contradicted.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest

from core.audit.assumption_filler import Reject, check_window, duration_range
from core.audit.rules import decide_verdict
from core.contracts import Claim, ClaimStatus, ClaimType, Verdict
from core.pipeline import load_stipulations
from tests.test_fill_counts import CHECKS, P, W, _case, build

TESTED = ("message_count", "record_time", "no_contact")


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    c = _case(tmp_path_factory, owners=True)
    yield c
    c.close()


def _read(lead: str, rest: str = "", *, words: str = "", first: int, last: int, t: str) -> bool:
    text = f"{lead}{rest}, PETROV and REYES exchanged 4 messages."
    start, end = datetime(2026, 3, first), datetime(2026, 3, last + 1)
    try:
        check_window(start, end, words or lead, text, "", t)
    except Reject:
        return False
    return True


def _verdict(conn: sqlite3.Connection, text: str, prop: dict, kind: ClaimType) -> Verdict | None:
    made, _ = build(conn, text, [prop], kind)
    if not made:
        return None
    results = [CHECKS[n].run(a, conn) for a in made for n in CHECKS if n in ("count", "absence")]
    results = [
        r for r in results if r.assumption_id in {a.id for a in made if a.template_id != "event"}
    ]
    claim = Claim(
        id="X1", paragraph_id="para:5", text=text, claim_type=kind, status=ClaimStatus.ACCEPTED
    )
    return decide_verdict(claim, made, [], results, load_stipulations(conn), "run").verdict


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize(
    "lead",
    [
        "On March 17 and March 24, 2026",
        "On March 17 and 24, 2026",
        "On March 17, 2026 and on March 24, 2026",
        "On March 17, 2026 and March 24, 2026",
        "On March 17 & 24, 2026",
    ],
)
def test_a_true_count_on_two_days_is_never_contradicted_by_the_days_between(conn, lead):
    prop = P(
        "message_count",
        people=["PETROV", "REYES"],
        phones=["dev:item1"],
        channels=["WhatsApp"],
        count={"value": 4},
        window=W(lead, "2026-03-17T00:00", "2026-03-25T00:00"),
    )
    text = f"{lead}, PETROV and REYES exchanged 4 WhatsApp messages on dev:item1."
    assert _verdict(conn, text, prop, ClaimType.COUNT) is None
    # the same count over the range the claim does write is still tested
    ranged = text.replace(lead, "Between March 17 and March 24, 2026")
    prop["window"]["as_written"] = "Between March 17 and March 24, 2026"
    assert _verdict(conn, ranged, prop, ClaimType.COUNT) is Verdict.CONTRADICTED


@pytest.mark.parametrize("t", TESTED)
@pytest.mark.parametrize(
    "lead",
    [
        "On March 18 and March 22, 2026",
        "On March 18, 2026 and on March 22, 2026",
        "On March 18, 2026, and also March 22, 2026",
        "On March 18 and then on March 22, 2026",
        "On March 18, 20 and 22, 2026",
        "On March 18, March 20 and March 22, 2026",
        "On either March 18 or March 22, 2026",
        "On 3/18/2026 and 3/22/2026",
        "Wednesday, March 18, and Sunday, March 22, 2026",
        "Every day between March 18 and March 22, 2026",
        "On weekdays between March 18 and March 22, 2026",
        "On Saturdays from March 18 to March 22, 2026",
        "Except from March 18 to March 22, 2026",
        "Not between March 18 and March 22, 2026",
        "Around March 18 to March 22, 2026",
        "Within a day of March 18 to March 22, 2026",
    ],
)
def test_two_days_are_one_range_only_where_the_claim_writes_one(lead, t):
    assert not _read(lead, first=18, last=22, t=t)


@pytest.mark.parametrize("t", TESTED)
@pytest.mark.parametrize(
    "lead",
    [
        "Between March 18 and March 22, 2026",
        "Between March 18, 2026 and March 22, 2026",
        "Between Wednesday, March 18, and Sunday, March 22, 2026",
        "From March 18 to March 22, 2026",
        "From March 18 through 22, 2026",
        "Beginning on March 18, 2026 and ending on March 22, 2026",
        "March 18-22, 2026",
        "Between 3/18/2026 and 3/22/2026",
    ],
)
def test_a_range_the_claim_writes_is_read(lead, t):
    assert _read(lead, first=18, last=22, t=t)


def test_days_in_a_row_are_one_range_for_a_count_only():
    lead = "On March 18 and 19, 2026"
    assert _read(lead, first=18, last=19, t="message_count")
    # one call on the 18th is not a call on the 18th and the 19th
    assert not _read(lead, first=18, last=19, t="record_time")
    assert not _read("On both March 18 and 19, 2026", first=18, last=19, t="message_count")


@pytest.mark.parametrize("t", TESTED)
@pytest.mark.parametrize(
    "lead",
    [
        "every day but",
        "except on",
        "on any day except",
        "on any day other than",
        "apart from",
        "aside from",
        "not only on",
        "not on",
        "the week of",
        "in the week of",
        "within a week of",
        "within days of",
        "in the days around",
        "around",
        "on or about",
        "on or around",
        "circa",
        "near",
        "approximately",
        "the weekend of",
        "in the month of",
        "the week ending",
        "the week including",
        "three days either side of",
        "following",
        "in the wake of",
        "on the eve of",
        "through",
        "on or before",
        "no later than",
        "by",
        "as recently as",
        "on dates including",
    ],
)
def test_words_that_make_a_date_another_day_or_more_days_are_refused(lead, t):
    whole = f"{lead[0].upper()}{lead[1:]} March 18, 2026"
    assert not _read(whole, first=18, last=18, t=t)
    # and where the model copies the date alone
    assert not _read(whole, words="March 18, 2026", first=18, last=18, t=t)


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("t", TESTED)
@pytest.mark.parametrize(
    "rest",
    [
        " or so",
        " or thereabouts",
        " give or take",
        " (give or take a day)",
        ", more or less",
        " and the days after",
        " and the following day",
        " and the next two days",
        " and afterwards",
        " onward",
        " week",
        " weekend",
        " at the latest",
        " at the earliest",
        " or a day later",
        ", or the day after",
        ", and every day since",
        " to the present",
        " through the end of the month",
        " until his arrest",
        " or sooner",
        ", among other days",
        " and several other days",
        " or the 22nd",
        " & 22",
        " (approximately)",
        " plus or minus one day",
        # neighbours of "moments later" and "two days after the raid"
        ", two days later",
        ", later that week",
        ", for two days after the raid",
        ", a two day trip",
        ", and for two days after the raid",
        ", two days after",
    ],
)
def test_words_after_a_date_that_widen_it_are_refused(rest, t):
    assert not _read("On March 18, 2026", rest, first=18, last=18, t=t)


@pytest.mark.parametrize("t", TESTED)
@pytest.mark.parametrize(
    "text",
    [
        "On March 18, 2026, PETROV called REYES.",
        "On Wednesday, March 18, 2026, the SECOND PHONE logged three calls.",
        "On March 18, 2026, 14 WhatsApp messages passed between them.",
        "On March 18, 2026 PETROV called REYES.",
        "PETROV called REYES on March 18, 2026 and left a voicemail.",
        "The call of March 18, 2026 was answered.",
        "PETROV's March 18, 2026 call to REYES was answered.",
        'PETROV wrote to REYES on March 18, 2026, "on my way", from the TARGET PHONE.',
        "On March 18, 2026 (UTC), PETROV called REYES.",
        "PETROV called REYES on March 18, 2026, local time.",
        "PETROV placed a call on March 18, 2026 to phone number (919) 555-0144.",
        "On March 18, 2026, later that evening, PETROV called REYES.",
        "On March 18, 2026, two days after the raid, PETROV called REYES.",
        "On March 18, 2026, the day after the raid, PETROV called REYES.",
        "PETROV and REYES had no contact at all on March 18, 2026.",
    ],
)
def test_a_plain_date_is_still_read(text, t):
    check_window(datetime(2026, 3, 18), datetime(2026, 3, 19), "March 18, 2026", text, "", t)


# own_date.py and own_length.py leave these unread since filler 38; these words alone do not
@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("t", TESTED)
@pytest.mark.parametrize(
    "text",
    [
        "Calls between PETROV and REYES (March 18, 2026).",
        "On March 18, 2026, moments later, PETROV called REYES.",
        "On March 18, 2026, less than a minute later, PETROV called REYES.",
        "Records show March 18, 2026 for the call from PETROV to REYES.",
    ],
)
def test_the_words_beside_these_dates_are_plain(text, t):
    check_window(datetime(2026, 3, 18), datetime(2026, 3, 19), "March 18, 2026", text, "", t)


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize(
    "text", ["A call (two minutes) to REYES.", "The call ended after two minutes."]
)
def test_the_words_beside_these_lengths_are_plain(text):
    assert duration_range("two minutes", text) == (120, 179)


@pytest.mark.parametrize("t", TESTED)
@pytest.mark.parametrize(
    "text",
    [
        "The records do not show March 18, 2026 as a day PETROV called REYES.",
        "PETROV and REYES spoke of a meeting for March 18, 2026.",
        "PETROV and REYES spoke until March 18, 2026.",
        "PETROV called REYES on or about March 18, 2026.",
        "PETROV called REYES on all days but on March 18, 2026.",
        "PETROV and REYES had contact on all but March 18, 2026.",
        "PETROV called REYES on March 18, 2026 and the day after the raid.",
    ],
)
def test_a_date_that_is_not_the_acts_own_day_is_refused(text, t):
    with pytest.raises(Reject):
        check_window(datetime(2026, 3, 18), datetime(2026, 3, 19), "March 18, 2026", text, "", t)


@pytest.mark.parametrize("word", ["until", "through"])
def test_a_range_with_an_open_words_end_is_read_whole(word):
    words = f"from March 10, 2026 {word} March 12, 2026"
    text = f"There was no contact between PETROV and REYES {words}."
    check_window(datetime(2026, 3, 10), datetime(2026, 3, 13), words, text, "", "no_contact")


@pytest.mark.parametrize(
    ("lead", "read"),
    [
        ("In", True),
        ("Throughout", True),
        ("In the month of", True),
        ("Except in", False),
        ("In every month but", False),
        ("Around", False),
        ("In late", False),
        ("In the first week of", False),
        ("On weekends in", False),
        ("Every Friday in", False),
    ],
)
def test_a_month_is_held_to_the_words_beside_it_too(lead, read):
    text = f"{lead} April 2026, PETROV and REYES had no contact."
    window = datetime(2026, 4, 1), datetime(2026, 5, 1)
    if read:
        check_window(*window, "April 2026", text, "", "no_contact")
        return
    with pytest.raises(Reject):
        check_window(*window, "April 2026", text, "", "no_contact")


@pytest.mark.parametrize(
    "lead",
    [
        "fewer than",
        "north of",
        "south of",
        "upwards of about",
        "as long as",
        "as much as",
        "as little as",
        "only",
        "merely",
        "circa",
        "c.",
        "~",
        ">",
        "<",
        "double",
        "twice",
        "half of",
        "every",
        "each of",
        "a total of",
        "a combined",
        "an average of",
        "a maximum of",
        "a minimum of",
        "max",
        "three calls of",
        "together lasting",
        "totaling",
        "the better part of",
        "most of",
        "part of",
        "the first",
        "the last",
        "another",
        "an additional",
        "the remaining",
        "on the order of",
        "in the region of",
        "approx.",
        "est.",
        "an estimated",
        "more or less",
        "one to",
        "from one to",
        "either one or",
        "a further",
        "under a",
        "less than a",
        "half a",
        "not exactly",
        "not a full",
        "under a full",
        "no more than exactly",
        "ten times exactly",
    ],
)
def test_words_before_a_length_that_code_does_not_read_are_refused(lead):
    with pytest.raises(Reject):
        duration_range(
            "two minutes", f"PETROV called REYES and the call lasted {lead} two minutes."
        )


@pytest.mark.parametrize(
    "rest",
    [
        " at most",
        " at least",
        " at the most",
        " at the outside",
        " tops",
        " max",
        " maximum",
        " minimum",
        " give or take",
        " roughly",
        " approximately",
        ", approximately",
        ", more or less",
        " (maximum)",
        " and change",
        " and a bit",
        " and then some",
        " combined",
        " in total",
        " on average",
        " each",
        " apiece",
        " per side",
        " to three minutes",
        " or three minutes",
        " later",
        " if not more",
        " and counting",
        ", possibly three",
        ", maybe more",
        ", on average",
        " out of ten",
        " and a second or more",
        "; at most",
        " \u2014 at least",
        " \u2014 or more",
    ],
)
def test_words_after_a_length_that_code_does_not_read_are_refused(rest):
    with pytest.raises(Reject):
        duration_range("two minutes", f"PETROV called REYES and the call lasted two minutes{rest}.")


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize(
    "text",
    [
        "PETROV made a call of two minutes to REYES.",
        "PETROV had a two minutes call with REYES.",
        "The call lasted two minutes, and PETROV then left.",
        "PETROV and REYES spoke for two minutes and hung up.",
        "A call that lasted two minutes and ended at 9 p.m.",
        "The call lasted two minutes on March 18, 2026.",
        "Its duration was two minutes, according to the log.",
        "Both phones record the call, each two minutes long.",
        "The two minutes call at 9 p.m. was answered.",
        "The call lasted exactly two minutes.",
        "The call lasted a full two minutes.",
        "The call lasted two minutes in the evening of March 18, 2026.",
    ],
)
def test_a_plain_length_is_still_read(text):
    assert duration_range("two minutes", text) == (120, 179)


def test_a_gap_between_two_calls_is_no_length():
    with pytest.raises(Reject):
        duration_range("two minutes", "PETROV called REYES again after two minutes.")
