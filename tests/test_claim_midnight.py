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
        (THREE, "After that call, VANN sent ROSS three messages."),
        (THREE, "The second call came at 4:10 p.m."),
        (UNTIMED, "At 3:35 p.m., after the robbery, VANN texted ROSS."),
        (f"On {D}, at 1712 hours, ROSS called VANN.", "At 1730 hours, VANN called him."),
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
        # from 6 p.m. on each sentence gives a time
        "Once the bar closed, VANN texted ROSS.",
        "When VANN finished his shift, he texted ROSS.",
        "At 9:35 p.m. ROSS called VANN again. VANN later confirmed by text.",
        "After that call, VANN texted ROSS.",
    ],
)
def test_from_the_evening_on_each_sentence_gives_a_time(own) -> None:
    assert _kept(NINE, own, D) is None


@pytest.mark.parametrize(
    "told",
    [
        "Ten minutes after that call",
        "Ten minutes after the 3:10 p.m. call",
        "At 3:19 p.m., nine minutes after that call",
        "Half an hour later",
        "Within a few seconds",
        "After 10800s",
        "After 9,900 seconds",
        "After 185m",
        "After 175m 10s",
        "After a call of 175:10",
        "After a call of 2:55:10",
        "After six calls of 45 minutes each",
        "After six (6) calls. The calls lasted 80 minutes. Then",
        "After several calls. The calls lasted 80 minutes. Then",
        "After ten\n45-minute calls",
        "After a call every five minutes",
        "After six calls an hour apart",
        "After hourly calls",
    ],
)
def test_a_length_of_any_kind_leaves_no_day(told) -> None:
    assert _kept(THREE, f"{told} VANN texted ROSS.", D) is None
    assert _kept(THREE, "After that call, VANN texted ROSS.", D, f"{told} VANN left.") is None


@pytest.mark.parametrize("own", ["At 12:40 a.m., VANN texted ROSS.", "At 9:54 a.m., VANN left."])
@pytest.mark.parametrize("before", ["", "The bar opens at 9:00 a.m. "])
def test_with_no_time_beside_the_date_none_before_noon(own, before) -> None:
    assert _kept(before + UNTIMED, own, D) is None
    assert _kept(UNTIMED, "At 6:03 p.m., ROSS called VANN.", D, "At 12:14 a.m., ROSS left.") is None
    assert _kept(UNTIMED, "At 2:40 p.m., VANN texted ROSS.", D) == D


@pytest.mark.parametrize(
    "own",
    [
        "Shortly before the 12:20 a.m. call, VANN texted ROSS.",
        "Before that call, VANN texted ROSS.",
        "VANN texted ROSS before that call.",
        "VANN texted ROSS until the 12:20 a.m. call.",
        "VANN sent ROSS a text ahead of that call.",
        "The 12:20 a.m. call followed a text from VANN to ROSS.",
    ],
)
def test_what_is_told_as_before_the_small_hours_gets_no_day(own) -> None:
    assert _kept(f"On {D}, at 12:20 a.m., ROSS called VANN.", own, D) is None
    six = own.replace("12:20", "6:00")
    assert _kept(f"On {D}, at 6:00 a.m., ROSS called VANN.", six, D) is None
    assert _kept(f"On {D}, at 9:20 a.m., ROSS called VANN.", own.replace("12:20", "9:20"), D) == D
