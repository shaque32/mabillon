"""An answer that calls every part shown has to hold together: a false claim cut in two, each piece
on a real record, is not borne out. Each rule with what it refuses and the right twin that passes.
Every name, number and text is made up."""

from __future__ import annotations

import pytest

from tests.test_claim_search_checks import Phone, part

ONE = "the sentence tells of one message or call"
SIDE = "on either side"
CODE = "+15555550188"


def _codes() -> tuple[Phone, str, str]:
    p = Phone()
    a = p.message("01-10 09:00", "your code is 585961", far=CODE)
    b = p.message("03-02 09:00", "your code is 204417", far=CODE)
    return p, a, b


@pytest.mark.parametrize("code", ["204417", "585961"])
@pytest.mark.parametrize("day", ["January 10, 2026", "March 2, 2026"])
def test_a_code_and_its_day_rest_on_one_text(code, day):
    p, a, b = _codes()
    on_day, with_code = (a if "Jan" in day else b), (a if code == "585961" else b)
    first, last = f"A text of {day} from 0188", f"gave the code {code}."
    why = p.refused(
        f"{first} {last}",
        part(first, "shown", (on_day, "your code is")),
        part(last, "shown", (with_code, code)),
    )
    assert (why == "") if on_day == with_code else (ONE in why), why


def test_a_sentence_of_two_messages_may_rest_on_two():
    p = Phone()
    a = p.message("03-04 10:00", "is the lamp ready?")
    b = p.message("03-04 10:05", "the lamp is ready", out=True)
    first, last = "NOOR asked if the lamp was ready,", "and QUILL answered that the lamp is ready."
    parts = part(first, "shown", (a, "is the lamp ready?")), part(last, "shown", (b, "is ready"))
    assert p.refused(f"{first} {last}", *parts) == ""
    # and so may two sentences
    first, last = "NOOR asked if the lamp was ready.", "QUILL wrote that the lamp is ready."
    parts = part(first, "shown", (a, "is the lamp ready?")), part(last, "shown", (b, "is ready"))
    assert p.refused(f"{first} {last}", *parts) == ""


def test_an_answer_that_leaves_a_part_open_does_not_call_the_claim_borne_out():
    p, a, b = _codes()
    first, last = "A text of January 10, 2026 from 0188", "gave the code 204417."
    for finding in ("open", "differs"):
        why = p.refused(
            f"{first} {last}",
            part(first, "shown", (a, "your code is")),
            part(last, finding, (a, "585961")),
        )
        assert ONE not in why


@pytest.mark.parametrize(("said", "right", "wrong"), [
    ("your code is 37576", "37576.", "37567."),
    ("the loads come to 22,140", "22,140.", "22,410."),
    ("it opens on June 15th", "15th.", "5th."),
])  # fmt: skip
def test_a_bare_number_is_judged_with_the_words_before_it(said, right, wrong):
    p = Phone()
    a = p.message("03-04 10:00", said)
    first = "NOOR wrote on March 4, 2026 that " + said.rsplit(" ", 1)[0].replace("your", "the")
    for number in (right, wrong):
        cited = (a, said)
        why = p.refused(
            f"{first} {number}", part(first, "shown", cited), part(number, "shown", cited)
        )
        assert (why == "") is (number == right), why


def test_whoever_a_part_names_beside_a_call_is_one_of_its_sides():
    p = Phone()
    p.person("ana", "Ana Birch")
    p.account("+15555550177", "Phone", tie="ana")
    noor, ana = p.call("03-04 10:00", 120), p.call("03-04 15:00", 120, far="+15555550177")
    first, last = "A call was placed on March 4, 2026,", "and Ana Birch was the other party."
    asked = part(first, "shown", noor), part(last, "shown", noor)
    assert SIDE in p.refused(f"{first} {last}", *asked)
    asked = part(first, "shown", ana), part(last, "shown", ana)
    assert SIDE not in p.refused(f"{first} {last}", *asked)


@pytest.mark.parametrize(("between", "reply", "right"), [
    ("", "yes ill pay", True),
    ("are you home?", "yes ill pay", False),  # it answers another question
    ("", "call me later", False),  # it answers none
])  # fmt: skip
def test_a_yes_stands_with_the_question_right_before_it(between, reply, right):
    p = Phone()
    asked = p.message("03-04 10:00", "70 for the lamp?", out=True)
    if between:
        p.message("03-04 10:01", between, out=True)
    said = p.message("03-04 10:02", reply)
    claim = "NOOR replied that the sum was 70."
    got = p.refused(claim, part(claim, "shown", (asked, "70 for the lamp?"), (said, reply)))
    assert (got == "") is right, got


def test_a_part_that_runs_over_two_sentences_is_judged_sentence_by_sentence():
    p = Phone()
    a, b = p.call("03-04 10:00", 120), p.call("03-06 15:00", 300)
    claim = "A call was placed on March 4, 2026. A call was placed on March {}, 2026."
    assert p.refused(claim.format(6), part(claim.format(6), "shown", a, b)) == ""
    assert p.refused(claim.format(5), part(claim.format(5), "shown", a, b))


@pytest.mark.parametrize(("first", "last"), [
    ("On January 10, 2026, 0188 texted the phone.", " The text gave the code {}."),
    ("On January 10, 2026, 0188 texted the phone.", " That text gave the code {}."),
    ("On January 10, 2026, 0188 texted the phone.", " It gave the code {}."),
    ("A text of January 10, 2026 from 0188, sent at 9:00 a.m. and received at 9:00 a.m.,",
     " gave the code {}."),
    ("A text of January 10, 2026 from 0188", " gave the code {}, which the phone received."),
    ("A text of January 10, 2026 from 0188", " gave the code {}, as the March 2, 2026 text did."),
])  # fmt: skip
def test_what_goes_on_about_one_text_rests_on_that_one(first: str, last: str):
    p, a, b = _codes()
    for code, cited in (("585961", a), ("204417", b)):
        rest = last.format(code)
        got = p.refused(
            first + rest,
            part(first, "shown", (a, "your code is 585961")),
            part(rest, "shown", (cited, f"your code is {code}")),
        )
        # neither code is of both days
        assert (got == "") is (cited == a and "March" not in last), got


_JANUARY = "A text of January 10, 2026 from 0188"


@pytest.mark.parametrize("told", [
    # words of time that move the text to no other day
    ", later kept by QUILL,| gave the code {}.",
    ", sent since the account opened,| gave the code {}.",
    "| gave the code {} (the code was sent again later).",
    "| gave the code {}, three days before the search.",
    ", which came weeks before the arrest,| gave the code {}.",
])  # fmt: skip
def test_a_text_of_a_named_day_is_that_days_whatever_else_says_when(told: str):
    p, a, b = _codes()
    for code, cited in (("585961", a), ("204417", b)):
        first, rest = (_JANUARY + told.format(code)).split("|")
        got = p.refused(first + rest, part(first, "shown", (a, "your code is 585961")),
                        part(rest, "shown", (cited, f"your code is {code}")))  # fmt: skip
        assert (got == "") is (cited == a), got


@pytest.mark.parametrize("beside", [
    ", the same code as on March 2, 2026.", ", like the March 2, 2026 text.",
    ", just like the text of March 2, 2026.", ", matching the March 2, 2026 text.",
    ", a code it repeated on March 2, 2026.", " like the March 2, 2026 text.",
    " (as on March 2, 2026).", ", then again on March 2, 2026.",
    ", unlike the text of March 2, 2026.",
])  # fmt: skip
def test_what_one_day_gave_is_not_shown_by_the_day_it_is_compared_with(beside: str):
    p, a, b = _codes()
    rest = f" gave the code 204417{beside}"
    assert p.refused(_JANUARY + rest, part(_JANUARY, "shown", (a, "your code is 585961")),
                     part(rest, "shown", (b, "your code is 204417")))  # fmt: skip


def test_two_days_told_of_with_the_same_code_are_shown_by_both():
    p = Phone()
    a, b = (p.message(f"{d} 09:00", "your code is 585961", far=CODE) for d in ("01-10", "03-02"))
    rest = " gave the code 585961, the same code as on March 2, 2026."
    q = "your code is 585961"
    parts = part(_JANUARY, "shown", (a, q)), part(rest, "shown", (a, q), (b, q))
    assert p.refused(_JANUARY + rest, *parts) == ""


@pytest.mark.parametrize("claim", [
    "On January 10, 2026 0188 texted the code 585961|, and on March 2, 2026 it texted the code"
    " 204417.",
    "0188 texted the code 585961 on January 10, 2026| and the code 204417 on March 2, 2026.",
])  # fmt: skip
def test_two_texts_of_two_days_each_rest_on_their_own(claim: str):
    p, a, b = _codes()
    first, rest = claim.split("|")
    assert p.refused(first + rest, part(first, "shown", (a, "your code is 585961")),
                     part(rest, "shown", (b, "your code is 204417"))) == ""  # fmt: skip


@pytest.mark.parametrize("claim", [
    "On January 10, 2026, 0188 texted the code 585961.| On March 2, 2026, it sent the same code.",
    "On January 10, 2026, 0188 texted a code.| On March 2, 2026, 0188 sent that code again.",
    "On January 10, 2026, 0188 texted a code.| On March 2, 2026, 0188 resent the code.",
    "0188 texted a code on January 10, 2026,| and texted the same code on March 2, 2026.",
    "On January 10, 2026, 0188 texted a code.| On March 2, 2026, 0188 texted an identical message.",
])  # fmt: skip
def test_the_same_code_is_one_that_both_texts_hold(claim: str):
    first, rest = claim.split("|")
    p, a, b = _codes()
    assert p.refused(first + rest, part(first, "shown", (a, "your code is 585961")),
                     part(rest, "shown", (b, "your code is 204417")))  # fmt: skip
    p, q = Phone(), "your code is 585961"
    a, b = (p.message(f"{d} 09:00", q, far=CODE) for d in ("01-10", "03-02"))
    assert p.refused(first + rest, part(first, "shown", (a, q)), part(rest, "shown", (b, q))) == ""


@pytest.mark.parametrize("told", [
    "A January 2026 text from 0188", "In January 2026, a text from 0188",
    "A text from 0188 in early January 2026", "The earlier text from 0188",
])  # fmt: skip
def test_a_text_dated_by_its_month_or_order_is_one_text(told: str):
    for rest in (" gave the code {}.", ". The code was {}.", ". It gave the code {}."):
        p, a, b = _codes()
        for code, cited in (("585961", a), ("204417", b)):
            last = rest.format(code)
            c = told + last
            got = p.refused(c, part(told, "shown", (a, "your code is 585961")),
                            part(last, "shown", (cited, f"your code is {code}")))  # fmt: skip
            assert (got == "") is (cited == a), c


def test_a_month_that_a_message_speaks_of_dates_no_message():
    p = Phone()
    a = p.message("03-02 09:00", "we do. june 7 and 12 are open", far=CODE)
    claim = "0188 wrote that dates were open in June."
    assert "another month" not in p.refused(claim, part(claim, "shown", (a, "june 7 and 12")))
