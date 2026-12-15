"""core/claims/guard.py: which proposed claims Accept all leaves for one-by-one decisions."""

import pytest

from core.claims.guard import names_no_record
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
        "Item 1 placed a call to +1 (212) 555-0122.",
        "Item 1 recorded 13 Telegram messages between PETROV and @northstar.",
        "The TARGET PHONE sent thisisdfirtwo@gmail.com the image IMG_20211123_095432.webp.",
        "SUBJECT-1 sent the picture as threema-20221125-075404413.jpg at about 9 p.m.",
    ],
)
def test_a_quote_time_number_account_or_file_name_is_an_anchor(text: str) -> None:
    assert not names_no_record(text, ClaimType.COMMUNICATION)


def test_counts_and_other_types_are_never_held() -> None:
    text = "The COURIER sent the BURNER five text messages."
    assert not names_no_record(text, ClaimType.COUNT)
    assert not names_no_record("PETROV is the user of Item 1.", ClaimType.IDENTITY)
    assert names_no_record(text, ClaimType.COMMUNICATION)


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
        "FERRO called 555-0122.",
        "FERRO called 2125550122.",
        "FERRO called +44 20 7946 0958.",
        "FERRO wrote to ironmonger_77 on March 13.",
    ],
)
def test_more_ways_a_claim_names_its_record(text: str) -> None:
    assert not names_no_record(text, ClaimType.TIMING)
