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
        ("QUILL told ADEYEMI that the plumber never called back.", [">no he never called back"]),
        ("ADEYEMI replied that she had found one.", [">still need it?", "<nah i found one"]),
        ("ADEYEMI replied that she would pay 70.", [">70 for the lamp?", "<yes ill pay"]),
        ("QUILL and ADEYEMI settled on 80.", PRICES),
        ("ADEYEMI told QUILL to phone the union.", ["<call the union"]),
        ("ADEYEMI told QUILL to grab the lamp.", ["<pick up the lamp"]),
        ("ADEYEMI told QUILL that he owed no more than 500.", ["<you owe 500 at most"]),
        ("ADEYEMI told QUILL that the boat departed at 6.", ["<boat leaves at 6"]),
        ("ADEYEMI wrote that she was waiting and gave no date.", ["<still waiting"]),
        ("ADEYEMI wrote that she had 40 feet of cable.", ["<got 40 ft of cable"]),
        ("ADEYEMI told QUILL that she would come the following week.", ["<ill come next week"]),
        ("ADEYEMI told QUILL that she had paid Otto.", ["<paid otto, will pay lind tmrw"]),
        ("ADEYEMI told QUILL that she might come Monday.", ["<maybe ill come monday"]),
        ("QUILL wrote that he did not want his name on it.", [">i dont want my name on it"]),
        # words that no message holds, or how it was said: not contradicted, so let through
        ("ADEYEMI told QUILL to call a lawyer.", ["<call the union"]),
        ("ADEYEMI told QUILL that she would come Monday.", ["<maybe ill come monday"]),
        ("ADEYEMI wrote to QUILL that the car had been towed.", ["<bring the lamp to the shed"]),
        ("ADEYEMI angrily asked QUILL for the lamp.", ["<can i have the lamp"]),
        ("ADEYEMI told QUILL that she knew about it.", ["<i know about it"]),
        ("ADEYEMI wrote back at approximately 10:00 a.m. that it was hers.", ["<its mine"]),
        ('ADEYEMI wrote that she had "14" boxes.', ["<got 14 boxes"]),
        ('QUILL wrote that he did not "want[ ] my name on it."', [">i dont want my name on it"]),
        # a day that is told, a day that was proposed, an offer turned down
        ("QUILL told ADEYEMI by text message that he needed it by Friday.", [">need it by friday"]),
        ('ADEYEMI declined, writing that she was "not doing that."', ["<i am not doing that"]),
        ('ADEYEMI reminded QUILL that "the van is at 9."', ["<dont forget the van is at 9"]),
        ('ADEYEMI wrote that she could "haul tables."', ["<i got the van, can haul tables"]),
    ],
)  # fmt: skip
def test_a_right_report_in_other_words_passes(claim: str, texts: list[str]) -> None:
    assert _refusal(claim, texts) == ""


def test_what_the_message_only_asks_and_the_claim_too_does_not_differ() -> None:
    claim = "ADEYEMI asked QUILL whether the lamp was fixed."
    assert "does not differ" in _refusal(claim, ["<is the lamp fixed?"], "differs")
