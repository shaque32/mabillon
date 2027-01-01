"""Whose a number, an account or a phone is (core/audit/claim_whose.py): no record holds that, so
a part that says it is open, in whatever words. On the made-up phone of
tests/test_claim_search_checks.py, where an expert tied the phone to Vera Quill and one number to
Noor, and +16465550133 and ghost88 are tied to nobody.
"""

from __future__ import annotations

import pytest

from tests.test_claim_search_checks import NOOR, OTTO, Phone, part

ASKS, WAITS, LAMP = "need 300 tonight", "its done", "ok lamp"


@pytest.fixture(scope="module")
def phone() -> tuple[Phone, dict[str, tuple[str, str]]]:
    p = Phone()
    return p, {
        "otto": (p.message("03-04 10:00", ASKS, far=OTTO), ASKS),
        "ghost": (p.message("03-05 10:00", WAITS, app="Telegram", far="ghost88"), WAITS),
        "noor": (p.message("03-06 10:00", LAMP), LAMP),
        "call": (p.call("03-06 11:00", 60, way="incoming", far=OTTO), ""),
    }


# {n} is the number or the account, {p} a name
ALONE = """
{n} was {p}'s.|{n} is {p}'s number.|{n} was not {p}'s.|{n} had been {p}'s since 2024.
{n} was one of {p}'s numbers.|{n} was the one {p} had.|{n} was what {p} went by.|{n} was with {p}.
{n} was {p}.|{n} is registered to {p}.|{n} was assigned to {p}.|{n} is in the name of {p}.
{n} is listed under {p}.|{n} was owned by {p}.|{n} was paid for by {p}.|{n} leads back to {p}.
{n} comes back to {p}.|{n} turned out to be {p}'s.|{n} has {p} as its user.|{n} means {p}.
{p} is {n}.|{p}'s number was {n}.|{p}'s number appears as {n}.|{p} was the user of {n}.
{p} had {n}.|{p} owned {n}.|{p} held {n}.|{p} used {n}.|{p} was using {n}.|{p} was behind {n}.
{p} had access to {n}.|{p} could be reached at {n}.|{p} answers at {n}.|{p} went by {n}.
{p} called herself {n}.|The user of {n} was {p}.|The person behind {n} was {p}.
Whoever used {n} was {p}.|It was {p} who used {n}.|{p} and {n} are one person.
Records tie {n} to {p}.|Investigators identified {n} as {p}'s.|The report says that {n} was {p}'s.
""".replace("\n", "|").strip("|").split("|")  # fmt: skip
BESIDE_AN_ACT = """
{n}, which is {p}'s, sent a text.|{n}, {p}'s, sent a text.|{n}, registered to {p}, sent a text.
{n} ({p}) sent a text.|{n}, that is, {p}, sent a text.|{n} sent a text and was {p}'s.
{n} sent a text and comes back to {p}.|{p}, whose number is {n}, got a text.
{p}, who had {n}, got a text.|{p}, the user of {n}, got a text.|{p} ({n}) got a text.
{p}, also known as {n}, got a text.|{p}'s number, {n}, sent a text.
A text came from {n}, a number {p} had.|A text came from {n}. It was {p}'s.
A text came from {n}, and that number was {p}'s.|The person who texted from {n} was {p}.
""".replace("\n", "|").strip("|").split("|")  # fmt: skip


@pytest.mark.parametrize("finding", ["shown", "differs"])
@pytest.mark.parametrize("words", [*ALONE, *BESIDE_AN_ACT])
def test_whose_a_number_or_an_account_is_stays_open(phone, words: str, finding: str):  # noqa: ANN001
    p, held = phone
    for n, row in ((f"the number {OTTO}", "otto"), (OTTO, "otto"), ("ghost88", "ghost")):
        for name in ("Vera Quill", "QUILL", "Ms. Quill"):
            claim = words.format(n=n, p=name)
            claim = claim[0].upper() + claim[1:]
            why = p.refused(claim, part(claim, finding, held[row]))
            assert why, claim
            assert p.refused(claim, part(claim, "open")) == "", claim


@pytest.mark.parametrize("finding", ["shown", "differs"])
@pytest.mark.parametrize("claim", """
The number ending in 0133 was QUILL's.|QUILL's number ended in 0133.|QUILL was 0133.
This number was QUILL's.|The number that sent the text was QUILL's.|The phone was QUILL's.
The sender's number was QUILL's.|The texter was Vera Quill.|That account was QUILL's.
The text came from QUILL's second number.|The text came from a second phone of QUILL's.
QUILL's burner sent a text to her phone.|The text came from a number registered to QUILL.
The text came from a number in QUILL's name.|The sender was using QUILL's number.
QUILL got a text on her number, +16465550133.|QUILL got a new number, +16465550133.
ghost88 was her account.|The number +16465550133 was the defendant's.
the number +16465550133 was vera quill's.|THE NUMBER +16465550133 WAS VERA QUILL'S.
""".replace("\n", "|").strip("|").split("|"))  # fmt: skip
def test_so_it_does_with_no_number_or_in_other_letters(phone, claim: str, finding: str):  # noqa: ANN001
    p, held = phone
    row = held["ghost" if "ghost" in claim or "account" in claim else "otto"]
    assert p.refused(claim, part(claim, finding, row)), claim


def test_who_an_account_belongs_to_is_not_for_the_expert_to_confirm_on_a_part(phone):  # noqa: ANN001
    p, held = phone
    claim = f"The number {OTTO} was Toby's."
    ask = {"account": OTTO, "person": "Toby", "zone": None, "because": "the text"}
    assert p.refused(claim, part(claim, "confirm", held["otto"], confirm=ask))


@pytest.mark.parametrize(("row", "claim"), [(row, c) for row, claims in {
    "otto": """Vera Quill's phone received a text from {o}.|{o} texted QUILL.
{o} texted QUILL's phone.|QUILL received a text from the number {o}.
A text from {o} reached QUILL on March 4, 2026.
The user of {o} texted QUILL.|Someone using {o} texted QUILL.|The person using {o} texted QUILL.
The number ending in 0133 texted QUILL.|The number that texted QUILL was {o}.
QUILL's phone holds a text from {o}.|The number {o} asked QUILL for 300.""",
    "ghost": """ghost88 messaged QUILL on Telegram.|The Telegram account ghost88 messaged QUILL.
QUILL got a Telegram message from the account ghost88.""",
    "noor": """NOOR, using the number {n}, texted QUILL.|NOOR's number, {n}, texted QUILL's phone.
NOOR ({n}) texted QUILL.|NOOR, whose number is {n}, texted QUILL.|NOOR texted QUILL from {n}.
NOOR used the number {n} to text QUILL.|A text came from NOOR's number.
The person who texted QUILL was NOOR.|The text to QUILL came from {n}, NOOR's number.""",
    "call": """{o} called QUILL.|QUILL's phone received a call from {o}.
QUILL answered a call from {o}.""",
}.items() for c in claims.replace("\n", "|").split("|")])  # fmt: skip
def test_what_was_sent_or_received_is_still_shown(phone, row: str, claim: str):  # noqa: ANN001
    """The last group gives a number with a name that an expert tied to it."""
    p, held = phone
    claim = claim.format(o=OTTO, n=NOOR)
    assert p.refused(claim, part(claim, "shown", held[row])) == ""


def test_the_act_is_shown_beside_an_open_part_that_says_whose_it_is(phone):  # noqa: ANN001
    p, held = phone
    first, whose, act = f"The number {OTTO}", ", which was Toby's,", " texted QUILL."
    claim = first + whose + act
    sides = part(first, "shown", held["otto"]), part(act, "shown", held["otto"])
    assert p.refused(claim, sides[0], part(whose, "open"), sides[1]) == ""
    for finding in ("shown", "differs"):
        bad = part(whose, finding, held["otto"])
        assert "says whose a number" in p.refused(claim, sides[0], bad, sides[1])


def test_what_a_message_says_of_a_number_is_the_message_s_own():
    p = Phone()
    says = "my new number is 646-555-0199"
    m = (p.message("03-04 10:00", says), says)
    claim = "NOOR told QUILL by text that her new number was 646-555-0199."
    assert p.refused(claim, part(claim, "shown", m)) == ""
