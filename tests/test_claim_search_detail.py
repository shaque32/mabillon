"""A check refuses only what it has read with certainty (core/audit/claim_answer.py and helpers):
right answers whose lengths, gaps, hours, quotes and reported words were once misread, each beside
the nearest one that is wrong and stays refused. All names and numbers are made up.
"""

from __future__ import annotations

import pytest

from core.audit import claim_search as cs
from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from tests.test_claim_search_checks import CHOSEN, part
from tests.test_claim_search_content import _phone


def _calls(text: str, why: str) -> None:
    """A claim in one part over a call of 100 seconds at 10:00 and one of 106 at 10:04."""
    p = _phone()
    a, b = p.call("03-14 10:00", 100), p.call("03-14 10:04", 106)
    got = p.refused(text, part(text, "shown", a, b))
    assert (why in got) if why else got == ""


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("The call at 10:04 a.m. ran six seconds longer.", ""),
        ("The call at 10:04 a.m. outlasted the one before by six seconds.", ""),
        ("The call at 10:04 a.m. ran 40 seconds longer.", "differ by"),
        ("QUILL called for 100 seconds at 10:00 and for 106 seconds some four minutes later.", ""),
        ("QUILL called at 10:00 a.m. for 106 seconds.", "is the call at"),
        ("The call at 10:04 a.m. was over in 46 seconds.", "46 seconds"),
    ],
)
def test_a_length_goes_with_its_own_call(text: str, why: str) -> None:
    _calls(text, why)


@pytest.mark.parametrize(
    ("said", "refused"),
    [
        ("lasted 1 minute and 38 seconds.", False),
        ("was over in 10 seconds.", False),
        ("lasted 100 seconds.", True),
        ("lasted under two minutes.", True),
    ],
)
def test_an_exact_length_differs_by_any_second(said: str, refused: bool) -> None:
    p = _phone()
    c, first = p.call("03-14 10:00", 100), "The call QUILL made at 10:00 a.m. on March 14, 2026"
    got = p.refused(f"{first} {said}", part(first, "shown", c), part(said, "differs", c))
    assert ("not differ" in got) is refused


def test_the_other_half_of_the_day_differs() -> None:
    p = _phone()
    c, first = p.call("03-14 08:16", 100), "QUILL called ADEYEMI on March 14, 2026"
    for said, refused in (("at 8:16 in the evening.", False), ("at 8:16 in the morning.", True)):
        got = p.refused(f"{first} {said}", part(first, "shown", c), part(said, "differs", c))
        assert bool(got) is refused, said


@pytest.mark.parametrize(
    ("day", "refused"), [("on March 6, 2026.", False), ("on March 4, 2026.", True)]
)
def test_a_code_marks_the_message_that_is_meant(day: str, refused: bool) -> None:
    p = _phone()
    m = p.message("03-04 10:00", "Your parcel code is 553-988")
    first = "ADEYEMI texted QUILL the parcel code 553988"
    cited = m, "553-988"
    got = p.refused(f"{first} {day}", part(first, "shown", cited), part(day, "differs", cited))
    assert bool(got) is refused


def test_a_message_that_nothing_marks_may_be_another() -> None:
    p = _phone()
    m = p.message("03-04 10:00", "ok see you there"), "ok see you there"
    first, day = "ADEYEMI texted QUILL", "on March 6, 2026."
    got = p.refused(f"{first} {day}", part(first, "shown", m), part(day, "differs", m))
    assert "stands on another day" in got


@pytest.mark.parametrize(
    ("claim", "ok"),
    [
        ('ADEYEMI wrote "heading out" at 10:00 a.m., and less than a minute later "bring it."', 1),
        ('ADEYEMI wrote "heading out" at 10:00 a.m., and two hours later "bring it."', 0),
        ("ADEYEMI wrote that the battery was at 45%, down from 92% about an hour earlier.", 1),
    ],
)
def test_a_gap_stands_between_any_two_that_it_may_mean(claim: str, ok: int) -> None:
    p = _phone()
    texts = ("heading out", "bring it", "its at 45% now. it was 92% about an hour ago")
    times = ("10:00:10", "10:00:40", "11:30:00")
    ids = [(p.message(f"03-04 {t}", x), x) for t, x in zip(times, texts, strict=True)]
    cited = ids[2:] if "battery" in claim else ids[:2]
    assert (p.refused(claim, part(claim, "shown", *cited)) == "") is bool(ok)


@pytest.mark.parametrize(
    ("parts", "text", "why"),
    [
        (("ADEYEMI asked QUILL", "whether he would", "split the cost."),
         "would you split the cost?", ""),
        (("ADEYEMI wrote", "and cautioned against sharing the code."), "dont share the code", ""),
        (("ADEYEMI told QUILL", "to share the code."), "dont share the code", "denies it"),
        (("ADEYEMI told QUILL that", "he split the cost."), "would you split the cost?", "asks"),
    ],
)  # fmt: skip
def test_a_report_is_read_with_the_part_before_it(parts: tuple, text: str, why: str) -> None:
    p = _phone()
    m = p.message("03-04 10:00", text), text
    got = p.refused(" ".join(parts), *(part(x, "shown", m) for x in parts))
    assert (why in got) if why else got == ""


@pytest.mark.parametrize(
    ("claim", "ok"),
    [
        ('ADEYEMI brought up "that drop in the barn" on March 4, 2026.', True),
        ('ADEYEMI wrote that "that drop in the barn" helped.', False),
        ('ADEYEMI wrote "the drop in the barn did."', False),
    ],
)
def test_a_bare_phrase_says_nothing_that_can_be_denied(claim: str, ok: bool) -> None:
    p = _phone()
    text = "i bet that drop in the barn didn't help"
    assert (
        p.refused(claim, part(claim, "shown", (p.message("03-04 10:00", text), text))) == ""
    ) is ok


def test_a_quote_beside_the_detail_on_the_very_day() -> None:
    p = _phone(fidelity=CHOSEN)
    m = p.message("03-04 10:00", "1.80. thurs late"), "1.80. thurs late"
    parts = ("On {}, ADEYEMI came back with", "1.85", 'and "thurs late."')
    for day, refused in (("March 4, 2026", False), ("some day", True)):
        said = [x.format(day) for x in parts]
        got = p.refused(" ".join(said), part(said[0], "shown", m), part(said[1], "differs", m),
                        part(said[2], "shown", m))  # fmt: skip
        assert ("only part of the message" in got) is refused


def test_a_quoted_message_at_a_time_in_another_zone() -> None:
    p = _phone()
    m = p.message("03-04 21:26", "not from me"), "not from me"
    for hour, ok in (("02:26", True), ("03:26", False)):
        claim = f'ADEYEMI answered "not from me" at {hour} UTC on March 5, 2026.'
        assert (p.refused(claim, part(claim, "shown", m)) == "") is ok


def test_a_reason_may_quote_from_the_middle_of_a_run() -> None:
    p = _phone()
    text = "TF 3079910Parcel:10 days left! Keep it"
    claim = "ADEYEMI sent QUILL a notice of ten days left."
    m = p.message("03-04 10:00", text)
    for quote, ok in (("Parcel:10 days left!", True), ("Parcel:12 days left!", False)):
        one = part(claim, "shown", (m, "10 days left")) | {"why": f'The text reads "{quote}".'}
        answer = ClaimAnswer.model_validate({"parts": [one]})
        got = cs.problems(AnswerCheck(p.conn), claim, answer, [])
        assert any("the reason quotes" in x for x in got) is not ok
