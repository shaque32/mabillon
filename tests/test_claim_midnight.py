"""No paragraph takes an earlier one's day once a midnight may lie between the two
(core/claims/days.py `_past_a_midnight`): every time is read in the order it is told."""

from __future__ import annotations

import pytest

from tests.test_claim_days import _kept

D = "March 5, 2026"
NINE = f"On {D}, at 9:20 p.m., ROSS called VANN."
THREE = f"On {D}, at 3:10 p.m., ROSS called VANN."
UNTIMED = f"On {D}, officers responded to a robbery at the bar."


@pytest.mark.parametrize(
    "own",
    [
        # a length counted from a time named beside it, on or back
        "Three hours after the 9:20 p.m. call, VANN texted ROSS.",
        "Thirty minutes after the 11:50 p.m. call, VANN texted ROSS.",
        "VANN texted ROSS an hour after the 11:30 p.m. call.",
        # told as after a late time, with no time of its own
        "At 11:55 p.m. ROSS called VANN again. Soon after that call VANN texted ROSS.",
        "At 11:55 p.m. ROSS called VANN again, and then VANN texted ROSS.",
        "Shortly after the 11:50 p.m. call, VANN texted ROSS.",
        "VANN answered the 11:50 p.m. call with a text.",
        "At 11:50 p.m. ROSS called VANN. VANN met ROSS at the lot.",
        "At 11:50 p.m. ROSS called VANN, who called LUNA.",
        "Having called ROSS at 11:55 p.m., VANN texted LUNA.",
        "VANN texted LUNA after ROSS called at 11:55 p.m.",
        # a length that says how long, or who came first, and not when
        "At 11:55 p.m. ROSS called VANN again. ROSS arrived at the lot ten minutes before VANN.",
        "At 10:40 p.m., VANN texted ROSS. ROSS arrived at the motel two hours before LUNA.",
        "At 11:50 p.m. ROSS called VANN again. VANN met LUNA and they spoke for five minutes.",
        "At 11:50 p.m. ROSS called VANN, who then drove to the lot and waited five minutes.",
        "At 11:55 p.m. ROSS called VANN. The call lasted two minutes and VANN then drove off.",
        # the time of the record named, not of what is told
        "VANN replied to ROSS's message of 11:55 p.m.",
        "In response to the message sent at 11:55 p.m., VANN drove to the lot.",
        # lengths that follow one another, or are not read in full
        "At 9:30 p.m. ROSS called VANN. The call lasted 2:55:10.",
        "At 9:30 p.m. ROSS called VANN. The call lasted 9,900 seconds.",
        "A couple of hours later VANN texted ROSS.",
        # noon or midnight, morning or evening
        "At 12:15, VANN texted ROSS.",
        "At 12:59, VANN texted ROSS.",
        "At 10:15, VANN texted ROSS.",
        "At 09:55, VANN texted ROSS.",
        # any time from 10 p.m. on, whatever is said of it
        "At 10:00 p.m., VANN texted ROSS.",
        "Forty minutes later, VANN texted ROSS.",
        "VANN slept from 9:40 p.m. to 10:30 p.m.",
        # an earlier time told later
        "At 9:00 a.m. ROSS called VANN again.",
        "At 4:10 p.m. ROSS called VANN again.",
        "At 4:10 p.m., ROSS called VANN and they spoke for two minutes before hanging up.",
        "At 4:10 p.m., VANN asked ROSS what had happened that night.",
        "At 4:10 p.m., VANN texted LUNA about that night.",
    ],
)
def test_no_day_once_a_midnight_may_have_passed(own) -> None:
    assert _kept(NINE, own, D) is None


def test_no_day_when_no_time_shows_which_clock_is_meant() -> None:
    source = f"On {D}, at 09:47, ROSS called VANN."
    assert _kept(source, "At 12:19, VANN texted ROSS.", D) is None


def test_no_day_when_a_length_leads_back_past_midnight() -> None:
    source = f"On {D}, at 2:15 a.m., ROSS called VANN."
    assert _kept(source, "Three hours before the 2:15 a.m. call, VANN texted ROSS.", D) is None


def test_a_night_told_between_two_mornings_counts() -> None:
    source = f"On {D}, at 9:00 a.m., ROSS called VANN."
    between = ("At 9:00 p.m. VANN texted ROSS.", "At 9:30 a.m. ROSS answered.")
    assert _kept(source, "At 10:30 p.m. ROSS called VANN again.", D, *between) is None
    source = f"On {D}, at 9:00 p.m., ROSS called VANN. At 8:00 a.m. VANN texted ROSS."
    assert _kept(source, "At 10:00 p.m. ROSS called VANN.", D) is None


def test_a_length_counts_from_the_latest_time() -> None:
    source = f"On {D}, at 8:00 p.m., ROSS met VANN. At 11:30 p.m., ROSS called VANN."
    own = "An hour after that call, VANN texted ROSS about the 8:00 p.m. meeting."
    assert _kept(source, own, D) is None


@pytest.mark.parametrize(
    ("source", "own"),
    [
        (
            "at 5:00 p.m., ROSS met VANN. At 9:50 p.m., ROSS called VANN.",
            "VANN texted ROSS about the 5:00 p.m. meeting three hours after that call.",
        ),
        (
            "at 1:10 a.m., ROSS called VANN. At 9:00 a.m., the two men met.",
            "Two hours before that call, VANN had texted ROSS about the 9:00 a.m. meeting.",
        ),
        (
            "at 4:30 p.m., ROSS called VANN.",
            "At 5:00 p.m., VANN drove four hours to Tacoma and waited four hours before he texted.",
        ),
        (
            "at 5:00 p.m., VANN drove four hours to Tacoma and waited four hours for ROSS.",
            "VANN texted ROSS after that wait.",
        ),
        ("at 5:20 p.m., ROSS called VANN. The call lasted 2:55:10.", "VANN texted ROSS after it."),
    ],
)
def test_lengths_add_up_from_the_latest_time_and_back_from_the_earliest(source, own) -> None:
    assert _kept(f"On {D}, {source}", own, D) is None


def test_every_sentence_of_the_dated_paragraph_counts() -> None:
    own = "After the 9:20 p.m. call, during that meeting, VANN texted ROSS."
    source = f"{NINE} Three hours later VANN met ROSS. ROSS was arrested on May 9, 2026."
    assert _kept(source, own, D) is None


@pytest.mark.parametrize("day", ["9MAR2026", "09MAR26", "9 MAR2026", "MAR9", "3.9.2026"])
def test_a_day_written_without_spaces_counts(day) -> None:
    source = f"On {D}, at 3:20 p.m., ROSS called VANN."
    own = "At 4:40 p.m. ROSS called VANN again."
    assert _kept(source, own, D, f"On {day} ROSS called VANN.") is None
    assert _kept(source, own, D, "ROSS lived with VANN.") == D


@pytest.mark.parametrize(
    ("source", "own"),
    [
        (NINE, "At 9:50 p.m. ROSS called VANN again."),
        (THREE, "Ten minutes after that call, VANN texted ROSS."),
        (THREE, "Ten minutes after the 3:10 p.m. call, VANN sent ROSS three messages."),
        (THREE, "At 3:35 p.m. ROSS called VANN. The call lasted two minutes. VANN then left."),
        (UNTIMED, "At 3:35 p.m., ten minutes after the robbery, VANN texted ROSS."),
        (f"On {D}, at 1712 hours, ROSS called VANN.", "At 1730 hours, VANN called for 9 minutes."),
        (f"On {D}, at 21:20, ROSS called VANN.", "At 21:55, VANN texted ROSS."),
        (f"On {D}, at 13:20, ROSS called VANN.", "Earlier that day, at 12:15, VANN texted ROSS."),
        (f"On {D}, at 0920 hours, ROSS called VANN.", "At 1215 hours, VANN texted ROSS."),
        (f"On {D}, at 9:20 a.m., ROSS called VANN.", "At 4:10 p.m. VANN texted ROSS."),
        (NINE, "Earlier that day, at 4:10 p.m., VANN texted ROSS."),
        (NINE, "VANN texted ROSS at 4:10 p.m. that day."),
    ],
)
def test_a_day_that_no_midnight_can_part_is_kept(source, own) -> None:
    assert _kept(source, own, D) == D


@pytest.mark.parametrize(
    "own",
    [
        # from 6 p.m. on: no length at all, and a time in every sentence
        "Five minutes later, at 9:25 p.m., ROSS called VANN again.",
        "Ten minutes after that call, VANN texted ROSS.",
        "At 9:35 p.m. ROSS called VANN. The call lasted two minutes.",
        "Once the bar closed, VANN texted ROSS.",
        "When VANN finished his shift, he texted ROSS.",
        "At 9:35 p.m. ROSS called VANN again. VANN later confirmed by text.",
        "At 9:35 p.m. ROSS called VANN again. VANN then slept for 10800s.",
    ],
)
def test_from_the_evening_on_each_sentence_gives_a_time_and_none_a_length(own) -> None:
    assert _kept(NINE, own, D) is None


@pytest.mark.parametrize(
    "own",
    [
        f"After {x} VANN texted ROSS."
        for x in (
            "10800s,",
            "9,900 seconds,",
            "185m,",
            "175m 10s,",
            "a call of 175:10,",
            "six calls of 45 minutes each,",
            "ten 45-minute calls,",
            "several calls of 50 minutes,",
            "a call every five minutes,",
            "six calls an hour apart,",
        )
    ]
    + ["VANN made six calls. The calls lasted 80 minutes. VANN then texted ROSS."],
)
def test_by_day_a_length_not_read_in_full_or_told_of_many_things_leaves_no_day(own) -> None:
    assert _kept(THREE, own, D) is None


@pytest.mark.parametrize(
    "own",
    [
        "At 12:40 a.m., VANN texted ROSS.",
        "At 9:54 a.m., VANN texted ROSS.",
        "Two hours after the robbery, at 2:40 p.m., VANN texted ROSS.",
    ],
)
def test_with_no_time_beside_the_date_none_before_noon_and_no_hour(own) -> None:
    assert _kept(UNTIMED, own, D) is None
    between = "At 12:14 a.m., ROSS answered."
    assert _kept(UNTIMED, "At 6:03 a.m., ROSS called VANN.", D, between) is None
