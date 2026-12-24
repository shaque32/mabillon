"""The day an account is on, when a later paragraph leaves it out (core/claims/places.py)."""

from __future__ import annotations

import pytest

from core.claims import places, written
from tests.test_claim_places import _pick

BOXES = "On January 16, 2026, three collection boxes on Harbeck Avenue were emptied."
DEPOSIT = "On January 20, 2026, at 4:47 p.m., the check was deposited at a credit union."


@pytest.mark.parametrize(
    ("rows", "day"),
    [
        ((DEPOSIT, "At 4:27 p.m., before the deposit, VANN texted ROSS."), "January 20, 2026"),
        # an account of another day stands between
        (
            (DEPOSIT, BOXES, "At 4:27 p.m., before the deposit, VANN texted ROSS."),
            "January 20, 2026",
        ),
        (
            (
                BOXES,
                "The phone is a black Pixel.",
                "VANN called ROSS the night the boxes were emptied.",
            ),
            "January 16, 2026",
        ),
        (
            (BOXES, "The phone is VANN's.", "At 9:40 p.m. that evening, VANN called."),
            "January 16, 2026",
        ),
        (
            (BOXES, "The phone is VANN's.", "That same day, at 1:40 p.m., VANN called ROSS."),
            "January 16, 2026",
        ),
        (
            (
                "Three searches were made on 11 November 2025 between 22:40 and 22:58.",
                "A quarter of an hour after those searches, at 23:13, an email was sent.",
            ),
            "11 November 2025",
        ),
    ],
)
def test_the_day_is_sent_when_the_paragraphs_own_words_tie_it(rows, day):
    got = _pick(*rows)
    assert got is not None and got.kind == "date" and got.day == day


@pytest.mark.parametrize(
    "rows",
    [
        # times that only follow a dated paragraph
        (BOXES, "The phone is VANN's.", "At 9:40 p.m. VANN called ROSS."),
        ("On May 4, 2026, agents searched the cabin.", "In one photograph the clock reads 6:52."),
        # someone else
        (
            "On May 4, 2026, at 6:30 p.m., HARGROVE was robbed at the stop.",
            "Another rider, NASSER, got off the bus at 7:05 p.m.",
        ),
        # two such days
        (DEPOSIT, "On May 4, 2026, a deposit was refused.", "Before the deposit, he called ROSS."),
        (BOXES, DEPOSIT, "That same day, at 9:40 p.m., VANN called ROSS."),
        # the account moved on, or the words name another day
        (BOXES + " Two days later VANN left.", "That evening, at 9:40 p.m., VANN called ROSS."),
        (BOXES, "The day after the boxes were emptied, at 9:40 p.m., VANN called ROSS."),
        # past midnight
        (
            "On May 4, 2026, at 11:10 p.m., VANN met ROSS.",
            "That same night, at 1:20 a.m., he left.",
        ),
        # the day of the work on the phone
        ("On May 4, 2026, the phone was examined.", "That day, at 9:40 p.m., VANN called ROSS."),
    ],
)
def test_no_day_is_sent_when_another_may_be_meant(rows):
    assert _pick(*rows) is None


def test_a_time_that_also_stands_in_another_dated_table_gets_no_day():
    table = (None, "Date | Time | Message\nJan. 22 | 9:15 p.m. | got 30")
    last = "After the deposit came the 9:15 p.m. message."
    assert _pick(DEPOSIT, last) is not None
    assert _pick(DEPOSIT, table, last) is None


def test_dates_written_day_first_are_read():
    keys = [d.key for d in places._days("From 3 and 4 May 2026 to 11 Nov. 2025, not May 9, 2026.")]
    assert keys == [(5, 3, 2026), (5, 4, 2026), (11, 11, 2025), (5, 9, 2026)]
    assert places._days('He wrote "see u 4 May 2026".') == []


def test_a_claim_may_turn_a_day_first_date_around_but_not_change_it():
    para = "A call was made on 11 November 2025."
    assert list(written._dates("A call was made on November 11, 2025.", para)) == []
    assert list(written._dates("A call was made on 12 November 2025.", para)) == ["November 12"]
