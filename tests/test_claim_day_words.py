"""Words of time and of doubt around a date or a clock time (core/claims/day_words.py), and what
the times themselves show (core/claims/days.py)."""

from __future__ import annotations

import pytest

from tests.test_claim_days import _answer, _found, _kept

TEXT = "On Monday, May 4, 2026, at 3:10 p.m., VANN texted ROSS."
CALL = "At 3:40 p.m., after that text, ROSS called VANN."
DAY = "May 4, 2026"


@pytest.mark.parametrize(
    "said",
    [
        "Possibly on May 4, 2026, VANN texted ROSS.",
        "Potentially on May 4, 2026, VANN texted ROSS.",
        "PERHAPS ON May 4, 2026, VANN TEXTED ROSS.",
        "Ca. May 4, 2026, VANN texted ROSS.",
        "Judging by the weather, on May 4, 2026, VANN texted ROSS.",
        "By ROSS's reckoning, on May 4, 2026, VANN texted ROSS.",
        "If memory serves, on May 4, 2026, VANN texted ROSS.",
        "On the cusp of May 4, 2026, VANN texted ROSS.",
        "Hard upon May 4, 2026, VANN texted ROSS.",
        "Rather than on May 4, 2026, VANN texted ROSS on some other day.",
        "On May 4, 2026, give or take, VANN texted ROSS.",
        "On May 4, 2026, near enough, VANN texted ROSS.",
        "On May 4, 2026, most likely, VANN texted ROSS.",
        "On May 4, 2026 at the outside, VANN texted ROSS.",
        "On May 4, 2026 et al., VANN texted ROSS.",
        "VANN may have texted ROSS on May 4, 2026.",
        "VANN is believed to have texted ROSS on May 4, 2026.",
        "VANN hoped to text ROSS on May 4, 2026.",
        "VANN was due to text ROSS on May 4, 2026.",
        "VANN texted ROSS on May 4, 2026, I believe.",
        "VANN texted ROSS on May 4, 2026, subject to correction.",
        "VANN texted ROSS on May 4, 2026, sources vary.",
        "VANN texted ROSS on May 4, 2026. That date is a guess.",
    ],
)
def test_a_date_given_with_a_doubt_is_no_day(said):
    assert _kept(said, CALL, DAY) is None


@pytest.mark.parametrize(
    "said",
    [
        "On the eve of that text, at 3:40 p.m., ROSS called VANN.",
        "The morrow, at 3:40 p.m., ROSS called VANN.",
        "On the ides, at 3:40 p.m., ROSS called VANN.",
        "On Yom Kippur, at 3:40 p.m., ROSS called VANN.",
        "At Eid, at 3:40 p.m., ROSS called VANN.",
        "On their second visit, at 3:40 p.m., ROSS called VANN.",
        "On his return, at 3:40 p.m., ROSS called VANN.",
        "During the trial, at 3:40 p.m., ROSS called VANN.",
        "In due course, at 3:40 p.m., ROSS called VANN.",
        "Long after that text, at 3:40 p.m., ROSS called VANN.",
        "After sleeping on it, at 3:40 p.m., ROSS called VANN.",
        "Come sunup, at 3:40 p.m., ROSS called VANN.",
        "ROSS next called VANN at 3:40 p.m.",
        "ROSS called VANN at 3:40 p.m. on the morrow.",
        "At 3:40 p.m., the Sabbath, ROSS called VANN.",
        # a habit
        "Usually at 3:40 p.m., ROSS called VANN.",
        "USUALLY AT 3:40 P.M., ROSS CALLED VANN.",
        "Rain or shine, at 3:40 p.m., ROSS called VANN.",
        "True to form, at 3:40 p.m., ROSS called VANN.",
        "As was his way, at 3:40 p.m., ROSS called VANN.",
        "Midterm ROSS called VANN at 3:40 p.m.",
        "ROSS would call VANN at 3:40 p.m.",
        "ROSS religiously called VANN at 3:40 p.m.",
        "ROSS called VANN at 3:40 p.m. like clockwork.",
        "ROSS called VANN at 3:40 p.m. on schedule.",
        "Most of the calls came at 3:40 p.m.",
        "ROSS had a habit. At 3:40 p.m. he called VANN.",
        # not told as done
        "ROSS was to call VANN at 3:40 p.m.",
        "ROSS set an alarm for 3:40 p.m. to call VANN.",
        # with no time at all, the sentence that ties it to the day is read
        "Eventually ROSS called VANN.",
        "ROSS often called VANN after that text.",
    ],
)
def test_words_of_time_that_are_not_listed_give_no_day(said):
    assert _kept(TEXT, said, DAY) is None


@pytest.mark.parametrize(
    "own",
    [
        "At 3:40 p.m. officers saw ROSS hand VANN a bag.",
        "ROSS's phone connected to a tower near the quarry at 3:40 p.m.",
        "The extraction shows that ROSS deleted the thread at 3:40 p.m.",
        "Investigators saw ROSS leave the shop at 3:40 p.m. in a gray van.",
        "Mr. Ross's niece, who kept the books, heard his side of the 3:10 p.m. call.",
        "While VANN was still at the yard, at 3:40 p.m., ROSS called him.",
        "Nine minutes after the robbery, ROSS called VANN.",
        "At 3:40 p.m. ROSS told VANN that he would bring the money.",
        "In reply, at 3:40 p.m., ROSS called VANN.",
        "The night clerk saw ROSS at 3:40 p.m.",
    ],
)
def test_plain_telling_costs_no_day(own):
    assert _kept(TEXT, own, DAY) == "Monday, May 4, 2026"


def test_a_word_the_dated_paragraph_uses_keeps_to_its_day():
    own = "At the picnic, soon after that, VANN phoned a loan company."
    assert _kept("The parish picnic was held on May 4, 2026.", own, DAY) == DAY
    assert _kept("VANN texted ROSS on May 4, 2026.", own, DAY) is None


@pytest.mark.parametrize(
    "source",
    [
        "By chance, on May 4, 2026, VANN texted ROSS.",
        "On May 4, 2026, after a week without a word, VANN texted ROSS.",
        "On May 4, 2026, officers arrested VANN after he texted ROSS.",
        "While walking the trail on May 4, 2026, VANN texted ROSS.",
        "According to the log, on May 4, 2026, VANN texted ROSS.",
    ],
)
def test_words_before_a_certain_date_cost_no_day(source):
    assert _kept(source, CALL, DAY) == DAY


def test_a_week_that_passed_after_the_date_gives_no_day():
    source = "On May 4, 2026, VANN left. After a week without a word he texted ROSS."
    assert _kept(source, CALL, DAY) is None


def test_that_same_weekday_is_the_day_only_when_the_date_falls_on_it():
    day = "Monday, May 4, 2026"
    assert _kept(TEXT, "That same Monday, at 3:40 p.m., ROSS called VANN.", DAY) == day
    assert _kept(TEXT.replace("Monday, ", ""), "Later that Monday, ROSS called VANN.", DAY) == DAY
    for own in (
        "That same Tuesday, at 3:40 p.m., ROSS called VANN.",
        "On Monday, at 3:40 p.m., ROSS called VANN.",
        "The Monday after, at 3:40 p.m., ROSS called VANN.",
        "Before that Monday, at 3:40 p.m., ROSS called VANN.",
        "On that Monday or the next, ROSS called VANN.",
    ):
        assert _kept(TEXT, own, DAY) is None
    own = "That Monday, at 3:40 p.m., ROSS called VANN."
    assert _kept(TEXT, own, DAY, "On May 11, 2026, VANN came back.") is None


BOTH = "On May 4, 2026, at 3:10 p.m., VANN texted ROSS. "


@pytest.mark.parametrize(
    ("other", "own", "want"),
    [
        ("VANN was arrested on May 9, 2026.", "At 3:19 p.m., nine minutes after that text", True),
        ("Item 1 was seized on May 9, 2026.", "Nine minutes after the 3:10 p.m. text", True),
        ("On May 9, 2026, at 4:12 p.m., he did so again.", "Soon after the 3:10 p.m. text", True),
        # the times do not show it, or the other date may be the text's too
        ("VANN was arrested on May 9, 2026.", "At 3:40 p.m., nine minutes after that text", False),
        ("VANN was arrested on May 9, 2026.", "At 3:19 p.m., after that text", False),
        ("VANN was arrested on May 9, 2026.", "At 3:19 p.m., nine minutes after his arrest", False),
        ("He did so again on May 9, 2026.", "At 3:19 p.m., nine minutes after that text", False),
        ("On May 9, 2026, at 3:10 p.m., he did so again.", "Soon after the 3:10 p.m. text", False),
        ("The log was put at May 5, 2026.", "At 3:19 p.m., nine minutes after that text", False),
    ],
)  # fmt: skip
def test_a_second_date_costs_no_day_when_the_times_show_which_is_meant(other, own, want):
    got = _kept(BOTH + other, f"{own}, ROSS called VANN.", DAY)
    assert got == (DAY if want else None)


@pytest.mark.parametrize(
    ("at", "own"),
    [
        ("11:55 p.m.", "Within fifteen minutes of that text, ROSS called VANN."),
        ("11:55 p.m.", "It took ROSS ten minutes to answer that text."),
        ("11:55 p.m.", "ROSS answered that text."),
        ("8:10 p.m.", "Within four hours of that text, ROSS called VANN."),
        ("8:10 p.m.", "Several hours after that text, ROSS called VANN."),
        ("8:10 p.m.", "Two hundred and forty minutes after that text, ROSS called VANN."),
        ("9:50 p.m.", "ROSS called VANN two and a half hours after that text."),
        ("9:50 p.m.", "ROSS called VANN 2h20m after that text."),
        ("9:50 p.m.", "ROSS called VANN 140 min. after that text."),
        ("1:10 a.m.", "Two hours before that text, ROSS called VANN."),
        # a time earlier than the text it answers
        ("11:20 a.m.", "ROSS replied to that text at 9:10 a.m."),
        ("3:10 p.m.", "After that text, at 2:05 p.m., ROSS called VANN."),
        # another zone, or a time nobody can place
        ("06:30 UTC", "At 11:35 p.m. PDT, after that text, ROSS called VANN."),
        ("14:30 UTC", "At 23:35 JST, after that text, ROSS called VANN."),
        ("9:30 p.m.", "At half past one ROSS called VANN."),
    ],
)
def test_no_day_when_a_length_or_a_time_may_cross_midnight(at, own):
    assert _kept(f"On May 4, 2026, at {at}, VANN texted ROSS.", own, DAY) is None


@pytest.mark.parametrize(
    ("at", "own"),
    [
        ("9:50 a.m.", "Two hours later ROSS called VANN."),
        ("5:20 p.m.", "Within ten minutes ROSS called VANN."),
        ("8:20 p.m.", "At 8:05 p.m. that day, before that text, ROSS called VANN."),
        ("1:30 in the afternoon", "At 1:45 p.m. ROSS called VANN."),
        ("3:10 p.m. EST", "At 3:15 p.m. EST ROSS called VANN."),
    ],
)
def test_a_length_or_a_time_within_the_day_costs_no_day(at, own):
    assert _kept(f"On May 4, 2026, at {at}, VANN texted ROSS.", own, DAY) == DAY


def test_a_record_told_of_before_the_date_does_not_take_it():
    report = "The extraction report was signed on May 9, 2026."
    own = "At 3:19 p.m., nine minutes after that voicemail, ROSS called VANN."
    rows = ["On May 4, 2026, at 3:10 p.m., VANN left ROSS a voicemail.", report, own]
    assert _found(rows, _answer(3, 1, DAY, "after that voicemail"))[0] is not None
    got, why = _found(rows, _answer(3, 2, "May 9, 2026", "after that voicemail"))
    assert got is None and why == ["the record it follows is told of before that date"]


def test_a_day_that_passes_in_between_needs_words_that_point_back():
    own = "At 3:40 p.m. ROSS called VANN."
    assert _kept(TEXT, own, DAY, "He left.") is not None
    assert _kept(TEXT, own, DAY, "A week passed.") is None
    assert _kept(TEXT, "After that text ROSS called VANN.", DAY, "A week passed.") is not None


@pytest.mark.parametrize(
    "source",
    [
        "The warrant was signed on May 4, 2026.",
        "Agents seized the phone on May 4, 2026.",
        "ROSS was interviewed on May 4, 2026.",
    ],
)
def test_the_day_of_a_warrant_or_an_arrest_is_not_the_day_of_a_call(source):
    own = "At 3:40 p.m., during the call, ROSS told VANN to wait."
    got, why = _found([source, own], _answer(2, 1, DAY, "during the call"))
    assert got is None and why == ["the date is of something else"]
    own = "At 3:40 p.m. that day, ROSS called VANN."
    assert _found([source, own], _answer(2, 1, DAY, "that day"))[0] is not None
