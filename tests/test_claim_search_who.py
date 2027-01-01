"""Whom the check on who reads as a side (core/audit/claim_who.py): only a party it is certain of. A
phrase it cannot place is let through. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_who import NO_SIDE, Reading
from core.audit.record_search import RecordSearch
from tests.test_claim_search_checks import NOOR, OTTO, Phone, part
from tests.test_claim_search_events import _check

CODE = "Your Parcelo code is 771204. Order 40118822 ships to 14 Weir Lane, pay 100 or 20"


def _phone() -> Phone:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    for app in ("SMS", "Phone", "Line"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    p.account("77145", "SMS")
    return p


def _got(p: Phone, claim: str, m: str, text: str) -> str:
    return p.refused(claim, part(claim, "shown", (m, text)))


@pytest.mark.parametrize(
    "claim",
    [
        "Code 771204 was texted to QUILL by short code 77145.",
        "The phone got a text from 77145 bearing Parcelo code 771204.",
        "Order number 40118822 was the subject of a text to QUILL from 77145.",
        "A text from 77145 gave QUILL the address 14 Weir Lane.",
        "77145 texted QUILL to pay an amount from 100 to 20.",
        "The text from 77145 supplied a PARCELO code, 771204.",
        "QUILL got a text with Parcelo codes from the number 77145.",
        "The customer code 771204 reached QUILL from short code 77145.",
    ],
)
def test_a_code_an_order_a_place_or_a_product_is_no_party(claim: str) -> None:
    p = _phone()
    got = _got(p, claim, p.message("03-04 10:00", CODE, far="77145"), CODE)
    assert "does not name" not in got and "is not shown by it" not in got


def test_a_wrong_short_code_or_number_is_a_party_and_refused() -> None:
    p = _phone()
    m = p.message("03-04 10:00", CODE, far="77145")
    for who in ("short code 77154", "the number (646) 555-0144", "the number ending in 0144"):
        assert "somebody else" in _got(p, f"QUILL got a text from {who} with a code.", m, CODE)
    assert "the other way" in _got(p, "QUILL texted a code to short code 77145.", m, CODE)


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("A sender introducing herself as Marta texted QUILL about the roof.", True),
        ("Someone calling himself Marta, from Dunmore Roofing, texted QUILL about the roof.", True),
        ("A sender giving the name Marta texted QUILL about the roof.", True),
        ("Asked about the roof, QUILL was told by ADEYEMI that Bruno was on it.", True),
        ("ADEYEMI texted QUILL that Bruno, a customer, had called the landlord.", True),
        ("Marta texted QUILL about the roof.", False),
        ("The text about the roof came to QUILL from Marta.", False),
        ("At 10:00 a.m. on March 4, 2026, Marta Bright wrote to QUILL about the roof.", False),
        ("ADEYEMI texted Marta about the roof.", False),
        ("LIND's text to QUILL was about the roof.", False),
    ],
)
def test_an_unknown_name_counts_only_as_who_acts_or_is_reached(claim: str, right: bool) -> None:
    p = _phone()
    text = "hi its Marta, Bruno the customer called ur landlord, he is on the roof"
    m = p.message("03-04 10:00", text)
    got = p.refused(claim, part(claim, "shown", (m, text)))
    assert ("does not name" not in got) is right, got


def test_a_word_of_a_known_name_in_small_letters_is_a_word() -> None:
    p = _phone()
    p.person("tires", "Lakeside Tires")
    read = Reading(RecordSearch(p.conn), "QUILL sought two tires from ADEYEMI in a text sent at 9.")
    assert [x.side for x in read.people if x.named and x.side != NO_SIDE] == []


def test_whose_act_it_is_must_stand_in_the_record_of_the_act() -> None:
    p = _phone()
    a = (p.message("03-04 10:00", "bring the lamp"), "bring the lamp")
    b = (p.message("03-04 11:00", "bring the rope", far=OTTO), "bring the rope")
    claim = "ADEYEMI texted QUILL to bring the rope."
    got = p.refused(claim, part("ADEYEMI ", "shown", a), part(claim[8:], "shown", b))
    assert "does not name 'ADEYEMI' as the sender" in got


def test_each_record_a_part_cites_is_of_the_act_it_tells() -> None:
    p = _phone()
    asked = p.message("03-04 10:00", "how much is the lamp")
    said = p.message("03-04 10:05", "80 for the lamp", out=True)
    both = ((asked, "how much is the lamp"), (said, "80 for the lamp"))
    for claim, right in (
        ("QUILL texted ADEYEMI about the lamp.", False),
        ("QUILL replied to ADEYEMI about the lamp.", True),
    ):
        got = p.refused(claim, part(claim, "shown", *both))
        assert ("the other way" not in got) is right, got


def test_one_part_of_the_reasons_may_say_what_a_word_of_the_document_stands_for() -> None:
    p = _phone()
    p.account("+16465550144", "SMS")
    document = 'A buyer (the "BUYER") used telephone number (646) 555-0144.'
    text = "is the lamp still there"
    m = (p.message("03-04 10:00", text, far="+16465550144"), text)
    claim = "The BUYER texted QUILL, and the BUYER asked about the lamp."
    words = ("The BUYER texted QUILL,", " and the BUYER asked about the lamp.")
    why = "The document says the BUYER used 646-555-0144."
    parts = (part(words[0], "shown", m, why=why), part(words[1], "shown", m))
    assert "no expert tied it" in _check(p, claim, *parts, document=document)
    bare = (part(words[0], "shown", m), part(words[1], "shown", m))
    assert "the document says" in _check(p, claim, *bare, document=document)


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        # what the message itself says or addresses, told after who got it from whom
        ("QUILL got a text from ADEYEMI, giving 4417 as the gate code.", True),
        ("QUILL had a text from ADEYEMI saying Vera would come.", True),
        ("QUILL received a text from ADEYEMI, asking Vera to call back.", True),
        ("QUILL received a text from LIND, asking Vera to call back.", False),
        # an item's own participle, in the passive of the clause before it
        ("QUILL was asked by ADEYEMI in a text sent at 10:00 a.m. to have Vera call.", True),
        ("LIND was asked by ADEYEMI in a text sent at 10:00 a.m. to have Vera call.", False),
        # a verb with no message, call or person as its object
        ("ADEYEMI texted QUILL and was getting close to the gate.", True),
        # what was sent, and what a link leads to
        ("A link to Parcelo was texted to QUILL by ADEYEMI.", True),
        ("A link to Parcelo was texted to QUILL by LIND.", False),
        ("Places in Weir Lane were exchanged when ADEYEMI texted QUILL.", True),
        ("The $75 a notice reports as sent by Vera Holm is in ADEYEMI's text to QUILL.", True),
        # a quote stands for the message it is of
        ('QUILL received "vera, call me" on SMS from ADEYEMI.', True),
        ('QUILL received "vera, call me" on SMS from LIND.', False),
        ('QUILL was sent "vera, call me" by LIND.', False),
    ],
)
def test_a_side_is_read_only_where_the_words_tell_of_the_message_itself(
    claim: str, right: bool
) -> None:
    p = _phone()
    text = "vera, call me. gate code is 4417. Bank: Vera Holm sent you $75"
    got = _got(p, claim, p.message("03-04 10:00", text), text)
    assert ("does not name" not in got) is right, got


def test_two_who_were_on_a_call_are_both_its_sides() -> None:
    p = _phone()
    c = p.call("03-04 20:10")
    for other, right in (("ADEYEMI", True), ("LIND", False)):
        claim = f"QUILL and {other} were on a call at 8:10 p.m. on March 4, 2026."
        assert (_got(p, claim, c, "") == "") is right


def test_a_message_of_the_same_chat_may_stand_beside_the_one_that_answers_it() -> None:
    p = _phone()
    asked = p.message("03-04 10:00", "how much is the lamp", far=OTTO)
    said = p.message("03-04 10:05", "80 for the lamp", out=True, far=OTTO)
    other = p.message("03-04 10:06", "80 for the lamp", far=NOOR)
    claim = "When asked about the lamp, QUILL texted LIND about 80."
    q = {asked: "how much is the lamp", said: "80 for the lamp", other: "80 for the lamp"}
    for ids, right in (((asked, said), True), ((said, other), False)):
        got = p.refused(claim, part(claim, "shown", *((i, q[i]) for i in ids)))
        assert ("does not name" not in got) is right, got
