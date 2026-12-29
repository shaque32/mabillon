"""Words of a claim that stand for something said earlier (core/claims/back.py)."""

from __future__ import annotations

import pytest

from core.claims.back import points_back


@pytest.mark.parametrize(
    ("claim", "words"),
    [
        ("Phone A sent Lockyer's number a text on April 24, 2026.", ("Lockyer's number",)),
        ("Phone A called the same number at 9:05 p.m. on May 2, 2026.", ("the same number",)),
        (
            "Exhibit 3A holds the number of Exhibit 3B under the name “Wade”.",
            ("the number of Exhibit 3B",),
        ),
        (
            "Phone A missed a call from the number shown on its screen as Marge Tanks.",
            ("the number shown",),
        ),
        ("There are no messages on either telephone after May 2, 2026.", ("either telephone",)),
        (
            "The payment was sent at 8:03 a.m. on the day after VOSS reported the key lost.",
            ("the day after VOSS reported",),
        ),
        (
            "FENN met TREMAINE shortly before the second controlled purchase.",
            ("the second controlled purchase",),
        ),
        ("The records show no calls between TN1 and TN2 on July 7, 2026.", ("The records",)),
        (
            "The affiant believes “3 lb” in the 2341 message of April 8, 2026 means elvers.",
            ("the 2341 message",),
        ),
        (
            "The affiant believes that “tote” in the messages from the night of January 16, 2026"
            " means a mail tub.",
            ("the messages",),
        ),
    ],
)
def test_words_that_stand_for_something_said_earlier(claim: str, words: tuple[str, ...]) -> None:
    assert points_back(claim) == words


@pytest.mark.parametrize(
    "claim",
    [
        "VOSS's number, (555) 555-0186, called Target Phone 1 on May 2, 2026.",
        "The number (555) 555-0101 is listed as the defendant's telephone number.",
        "(555) 555-0112 is the number listed on the company's website.",
        "The number of Exhibit 3A is (555) 555-0158.",
        "Phone A was taken on April 24, 2026, the day they were stopped.",
        "On the night VOSS called, January 9, 2026, Phone A was off.",
        "“tote” in KETTERLING's 11:04 p.m. text of January 16, 2026 means a mail tub.",
        "“biz” in the message from glasshouse_tk on January 22, 2026 means business checks.",
        "The records of Halvorsen Mobile show 12 calls on July 7, 2026.",
        "The user wrote “call his number, the second purchase is off” on May 2, 2026 at 9:05 p.m.",
        "The phone held 14 messages on the day of the meeting, May 2, 2026.",
        "The number of calls on May 2, 2026 was 14.",
    ],
)
def test_a_claim_that_says_what_it_means_is_left_alone(claim: str) -> None:
    assert points_back(claim) == ()


def test_what_the_claim_is_already_marked_for_is_not_said_twice() -> None:
    assert points_back("Those calls were made to the two numbers.") == ()
