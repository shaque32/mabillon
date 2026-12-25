"""A date and a call length are read only when they are the claim's own (filler 37).

"After the date of June 2, 2026, X wrote ..." was read as June 2 itself and came out Supported on a
message of that day, with no reviewer; "on the phone seized on June 2" was read as the message's
day and contradicted one of June 5; "which rang for two minutes" contradicted a call that was
never answered (review of PR 394, 2026-12-25).
"""

from __future__ import annotations

import re
from datetime import datetime

import pytest

from core.audit.assumption_filler import Reject, check_window, duration_range
from core.audit.own_date import another_acts_date
from core.audit.own_length import another_length

DATE = re.compile(r"June 2(?:, 2026)?|June 2026")


def other(text: str, **kw) -> str | None:
    m = DATE.search(text)
    assert m is not None
    return another_acts_date(re.sub('"[^"]*"', lambda q: " " * len(q[0]), text), *m.span(), **kw)


SAID = 'REYES wrote "need 2 more" on Viber'


@pytest.mark.parametrize(
    "text",
    [
        # the words that set the act before, after or beside the date
        f"After the date of June 2, 2026, {SAID}.",
        f"Before the day of June 2, 2026, {SAID}.",
        f"Prior to the date of June 2, 2026, {SAID}.",
        f"Before the June 2, 2026 contact, {SAID}.",
        f"Before the June 2026 contact, {SAID}.",
        f"Prior to their contact on June 2, 2026, {SAID}.",
        f"Ahead of the June 2, 2026 raid, {SAID}.",
        f"The day after the robbery on June 2, 2026, {SAID}.",
        f"Three days after the call of June 2, 2026, {SAID}.",
        f"After Owner was arrested on June 2, 2026, {SAID}.",
        f"After his arrest in Miami, Florida on June 2, 2026, {SAID}.",
        f"Beginning in June 2026, {SAID}.",
        f"On or about the date of June 2, 2026, {SAID}.",
        f"Ahead of the morning at 9:00 p.m. on June 2, 2026, {SAID}.",
        f"Close to the morning at 9:00 p.m. on June 2, 2026, {SAID}.",
        f"About the morning at 9:00 p.m. on June 2, 2026, {SAID}.",
        f"Close to a call on June 2, 2026, {SAID}.",
        f"Close to when Owner called DIAZ on June 2, 2026, {SAID}.",
        f"Weeks from the call on June 2, 2026, {SAID}.",
        f"Opposite the June 2, 2026 call, {SAID}.",
        f"From the June 2, 2026 message, {SAID}.",
        f"Separate from the June 2, 2026 call, {SAID}.",
        f"From the call on June 2, 2026, {SAID}.",
        f"Around the evening of June 2, 2026, {SAID}.",
        f"Near the date of June 2, 2026, {SAID}.",
        f"About their contact on June 2, 2026, {SAID}.",
        f"In the week that began on June 2, 2026, {SAID}.",
        # another act's date, or another record's
        f"On the phone seized on June 2, 2026, {SAID}.",
        f"On the tablet received on June 2, 2026, {SAID}.",
        f"Arrested on June 2, 2026, {SAID}.",
        f"In reply to the message of June 2, 2026, {SAID}.",
        f"In reply to the message sent on June 2, 2026, {SAID}.",
        f"In response to the June 2, 2026 message, {SAID}.",
        f"Contrary to the June 2, 2026 call, {SAID}.",
        'REYES, who was arrested on June 2, 2026, wrote "need 2 more" on Viber.',
        'The man who called on June 2, 2026 wrote "need 2 more" on Viber.',
        "REYES forwarded the photo sent on June 2, 2026.",
        f"{SAID} about a delivery on June 2, 2026.",
        f"{SAID} to a man arrested on June 2, 2026.",
        f"{SAID} after the shooting on June 2, 2026.",
        # another clause, with its own act
        f"Although Owner called DIAZ on June 2, 2026, {SAID}.",
        f"If Owner texted DIAZ on June 2, 2026, {SAID}.",
        # the act came on a later day
        "On June 2, 2026, REYES was arrested and two days later wrote to DIAZ.",
        "On June 2, 2026, REYES was arrested, and the next day he wrote to DIAZ.",
        "On June 2, 2026, REYES was arrested and later wrote to DIAZ.",
    ],
)
def test_a_date_that_is_not_the_acts_own_is_not_read(text):
    assert other(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        f"On June 2, 2026, {SAID}.",
        f"On Tuesday, June 2, 2026, {SAID}.",
        f"At about 9:05 p.m. on June 2, 2026, {SAID}.",
        f"On the evening of June 2, 2026, {SAID}.",
        f"On the day of June 2, 2026, {SAID}.",
        f"Shortly before 9:05 p.m. on June 2, 2026, {SAID}.",
        f"After 9 a.m. and before 5 p.m. on June 2, 2026, {SAID}.",
        f"About three minutes later, at 9:05 p.m. on June 2, 2026, {SAID}.",
        f"After the raid, on June 2, 2026, {SAID}.",
        f"On June 2, 2026, after the raid, {SAID}.",
        f"On June 2, 2026, at 9:05 p.m., two days after the raid, {SAID}.",
        f"On June 2, 2026, moments later, {SAID}.",
        f"Records show that on June 2, 2026, {SAID}.",
        f"In a message sent on June 2, 2026, {SAID}.",
        f"In June 2026, {SAID}.",
        f"{SAID} on June 2, 2026.",
        f"{SAID} at 9:05 p.m. on June 2, 2026.",
        "The records hold a LINE message received by the TARGET PHONE on June 2, 2026.",
        "Between REYES and DIAZ there were four calls on June 2, 2026.",
        f"From 9 p.m. to 11 p.m. on June 2, 2026, {SAID}.",
        "For the day of June 2, 2026, the log shows no calls between REYES and DIAZ.",
        "When REYES called DIAZ on June 2, 2026, DIAZ answered.",
        f"In a message REYES sent DIAZ on June 2, 2026, {SAID}.",
        "REYES texted DIAZ on June 2, 2026, and DIAZ replied.",
        "PETROV's text to REYES about the barn code was sent on June 2, 2026.",
        "The message REYES sent on June 2, 2026 said so.",
        "Sent on June 2, 2026, the message from REYES said so.",
        "The TARGET PHONE logged five FaceTime video calls on June 2, 2026.",
        "The TARGET PHONE had no communication of any kind with (212) 555-0144 on June 2, 2026.",
        "The message from orlov.detailing to jr.parts.nyc was sent on June 2, 2026.",
        "SUBJECT-1 went home. On June 2, 2026, SUBJECT-1 called SUBJECT-2.",
    ],
)
def test_the_acts_own_date_is_read(text):
    assert other(text) is None


def test_an_open_or_a_two_ended_range_keeps_its_own_word():
    text = "There were no calls between PETROV and REYES before June 2, 2026."
    assert other(text) is not None and other(text, open_end=True) is None
    # never past another noun: before the contact is not before the day
    text = "There were no calls between PETROV and REYES before the June 2, 2026 meeting."
    assert other(text, open_end=True) is not None
    text = "Beginning on June 2, 2026 and ending on June 9, 2026, there were no calls."
    assert other(text) is not None and other(text, ranged=True) is None


CALLED = "On June 2, 2026, at 12:00 p.m., Item 1 called (212) 555-0199"


@pytest.mark.parametrize(
    "rest",
    [
        ", which rang for two minutes.",
        ", waited for two minutes and hung up.",
        " and was on hold for two minutes.",
        " and hung up after two minutes.",
        " for two minutes and another three minutes.",
        " for two minutes until someone picked up.",
        " for two minutes, with no answer.",
        ", and a two minute voicemail was left.",
        " and left a voicemail lasting two minutes.",
        ". The meeting lasted two minutes.",
        " while driving for two minutes.",
        " and let it ring for two minutes.",
        ", and the ringing lasted two minutes.",
    ],
)
def test_a_length_that_is_not_the_calls_is_not_read(rest):
    words = "two minute" if "two minute v" in rest else "two minutes"
    with pytest.raises(Reject):
        duration_range(words, CALLED + rest)


@pytest.mark.parametrize(
    "rest",
    [
        " for two minutes.",
        " and spoke for two minutes.",
        ", and they talked for two minutes.",
        ". The call lasted two minutes.",
        ". It lasted two minutes.",
        ". The call connected and lasted two minutes.",
        " and stayed on the line for two minutes.",
        " on a call of two minutes.",
        " in a call lasting two minutes, from Item 2.",
    ],
)
def test_the_calls_own_length_is_read(rest):
    assert duration_range("two minutes", CALLED + rest) == (120, 179)


def test_a_length_before_the_word_for_the_call_is_the_calls():
    assert another_length("Item 1 had a ", " call with REYES.") is None
    assert another_length("Item 1 had a ", " phone call with REYES.") is None
    assert another_length("Item 1 left a ", " voicemail for REYES.") is not None


@pytest.mark.parametrize(
    ("words", "logged"),
    [
        ("just over ten seconds", (10, 13, 15, 20)),
        ("a little over five seconds", (5, 7, 8)),
        ("just over 30 seconds", (30, 39, 40)),
        ("just under 30 seconds", (20, 29)),
    ],
)
def test_a_short_length_beside_its_number_is_not_contradicted(words, logged):
    lo, hi = duration_range(words)
    assert all(lo <= s <= hi for s in logged)


@pytest.mark.parametrize("template", ["record_time", "message_count", "no_contact"])
@pytest.mark.parametrize(
    ("lead", "words", "end"),
    [
        ("After the date of June 2, 2026", "June 2, 2026", (6, 3)),
        ("On the phone seized on June 2, 2026", "on June 2, 2026", (6, 3)),
        ("On June 2, 2026 and until his arrest", "On June 2, 2026", (6, 3)),
        ("On June 2, 2026 as well as June 5", "On June 2, 2026", (6, 3)),
        ("In June 2026 and in the summer", "In June 2026", (7, 1)),
        ("Before the June 2026 contact", "June 2026", (7, 1)),
    ],
)
def test_no_checked_range_is_made_from_such_a_date(template, lead, words, end):
    first = datetime(2026, 6, 1 if end == (7, 1) else 2)
    with pytest.raises(Reject):
        check_window(first, datetime(2026, *end), words, f"{lead}, {SAID}.", "", template)
    own = "In June 2026" if end == (7, 1) else "On June 2, 2026"
    check_window(first, datetime(2026, *end), own, f"{own}, {SAID}.", "", template)
