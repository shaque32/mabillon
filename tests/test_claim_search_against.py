"""What a claim reports, laid beside what its teller wrote and what that answers.

Each case is a small made-up phone of QUILL's with a chat with ADEYEMI: the messages (">" is
QUILL's, "<" hers), the claim, and whether the answer that marks it shown may pass.
"""

from __future__ import annotations

import pytest

from tests.test_claim_search_checks import NOOR, part
from tests.test_claim_search_grounds import _phone

FIXED = [">lamp is not fixed"]
PRICES = [">lamp is 90", "<70", ">80", "<deal"]


def _refusal(claim: str, texts: list[str], finding: str = "shown", cite: int = 0) -> str:
    p = _phone()
    ids = [
        (p.message(f"03-04 10:{n:02}", t[1:], out=t[0] == ">", app="SMS", far=NOOR), t[1:])
        for n, t in enumerate(texts)
    ]
    return p.refused(claim, part(claim, finding, *ids[-cite:]))


@pytest.mark.parametrize(
    ("claim", "texts"),
    [
        # denied, with more words around it, or by a bare no to the question
        ("QUILL told ADEYEMI that the plumber had finally called.", [">he never called"]),
        (
            "ADEYEMI confirmed to QUILL that Otto had returned the key.",
            [">otto says he returned the key", "<he did not!!"],
        ),
        ("ADEYEMI replied that she could.", [">can you come sunday?", "<not sunday, working"]),
        ("ADEYEMI wrote back that she would come.", [">you coming?", "<nah i got work till late"]),
        # denied, in a wording that is not read as a report
        ("In a text to ADEYEMI, QUILL said the lamp was fixed.", FIXED),
        ("According to QUILL's message to ADEYEMI, the lamp was fixed.", FIXED),
        ("QUILL's text to ADEYEMI said the lamp was fixed.", FIXED),
        ("QUILL updated ADEYEMI that the lamp was fixed.", FIXED),
        # a figure of the other side's, or an earlier one
        ("QUILL replied to ADEYEMI that he wanted 70.", ["<70 for the lamp?", ">its 90"]),
        ("ADEYEMI replied that 90 was fine.", [">lamp is 90", "<yes 80"]),
        ("QUILL and ADEYEMI settled on 70.", PRICES),
        # another word in the very place, and the opposite
        ("ADEYEMI told QUILL that she had sold the bike.", ["<i bought the bike"]),
        ("ADEYEMI told QUILL that the shed was open.", ["<shed is closed"]),
        # another unit, another bound
        ("ADEYEMI wrote to QUILL that she had 40 pounds of cable.", ["<got 40 feet of cable"]),
        ("ADEYEMI wrote that she had more than 40 feet.", ["<got less than 40 feet"]),
        ("ADEYEMI told QUILL that he owed at least 500.", ["<you owe 500 at most"]),
        # another time, and what is still to come or in doubt
        ("ADEYEMI told QUILL to come at midnight.", ["<come at noon"]),
        ("ADEYEMI told QUILL that she would come this week.", ["<ill come next week"]),
        ("ADEYEMI told QUILL that she had paid Otto.", ["<ill pay otto"]),
        # whose it is
        (
            "QUILL wrote to ADEYEMI that he did not want her name on the lease.",
            [">i dont want my name on the lease"],
        ),
        # what a quoted number was of
        ('ADEYEMI told QUILL she wanted "14" laptops.', ["<14 thursday"]),
        # the writer's marks in a cut quote
        ('QUILL wrote that he "want[ed] my name on it."', [">i dont want my name on it"]),
        ('QUILL wrote, "[W]ant my name on it."', [">i dont want my name on it"]),
        ('QUILL wrote, "want my name on it [sic]."', [">i dont want my name on it"]),
    ],
)
def test_a_wrong_report_does_not_pass(claim: str, texts: list[str]) -> None:
    why = _refusal(claim, texts)
    assert why and "went the other way" not in why


@pytest.mark.parametrize(
    ("claim", "texts"),
    [
        ("QUILL told ADEYEMI that the plumber never called.", [">no the plumber never called"]),
        ("ADEYEMI replied that she had found one.", [">still need it?", "<nah i found one"]),
        ("ADEYEMI replied that she would pay 70.", [">70 for the lamp?", "<yes ill pay"]),
        ("QUILL and ADEYEMI settled on 80.", PRICES),
        ("ADEYEMI told QUILL to phone the union.", ["<the lawyer has it"]),
        ("ADEYEMI told QUILL to grab the lamp.", ["<pick up the lamp"]),
        ("ADEYEMI told QUILL that he owed no more than 500.", ["<you owe 500 at most"]),
        ("ADEYEMI told QUILL that the boat departed at 6.", ["<boat leaves at 6"]),
        ("ADEYEMI wrote that she had 40 feet of cable.", ["<got 40 ft of cable"]),
        ("ADEYEMI told QUILL that she would come the following week.", ["<ill come next week"]),
        ("ADEYEMI told QUILL that she had paid Otto.", ["<paid otto, will pay lind tmrw"]),
        ("ADEYEMI told QUILL that she might come Monday.", ["<maybe ill come monday"]),
        ("QUILL wrote that he did not want his name on it.", [">i dont want my name on it"]),
        # words that no message holds, or how it was said: not contradicted, so let through
        ("ADEYEMI told QUILL to call a lawyer.", ["<call the office or a lawyer"]),
        ("ADEYEMI told QUILL that she would come Monday.", ["<maybe ill come monday"]),
        ("ADEYEMI wrote to QUILL that the car had been towed.", ["<bring the lamp to the shed"]),
        ("ADEYEMI angrily asked QUILL for the lamp.", ["<can i have the lamp"]),
        ("ADEYEMI told QUILL that she knew about it.", ["<i know about it"]),
        ("ADEYEMI wrote back at approximately 10:00 a.m. that it was hers.", ["<its mine"]),
        ('ADEYEMI wrote that she had "14" boxes.', ["<got 14 boxes"]),
        ('QUILL wrote that he did not "want[ ] my name on it."', [">i dont want my name on it"]),
        # a day that is told, a day that was proposed, an offer turned down
        ("QUILL told ADEYEMI by text message that he needed it by Friday.", [">need it by friday"]),
        ('ADEYEMI reminded QUILL that "the van is at 9."', ["<dont forget the van is at 9"]),
        ('ADEYEMI wrote that she could "haul tables."', ["<i got the van, can haul tables"]),
    ],
)  # fmt: skip
def test_a_right_report_in_other_words_passes(claim: str, texts: list[str]) -> None:
    assert _refusal(claim, texts) == ""


def test_what_the_message_only_asks_and_the_claim_too_does_not_differ() -> None:
    claim = "ADEYEMI asked QUILL whether the lamp was fixed."
    assert "does not differ" in _refusal(claim, ["<is the lamp fixed?"], "differs")


# ---------------------------------------------------------------- what a message says for certain


def _split(claim: str, texts: list[str]) -> str:
    """Who told it rests on the last message, and what was told on what that answers too."""
    p = _phone()
    ids = [
        (p.message(f"03-04 10:{n:02}", t[1:], out=t[0] == ">", app="SMS", far=NOOR), t[1:])
        for n, t in enumerate(texts)
    ]
    at = claim.find(" to which ") if '"' in claim else claim.find(" that ")
    if len(ids) == 1 or at < 0:
        return p.refused(claim, part(claim, "shown", *ids))
    first = ids[0] if '"' in claim else ids[-1]
    return p.refused(claim, part(claim[:at], "shown", first), part(claim[at + 1 :], "shown", *ids))


@pytest.mark.parametrize(
    ("claim", "texts"),
    [
        # a code, a length, a day, a count
        ("QUILL received a text giving the WhatsApp code 419-081.", ["<WhatsApp code: 419-018"]),
        ("ADEYEMI told QUILL that the pump would take 25 minutes.", ["<pump takes 45 min"]),
        ("QUILL received a code expiring in 15 minutes.", ["<code 5512, expires in 10 mins"]),
        ("ADEYEMI told QUILL that the visit was on the 9th.", ["<visit is the 19th at 2"]),
        ("According to ADEYEMI's text, the sale was set for April.", ["<sale is in may"]),
        ("The sale was announced by ADEYEMI as set for Friday, March 13.", ["<sale fri mar 20"]),
        ("ADEYEMI told QUILL that the box held three lamps.", ["<box has 2 lamps"]),
        # another app
        ("ADEYEMI told QUILL that she had only been using WhatsApp.", ["<was only using Signal"]),
        ("QUILL told ADEYEMI that he had deleted Snapchat.", [">i deleted instagram"]),
        # denied with a verb that means the same, or by a no to what was asked
        (
            "ADEYEMI told QUILL that she had received the package.",
            [">just sent you the package", "<No, I didn’t get that one. Have a good day!"],
        ),
        ("QUILL acknowledged using Otto's truck.", [">i never used his truck, ask him"]),
        ("QUILL told ADEYEMI that he had phoned Otto.", [">didnt call otto"]),
        (
            "ADEYEMI told QUILL that she would be around on Thursday.",
            [">u around thurs?", "<no. stay away from the shed"],
        ),
        (
            "QUILL told ADEYEMI that he had not received the keys.",
            ["<did you get the keys?", ">got them, thanks"],
        ),
        # said of somebody else
        ("ADEYEMI told QUILL that she wanted out.", ["<otto wants out"]),
        ("ADEYEMI wrote to QUILL that she was sick.", ["<my brother is sick"]),
        ("QUILL informed ADEYEMI that he had the keys.", [">Otto has the keys"]),
    ],
)
def test_a_plain_contradiction_does_not_pass(claim: str, texts: list[str]) -> None:
    why = _split(claim, texts)
    assert why and "went the other way" not in why


@pytest.mark.parametrize(
    ("claim", "texts"),
    [
        ("ADEYEMI sent QUILL the code 553-988.", ["<your code is 553988"]),
        ("QUILL received a text with a six-digit WhatsApp code.", ["<WhatsApp code: 419-018"]),
        ("ADEYEMI told QUILL that she would be there in about 20 minutes.", ["<there in 18 min"]),
        ("ADEYEMI told QUILL that the drive took an hour and 30 minutes.", ["<its a 90 min drive"]),
        (
            "ADEYEMI told QUILL that ticket 12 showed 1,840 pounds and that she needed the paper.",
            ["<ticket 12 shows 1,840 pounds. i need the paper"],
        ),
        (
            "QUILL gave ADEYEMI two prices, 200 for the lamp and 90 for the desk.",
            [">200 for the lamp, 90 for the desk"],
        ),
        ("QUILL told ADEYEMI that he had seen it on Facebook.", [">saw it on fb"]),
        (
            "ADEYEMI told QUILL that she had switched to Signal.",
            ["<not on whatsapp anymore, im on signal"],
        ),
        # a denial of something else, up to a time, or by somebody else
        (
            "QUILL told ADEYEMI that he wanted the blue bike.",
            [">i dont want the red bike, the blue one is good"],
        ),
        ("QUILL told ADEYEMI that he had met Otto on Friday.", [">never met otto until friday"]),
        ("QUILL told ADEYEMI that she had paid for lunch.", [">i didnt pay for lunch, u did"]),
        ("QUILL told ADEYEMI that he wanted to keep the dog.", [">i dont want to give the dog up"]),
        ("QUILL told ADEYEMI that he was out of paint.", [">dont have any paint"]),
        ("ADEYEMI told QUILL that she would be home on Sunday.", [">are you away sunday?", "<no"]),
        (
            "ADEYEMI told QUILL that he could come on Thursday.",
            [">do you mind if i come thurs?", "<no, come"],
        ),
        # whom it is said of
        ("ADEYEMI told QUILL about Otto, writing that he wanted out.", ["<otto wants out"]),
        ("ADEYEMI wrote to QUILL that she was sick.", ["<otto is mad, im sick"]),
        ("QUILL told ADEYEMI that she would get it by Thursday.", [">ill get it to u by thursday"]),
        # a heading, and an answer after a quote
        (
            'A text beginning "Lamp House:" came to QUILL from ADEYEMI.',
            ["<Lamp House: Got old lamps? Bring them in."],
        ),
        (
            'ADEYEMI told QUILL that she was "paying 90 cash," to which QUILL responded that he'
            " sold through Otto.",
            ["<paying 90 cash", ">i sell thru otto"],
        ),
    ],
)
def test_what_is_no_plain_contradiction_passes(claim: str, texts: list[str]) -> None:
    assert _split(claim, texts) == ""


def test_a_thing_the_message_speaks_of_is_held_back_where_somebody_may_stand() -> None:
    claim = "The picnic was announced by ADEYEMI as taking place on Saturday, March 14."
    assert "no expert tied it" in _split(claim, ["<picnic sat mar 14 at the park"])


@pytest.mark.parametrize(
    ("claim", "texts", "ok"),
    [
        # a code of another service; a service only its message names is held back, right or wrong
        ("QUILL got a PayPal code, 254176.", ["<254176 is your Venmo code. Do not share"], False),
        ("QUILL got a Google verification code.", ["<Your Uber code is 4471."], False),
        ("QUILL got a CashApp code, 254176.", ["<Your Cash App code is 254176"], False),
        # whose code it is stands in no message
        ("QUILL got a Lamp House code, 254176.", ["<Your Verification Code is 254176"], False),
        ("QUILL got a Lamp House code, 254176.", ["<Your Lamp House code is 254176"], False),
        ("QUILL got an SMS code, 254176.", ["<Your Venmo code is 254176"], True),
        # a question quoted as a statement
        ('ADEYEMI told QUILL, "you were up there."', ["<odd. you were up there, right?"], False),
        ('ADEYEMI wrote to QUILL, "u still have it."', ["<u still have it?"], False),
        ('ADEYEMI asked QUILL, "u still have it."', ["<u still have it?"], True),
        ('ADEYEMI wrote to QUILL, "bring the ladder"', ["<bring the ladder?"], True),
        ('QUILL wrote to ADEYEMI about having to "get the lamp."', [">Had to get the lamp."], True),
        # "not yet", what reached somebody, and what somebody else has
        (
            "ADEYEMI told QUILL that she had already spoken to him.",
            [">did u speak to the landlord", "<not yet"],
            False,
        ),
        (
            "ADEYEMI told QUILL that she had not yet spoken to him.",
            [">did u speak to the landlord", "<not yet"],
            True,
        ),
        (
            "ADEYEMI told QUILL that she would be home with him on Sunday.",
            [">are you away sunday?", "<no"],
            True,
        ),
        ("ADEYEMI told QUILL that the parcel had reached her.", ["<i didnt get the parcel"], False),
        ("ADEYEMI told QUILL that the parcel had reached her.", ["<got the parcel"], True),
        ("QUILL told ADEYEMI that he had it himself.", ["<need the ladder", ">otto has it"], False),
        ("QUILL told ADEYEMI that he had it himself.", ["<otto has it?", ">no, i have it"], True),
        # streets only the message names are held back, and an hour of the message
        (
            "ADEYEMI listed three shops for QUILL: Alder St, Main St and Oak St.",
            ["<shops are Alder St, Main St, Oak St"],
            False,
        ),
        (
            "ADEYEMI listed four shops for QUILL: Alder St, Main St and Oak St.",
            ["<shops are Alder St, Main St, Oak St"],
            False,
        ),
        ("ADEYEMI offered QUILL three lamps.", ["<i have lamps for you"], False),
        (
            "A text ADEYEMI sent QUILL on March 4, 2026 at 10:00 a.m. announced lunch at 12pm.",
            ["<Free lunch today at 12pm!"],
            True,
        ),
        (
            "A text ADEYEMI sent QUILL on March 4, 2026 at 10:00 a.m. announced lunch at 1pm.",
            ["<Free lunch today at 12pm!"],
            False,
        ),
    ],
)
def test_services_questions_and_lists(claim: str, texts: list[str], ok: bool) -> None:
    assert (_split(claim, texts) == "") == ok


@pytest.mark.parametrize(
    ("head", "tail", "text", "ok"),
    [
        ("ADEYEMI sent QUILL a code,", "419018.", "Your code: 419-018", False),
        ("ADEYEMI sent QUILL a code,", "419081.", "Your code: 419-018", True),
        (
            "ADEYEMI told QUILL",
            "to leave it at the shed and not the barn.",
            "leave it at the barn, not the shed",
            True,
        ),
        ("ADEYEMI told QUILL", "not to touch the lamp.", "dont touch the lamp", False),
    ],
)
def test_a_part_that_differs(head: str, tail: str, text: str, ok: bool) -> None:
    p = _phone()
    cited = (p.message("03-04 10:00", text, app="SMS", far=NOOR), text)
    got = p.refused(f"{head} {tail}", part(head, "shown", cited), part(tail, "differs", cited))
    assert (got == "") == ok, got
