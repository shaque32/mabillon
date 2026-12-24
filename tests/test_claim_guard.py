"""core/claims/guard.py: which proposed claims Accept all leaves for one-by-one decisions."""

import pytest

from core.claims.guard import names_no_record, points_elsewhere, waits
from core.contracts import ClaimType


@pytest.mark.parametrize(
    "text",
    [
        "FERRO's text to HALLORAN was sent on March 13, 2026.",
        "The DRIVER called the PREPAID.",
        "The message was sent the day after the SEARCH.",
    ],
)
def test_a_communication_or_timing_claim_with_no_anchor_is_held(text: str) -> None:
    assert names_no_record(text, ClaimType.COMMUNICATION)
    assert names_no_record(text, "timing")


@pytest.mark.parametrize(
    "text",
    [
        'PETROV wrote to REYES, "move it tonight".',
        "PETROV's text to REYES was sent at 2:31 a.m. on March 5, 2026.",
        "Item 1 placed a call to +1 (212) 555-0122 on March 9, 2026.",
        "Item 1 recorded 13 Telegram messages between PETROV and @northstar on March 9.",
        "The TARGET PHONE sent thisisdfirtwo@gmail.com the image IMG_20211123_095432.webp.",
        "SUBJECT-1 sent the picture as threema-20221125-075404413.jpg at about 9 p.m.",
    ],
)
def test_a_quote_time_number_account_or_file_name_is_an_anchor(text: str) -> None:
    assert not names_no_record(text, ClaimType.COMMUNICATION)


def test_a_count_is_a_set_of_records_and_an_identity_is_none() -> None:
    text = "The COURIER sent the BURNER five text messages."
    assert not waits(text, ClaimType.COUNT)
    assert not waits("PETROV is the user of Item 1.", ClaimType.IDENTITY)
    assert waits(text, ClaimType.COMMUNICATION)


@pytest.mark.parametrize(
    "text",
    [
        "Item 1 placed a call to +1 (212) 555-0122.",  # a number called many times
        "FERRO called 555-0122.",
        "FERRO called +44 20 7946 0958.",  # no part of a number is a date
        "PETROV and @northstar exchanged Telegram messages.",
        "The 2119 hours iMessage from Item 1 was sent to REYES.",  # which day?
        "PETROV's call to REYES was placed at 9:05 p.m.",
    ],
)
def test_a_time_a_number_or_an_account_names_no_record_without_a_date(text: str) -> None:
    """Each stands in many records of the same phone (re-test of 2026-12-24)."""
    assert names_no_record(text, ClaimType.COMMUNICATION)


@pytest.mark.parametrize(
    ("text", "kind", "words"),
    [
        (
            "On May 4 at 0109 hours the photo was made before the video described in paragraph 4.",
            "timing",
            "described in paragraph 4",
        ),
        ("The call in row 5 of Table 1 was not answered.", "absence", "row 5 of Table 1"),
        ("The messages in Finding 14 were sent from Item 2.", "event", "in Finding 14"),
        ("The distances reported above are the device's own.", "event", "reported above"),
        ("Later that evening Item 1 was at the station.", "event", "Later that evening"),
        ("REYES called PETROV at 9:05 p.m. the next day.", "timing", "the next day"),
        ("They exchanged eleven messages during that period.", "count", "that period"),
        ('In that exchange, "pizzas" meant battery packs.', "content_meaning", "In that exchange"),
        ("REYES is the user of that number.", "identity", "that number"),
        ("There were six calls between the two numbers on May 4.", "count", "the two numbers"),
        (
            "Item 1 recorded no other messages after 19:41 on May 4.",
            "absence",
            "no other messages after",
        ),
    ],
)
def test_words_that_point_outside_the_claim_hold_a_claim_of_any_type(
    text: str, kind: str, words: str
) -> None:
    assert words in points_elsewhere(text)
    assert waits(text, kind)


@pytest.mark.parametrize(
    "text",
    [
        "On May 4, 2026, REYES called PETROV at 9:05 p.m.; that night PETROV called back.",
        "Row 1 of Table 1: on 07/07/2026 at 12:41 a.m., TN1 called TN2.",
        "Item 1 has no contacts with any number other than REYES's.",
        "Of (555) 555-0101 and (555) 555-0102, both numbers called Item 1.",
        'REYES wrote "same place, that night" to PETROV on May 4.',
        "The report shows that the account was opened on May 4.",
    ],
)
def test_a_claim_that_gives_what_its_words_point_to_is_not_held_for_them(text: str) -> None:
    assert points_elsewhere(text) == []


@pytest.mark.parametrize(
    ("text", "held"),
    [
        ('By "pizzas" TOBY meant the battery packs.', True),
        ("OKAFOR's text warned FERRO about a buyer.", True),
        ('On May 4, "pizzas" in TOBY\'s message meant the battery packs.', False),
        ('"the shop on Garnet" in the reply meant the garage.', False),
    ],
)
def test_a_meaning_claim_says_which_message(text: str, held: bool) -> None:
    assert names_no_record(text, ClaimType.CONTENT_MEANING) is held


@pytest.mark.parametrize(
    "text",
    [
        "FERRO's text to HALLORAN was sent on 2026-03-13.",
        "FERRO's text to HALLORAN was sent on 13.03.2026.",
        "FERRO's text to HALLORAN was sent on 03 13 2026.",
        "FERRO's text to HALLORAN was sent on 2026-0412.",
        "FERRO's text to HALLORAN was sent on 3.13.2026.",
        'The "TARGET PHONE" texted HALLORAN on March 13, 2026.',
        "FERRO's text to TARGET_PHONE was sent on March 13.",
        'The message went to "SUBJECT-1" on March 13.',
    ],
)
def test_a_date_in_digits_or_a_label_is_not_an_anchor(text: str) -> None:
    """Claude review on #301: dates and the document's own labels named no record."""
    assert names_no_record(text, ClaimType.COMMUNICATION)


@pytest.mark.parametrize(
    "text",
    [
        "FERRO's text to HALLORAN was sent at 1405 hours on March 13.",
        "FERRO's text to HALLORAN was sent at 14h05 on March 13.",
        "FERRO's text to HALLORAN was sent at 10 a. m. on March 13.",
        "FERRO sent HALLORAN the voice note PTT-20260313-WA0004.opus.",
        "FERRO sent HALLORAN the recording call_0313.m4a.",
        "FERRO called 555-0122 on March 13.",
        "FERRO called 2125550122 on 3/13/26.",
        "FERRO called +44 20 7946 0958 on 13 March 2026.",
        "FERRO wrote to ironmonger_77 on March 13.",
    ],
)
def test_more_ways_a_claim_names_its_record(text: str) -> None:
    assert not names_no_record(text, ClaimType.TIMING)
