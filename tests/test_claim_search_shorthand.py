"""Claims in a report's shorthand, a dispatcher's log or the spoken present: read as the words they
stand for, so a right answer passes and a wrong detail is still refused. Everything is made up."""

from __future__ import annotations

import pytest

from core.audit import claim_times
from core.audit.claim_answer import _spelled_out
from core.audit.claim_counts import number
from tests.test_claim_search_checks import NOOR, OTTO, Phone, part

ASKS, SAYS = "you got the lamp? need it friday", "yes, under the bench"


def _phone() -> Phone:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    for app in ("SMS", "Phone"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    return p


def test_shorthand_is_spelled_out_and_other_words_stay() -> None:
    assert _spelled_out("W/in 5 mins he left w/ Lind, rec'd abt 3 fr him") == (
        "Within 5 mins he left with Lind, received about 3 from him"
    )
    assert _spelled_out("R/O and Fr. Lind, and/or fr.lind@x.org") == (
        "R/O and Fr. Lind, and/or fr.lind@x.org"
    )


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("R/O observed a text fr Adeyemi to Quill, 03/04/26, 1000 hrs.", True),
        ("1000 hrs, 03/04/26, Adeyemi texts Quill, needs the lamp Friday.", True),
        ("03/04, 1000 hrs: Adeyemi to Quill by text re a lamp.", True),
        ("R/O observed a text fr Quill to Adeyemi, 03/04/26, 1000 hrs.", False),
        ("03/04, 1000 hrs: Quill to Adeyemi by text re a lamp.", False),
        ("Quill texts Adeyemi abt the lamp.", False),
        ("R/O observed a text fr Adeyemi to Quill, 03/04/26, 1100 hrs.", False),
        ("R/O observed a text fr Adeyemi to Quill, 03/05, 1000 hrs.", False),
    ],
)
def test_a_text_in_shorthand(claim: str, right: bool) -> None:
    p = _phone()
    m = p.message("03-04 10:00", ASKS)
    got = p.refused(claim, part(claim, "shown", (m, ASKS)))
    assert (not got) is right, got


@pytest.mark.parametrize(
    ("second", "right"),
    [
        ("Quill says it's under the bench w/in 5 mins.", True),
        ("Abt 4 mins later Quill says it's under the bench.", True),
        ("Abt 40 mins later Quill says it's under the bench.", False),
        ("Quill says it's under the bench w/in 2 mins.", False),
        ("Lind says it's under the bench w/in 5 mins.", False),
    ],
)
def test_an_answer_may_cite_what_an_earlier_part_told(second: str, right: bool) -> None:
    p = _phone()
    a, b = p.message("03-04 10:00", ASKS), p.message("03-04 10:04", SAYS, out=True)
    first = "Adeyemi asks Quill about the lamp on 03/04/26."
    parts = part(first, "shown", (a, ASKS)), part(second, "shown", (a, ASKS), (b, SAYS))
    assert (not (got := p.refused(f"{first} {second}", *parts))) is right, got


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("Call in fr Adeyemi, 03/04/26, 2010 hrs, Quill doesn't answer.", True),
        ("Adeyemi calls Quill, 03/04/26, 2010 hrs, Quill never picks up.", True),
        ("Adeyemi calls Quill, 03/04/26, 2010 hrs, Quill picks up.", False),
        ("Quill calls Adeyemi, 03/04/26, 2010 hrs, no answer.", False),
    ],
)
def test_a_missed_call_told_in_the_present(claim: str, right: bool) -> None:
    p = _phone()
    c = p.call("03-04 20:10", None, way="missed")
    assert (not (got := p.refused(claim, part(claim, "shown", c)))) is right, got


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("At 12:55 in the morning on March 4, 2026, Quill calls Adeyemi, 110 secs.", True),
        ("On March 4, 2026, Quill calls Adeyemi and it goes a hundred and ten seconds.", True),
        ("At 12:55 in the afternoon on March 4, 2026, Quill calls Adeyemi.", False),
        ("On March 4, 2026, Quill calls Adeyemi and it goes a hundred and fifty seconds.", False),
        ("On March 4, 2026, Quill calls Adeyemi, 95 secs.", False),
        ("On March 4, 2026, Quill calls Adeyemi, a hundred and seventy seconds.", False),
        ("On March 4, 2026, Quill calls Adeyemi and it goes two minutes, five seconds.", False),
    ],
)
def test_a_night_hour_and_a_number_over_a_hundred(claim: str, right: bool) -> None:
    p = _phone()
    c = p.call("03-04 00:55", 110)
    assert (not (got := p.refused(claim, part(claim, "shown", c)))) is right, got


def test_numbers_over_a_hundred_in_words() -> None:
    assert [number(x) for x in ("a hundred and ten", "two hundred twelve", "ninety-one")] == [
        110, 212, 91,
    ]  # fmt: skip


def test_money_sent_is_no_message_sent() -> None:
    p, text = _phone(), "Otto Lind sent you $40. Open the app to see it"
    p.account("77145", "SMS")
    m = p.message("03-04 10:00", text, far="77145")
    claim = "03/04/26, 1000 hrs, payment app text: Otto Lind sent $40."
    assert "no expert tied it" in p.refused(claim, part(claim, "shown", (m, text)))
    claim = "03/04/26, 1000 hrs, payment app text: $40 sent."
    assert not p.refused(claim, part(claim, "shown", (m, text)))
    claim = "03/04/26, 1000 hrs, Otto Lind sent a text about $40."
    assert p.refused(claim, part(claim, "shown", (m, text)))


def test_a_length_and_a_gap_in_short_units() -> None:
    said = "Within a min he calls that number, 110 secs."
    uses = {x.said: x.use for x in claim_times.amounts(said)}
    assert uses["a min"] != "length" and "110 secs" in uses


def test_first_beside_what_came_later_in_another_part_is_no_first_of_all() -> None:
    p = _phone()
    a, b = p.message("03-04 10:00", ASKS), p.message("03-04 10:02", SAYS, out=True)
    one, two = "Adeyemi first contacted Quill on March 4, 2026.", "Quill replied two minutes later."
    got = p.refused(
        f"{one} {two}", part(one, "shown", (a, ASKS)), part(two, "shown", (a, ASKS), (b, SAYS))
    )
    assert "first" in got
