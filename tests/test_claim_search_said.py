"""What a claim reports in its own words, with no quotation marks, against the message it cites
(core/audit/claim_said.py), and the wordings around it that were read wrongly. Each check has a
claim it refuses and the nearest one it lets through. Every name and text is made up here."""

from __future__ import annotations

import pytest

from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from tests.test_claim_search_checks import OTTO, Phone, part
from tests.test_claim_search_grounds import _phone

A, B, C = "03-04 10:00", "03-04 10:05", "03-04 10:10"


def _said(claim: str, *texts: str, finding: str = "shown", p: Phone | None = None) -> str:
    """The answer to a claim in one part that cites every text: "q: ..." is what Quill sent, "l:"
    what Lind sent, any other what Adeyemi sent."""
    p, cited = p or _phone(), []
    for n, t in enumerate(texts):
        who, text = (t[0], t[3:]) if t[1:3] == ": " else ("n", t)
        far = {"far": OTTO} if who == "l" else {}
        cited.append((p.message(f"03-04 10:{n * 5:02}", text, out=who == "q", **far), text))
    return p.refused(claim, part(claim, finding, *cited))


@pytest.mark.parametrize(
    ("wrong", "right", "text"),
    [
        # numbers
        ("to go to room 4A", "to go to room 4B", "go to room 4B"),
        ("to come to unit 12", "to come to unit 14", "come to unit 14"),
        ("that one lamp was left", "that six lamps were left", "6 lamps left"),
        ("to hold all three lamps", "to hold two lamps", "hold 2 lamps"),
        ("that it would take three days", "that it would take five days", "it will take 5 days"),
        ("that four people were coming", "that two people were coming", "2 people are coming"),
        # names
        ("that Carla had the lamp", "that Marta had the lamp", "marta has the lamp"),
        ("to meet at Walmart", "to meet at Target", "meet at target"),
        ("that he paid through Zelle", "that he paid through Venmo", "he paid. on venmo"),
        # days, hours and halves
        ("to move it to Tuesday", "to move it to Monday", "push it to monday"),
        ("that she was away until Friday", "that she was away until Monday", "away till mon"),
        ("to come on Wednesday", "to come on Thursday", "come thursday"),  # sent on a Wednesday
        (
            "that the lamp was fixed",
            "that she did not think it was",
            "dont think the lamp is fixed",
        ),
        ("that the lease ended in June", "that the lease ended in July", "lease ends in july"),
        ("to come before noon", "to come after noon", "come after noon"),
        (
            "that she would come before work",
            "that she would come after work",
            "ill come after work",
        ),
        ("that she would pay the full amount", "that she would pay half", "ill pay half"),
        ("to come in the evening", "to come in the morning", "come in the morning"),
        # denied, asked, and who to whom
        ("that the lamp was fixed", "that the lamp was not fixed", "the lamp is not fixed"),
        ("that the lamp was not fixed", "that the lamp was fixed", "the lamp is fixed"),
        ("that QUILL owed her 40", "that she owed QUILL 40", "i owe you 40"),
        ("that she owed QUILL 40", "that QUILL owed her 40", "you owe me 40"),
    ],
)
def test_reported_words_are_compared_with_the_message(wrong: str, right: str, text: str):
    assert _said(f"ADEYEMI told QUILL {wrong}.", text)
    assert _said(f"ADEYEMI told QUILL {right}.", text) == ""


@pytest.mark.parametrize(
    ("told", "text"),
    [
        ("to hold all three lamps", "hold them all"),
        ("that it would take three days", "it takes 72 hours"),
        ("that Marta had the lamp", "she has the lamp"),
        ("that the lamp was in Alder Court", "lamp is at alder ct"),
        ("that she would come on Thursday", "ill come tomorrow"),  # sent on a Wednesday
        ("that she did not know and had lost the lamp", "i dont know  i lost the lamp"),
        ("that Teresa owed her 80", "teresa owes me 80 still hasnt paid"),
        ("to bring the lamp", "dont forget to bring the lamp"),
        ("to bring the lamp", "why dont you bring the lamp"),
        ("that the lamp was fixed", "the lamp is fixed, right?"),
        ("that she had no lamp", "im out of lamps"),
        ("that Marta was worried about the lamp", "Марта волнуется"),
        ("that she would come before work", "ill come after lunch before work"),
    ],
)
def test_other_words_for_the_same_are_left_as_they_were(told: str, text: str):
    assert _said(f"ADEYEMI told QUILL {told}.", text) == ""


def test_a_statement_is_not_shown_by_a_question():
    claim = "ADEYEMI told QUILL that the lamp was fixed."
    assert "only asks" in _said(claim, "is the lamp fixed?")
    assert _said("ADEYEMI asked QUILL if the lamp was fixed.", "is the lamp fixed?") == ""


def test_a_short_answer_says_yes_or_no():
    asked = "QUILL asked ADEYEMI if the lamp was fixed, and ADEYEMI replied that it was"
    assert "denies" in _said(f"{asked}.", "q: is the lamp fixed", "no")
    assert _said(f"{asked} not.", "q: is the lamp fixed", "no") == ""
    assert _said(f"{asked}.", "q: is the lamp fixed", "yes") == ""


def test_a_number_is_agreed_to_only_by_words_that_agree():
    claim = 'ADEYEMI asked QUILL, "can you do 400," and QUILL wrote that this was fine.'
    assert "agrees to none" in _said(claim, "can you do 400", "q: 425 final")
    assert _said(claim, "can you do 400", "q: ok 400 it is") == ""
    assert _said(claim, "can you do 400", "q: fine. ill bring 2 bags") == ""


def test_what_the_other_side_wrote_later_is_not_what_was_answered():
    claim = "ADEYEMI told QUILL that it was the walnut lamp."
    p = _phone()
    one, two = p.message(A, "the tall one"), p.message(B, "oh the walnut lamp", out=True)
    cited = [(one, "the tall one"), (two, "oh the walnut lamp")]
    parts = [part("ADEYEMI told QUILL that it was the walnut lamp.", "shown", *cited)]
    assert p.refused(claim, *parts)


def test_that_evening_is_an_hour_of_the_message():
    p = _phone()
    one, noon = p.message(A, "please"), p.message("03-04 12:45", "ok 100", out=True)
    late = p.message("03-04 19:45", "ok 100", out=True)
    claim = 'ADEYEMI wrote "please," and that evening QUILL wrote "ok 100."'
    head = part('ADEYEMI wrote "please,"', "shown", (one, "please"))
    tail = 'and that evening QUILL wrote "ok 100."'
    assert "of the evening" in p.refused(claim, head, part(tail, "shown", (noon, "ok 100")))
    assert p.refused(claim, head, part(tail, "shown", (late, "ok 100"))) == ""


@pytest.mark.parametrize(
    ("text", "other"),
    [
        ("hi its Jo on Veras phone", True),
        ("this is Marta, vera is driving", True),
        ("vera forgot her phone, its her sister", True),
        ("its me on my new phone", False),
        ("this is Vera from my new phone", False),
        ("its working on my phone", False),
        ("is it Marta on the phone", False),
    ],
)
def test_somebody_else_on_the_phone_leaves_the_writer_open(text: str, other: bool):
    p = _phone()
    p.message(A, text, out=True)
    late = p.message("03-06 10:00", "bring the lamp", out=True)
    mid = p.message(B, "call the shop", out=True)
    claim = 'QUILL texted ADEYEMI, "{}."'
    first, last = claim.format("call the shop"), claim.format("bring the lamp")
    assert bool(p.refused(first, part(first, "shown", (mid, "call the shop")))) == other
    assert p.refused(last, part(last, "shown", (late, "bring the lamp"))) == ""  # two days on


@pytest.mark.parametrize(
    ("quote", "text", "why"),
    [
        ("the lamp is ... fixed", "the lamp is not fixed", "denies or doubts"),
        ("the lamp is [now] fixed", "the lamp is not fixed", "denies or doubts"),
        ("the lamp is ... fixed", "the lamp is all fixed", ""),
        ("the lamp is [now] fixed", "the lamp is fixed", ""),
        ("[LIND] owes me 40", "she owes me 40", "names them"),
        ("[your lamp] is fixed", "it is fixed", ""),
        ("Lind [still] owes me 40", "Lind owes me 40", ""),
    ],
)
def test_a_mark_in_a_quote_hides_no_denial_and_no_name(quote: str, text: str, why: str):
    got = _said(f'ADEYEMI wrote to QUILL, "{quote}."', text)
    assert why in got if why else got == ""


@pytest.mark.parametrize(
    ("claim", "texts", "fits"),
    [
        ("ADEYEMI asked QUILL twice for the lamp.", ("can i get the lamp", "hello"), False),
        ("ADEYEMI asked QUILL twice for the lamp.", ("can i get the lamp", "lamp pls"), True),
        ("ADEYEMI asked QUILL twice for the lamp.", ("can i get the lamp", "need it"), True),
        ("ADEYEMI and LIND each wrote to QUILL that they were in.", ("im in", "l: cant"), False),
        ("ADEYEMI and LIND each wrote to QUILL that they were in.", ("im in", "l: me too"), True),
    ],
)
def test_what_is_said_of_each_fits_each(claim: str, texts: tuple[str, ...], fits: bool):
    assert (_said(claim, *texts) == "") == fits


@pytest.mark.parametrize(
    ("claim", "text", "so"),
    [
        ("ADEYEMI told QUILL that the price was 40.", "its 40", True),
        ("ADEYEMI told QUILL that the price was 45.", "its 40", False),
        ("ADEYEMI told QUILL that she would come on Friday.", "ill come friday", True),
        ("ADEYEMI told QUILL that she had paid the rent.", "ill pay the rent", False),
        ("ADEYEMI told QUILL that the lamp was fixed.", "is the lamp fixed?", False),
        ("ADEYEMI told QUILL that the lamp was fixed.", "the lamp isnt fixed", False),
        ("ADEYEMI told QUILL that she owed 40.", "u owe 40", False),
    ],
)
def test_reported_words_that_fit_do_not_differ(claim: str, text: str, so: bool):
    assert ("does not differ" in _said(claim, text, finding="differs")) == so


# ---------------------------------------------------------------- right answers once refused


def _group(p: Phone, text: str, title: str) -> tuple[str, str]:
    mid = p.message(A, text)
    p.conn.execute("UPDATE threads SET title = ?", (title,))
    third = p.account("+16465550144")
    p.conn.execute("INSERT INTO message_recipients VALUES (?, ?, NULL)", (mid, third))
    return mid, text


@pytest.mark.parametrize(
    ("claim", "title", "ok"),
    [
        ("ADEYEMI asked the Saturday Crew group who was in.", "Saturday Crew", True),
        ("In the Saturday Crew group, ADEYEMI asked who was in.", "Saturday Crew", True),
        ("A member of the Saturday Crew group asked who was in.", "Saturday Crew", True),
        ("A message in the Old Mill Lamp Fair group asked who was in.", "Old Mill Lamp Fair", True),
        ("ADEYEMI asked the Saturday Crew group who was in.", "Sunday Runners", False),
        ("ADEYEMI asked the Saturday Crew group who was in on Friday.", "Saturday Crew", False),
        ("LIND asked the Saturday Crew group who was in.", "Saturday Crew", False),
    ],
)
def test_the_title_of_the_cited_chat_is_nobody_and_no_day(claim: str, title: str, ok: bool):
    p = _phone()
    assert (p.refused(claim, part(claim, "shown", _group(p, "who is in", title))) == "") == ok


def test_a_day_proposed_is_the_one_the_message_names():
    assert _said("ADEYEMI proposed Thursday after 6.", "thursday after 6?") == ""
    assert _said("ADEYEMI proposed Friday after 6.", "thursday after 6?")


def test_the_next_day_on_a_phone_of_no_known_zone():
    claim = "ADEYEMI told QUILL that court was the next day, March {}."
    noon, night = "03-04 18:00", "03-04 05:00"  # UTC: one day in every US zone, and two
    for when, day, ok in ((noon, 5, True), (noon, 6, False), (night, 5, False)):
        p = _phone(zone=None)
        got = p.refused(claim.format(day), part(claim.format(day), "shown",
                        (p.message(when, "court is tomorrow"), "court is tomorrow")))  # fmt: skip
        assert (got == "") == ok


@pytest.mark.parametrize(
    ("claim", "texts", "ok"),
    [
        ('ADEYEMI, asked how much it was, wrote "$75."', ("q: how much was it", "$75"), True),
        ('When asked how much it was, ADEYEMI wrote "$75."', ("q: how much was it", "$75"), True),
        ('When asked how much it was, QUILL wrote "$75."', ("q: how much was it", "$75"), False),
        (
            'QUILL was asked by ADEYEMI to bring the lamp and answered "ok."',
            ("bring the lamp", "q: ok"),
            True,
        ),
        (
            'ADEYEMI was asked by QUILL to bring the lamp and answered "ok."',
            ("bring the lamp", "q: ok"),
            False,
        ),
        ("QUILL asked ADEYEMI to hold two.", ("q: hold two",), True),
        ('QUILL sent ADEYEMI "one," "two," and "tea."', ("q: one", "q: two", "q: tea"), True),
        ('QUILL sent ADEYEMI "one," "two," and "tea."', ("q: one", "two", "q: tea"), False),
        ('QUILL sent ADEYEMI "ok," "k," and "tea."', ("q: ok", "q: keep it", "q: tea"), False),
    ],
)
def test_two_messages_told_of_in_one_sentence(claim: str, texts: tuple[str, ...], ok: bool):
    assert (_said(claim, *texts) == "") == ok


def test_the_checks_read_a_part_of_a_report_alone():
    p = _phone()
    text = "bring 2 lamps to room 9 on friday"
    cited = (p.message(A, text), text)
    claim = "ADEYEMI told QUILL to bring two lamps to room 9 on Monday."
    head, tail = "ADEYEMI told QUILL to bring two lamps to room 9", "on Monday."
    answer = [part(head, "shown", cited), part(tail, "differs", cited)]
    got = AnswerCheck(p.conn).problems(claim, ClaimAnswer.model_validate({"parts": answer}))
    assert got == []
