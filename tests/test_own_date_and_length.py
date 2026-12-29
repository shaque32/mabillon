"""A date and a call length are read only when they are the claim's own (fillers 37 to 39).

"After the date of June 2, 2026, X wrote ..." was read as June 2 itself and came out Supported on a
message of that day, with no reviewer; "on the phone seized on June 2" was read as the message's
day and contradicted one of June 5; "which rang for two minutes" contradicted a call that was
never answered (review of PR 394, 2026-12-25).
"""

from __future__ import annotations

import re
import time
from datetime import datetime

import pytest

from core.audit import plain_sentence
from core.audit.assumption_filler import Reject, check_window, duration_range
from core.audit.own_date import another_acts_date
from core.audit.own_length import another_length

DATE = re.compile(r"June 2026|June 2\b(?:, 2026)?")


def other(text: str, **kw) -> str | None:
    m = DATE.search(text)
    assert m is not None
    return another_acts_date(blanked(text), *m.span(), **kw)


def blanked(text: str) -> str:
    return re.sub('"[^"]*"', lambda q: " " * len(q[0]), text)


def other_length(text: str) -> str | None:
    """`text` holds the length as {}."""
    head, rest = text.split("{}")
    written = f"{head}two minutes{rest}"
    return another_length(blanked(written), len(head), len(head) + len("two minutes"), written)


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
        f"During the trip of June 2, 2026, {SAID}.",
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
        # its own day, perhaps, but not in words code reads
        f"On June 2, 2026, after the raid, {SAID}.",
        f"On June 2, 2026, moments later, {SAID}.",
        f"In a message REYES sent DIAZ on June 2, 2026, {SAID}.",
        "REYES texted DIAZ on June 2, 2026, and DIAZ replied.",
        "The message REYES sent on June 2, 2026 said so.",
        "Sent on June 2, 2026, the message from REYES said so.",
        # a second act, on the other side of the date or of the message (overseer, 2026-12-25)
        f"On June 2, 2026, the lab reported that {SAID}.",
        'On June 2, 2026, I reviewed a Viber message in which REYES wrote "need 2 more".',
        f"On June 2, 2026, DIAZ admitted that {SAID}.",
        'On June 2, 2026, DIAZ deleted the message "need 2 more" that REYES wrote on Viber.',
        'On June 2, 2026, DIAZ read the message "need 2 more" from REYES on Viber.',
        'On June 2, 2026, DIAZ showed a friend the Viber message "need 2 more" from REYES.',
        'On June 2, 2026, DIAZ forwarded the message "need 2 more" that REYES wrote on Viber.',
        f"{SAID} about what happened on June 2, 2026.",
        f"{SAID} about the call on June 2, 2026.",
        f"{SAID} to the number saved on June 2, 2026.",
        f"{SAID} under a picture DIAZ sent on June 2, 2026.",
        f"{SAID} because DIAZ called on June 2, 2026.",
        f"{SAID}, but DIAZ called on June 2, 2026.",
        f"{SAID} and DIAZ called on June 2, 2026.",
        f"{SAID}, then called DIAZ on June 2, 2026.",
        f"{SAID}, and on June 2, 2026 called DIAZ.",
        f"{SAID} to call DIAZ on June 2, 2026.",
        f"DIAZ called on June 2, 2026 and {SAID}.",
        f"DIAZ called on June 2, 2026; {SAID}.",
        f"DIAZ called on June 2, 2026. {SAID}.",
        f"The June 2, 2026 meeting came after {SAID}.",
        "On June 2, 2026, REYES received a call and wrote to DIAZ.",
        "REYES called DIAZ and they spoke again on June 2, 2026.",
        # the act came on a later day
        "On June 2, 2026, REYES was arrested and two days later wrote to DIAZ.",
        "On June 2, 2026, REYES was arrested, and the next day he wrote to DIAZ.",
        "On June 2, 2026, REYES was arrested and later wrote to DIAZ.",
        # the sentence goes on with something else, or tells a state of somebody's
        # and a date in a heading or a cite
        'Report June 2, 2026: REYES wrote "need 2 more".',
        'Report, Tuesday, June 2, 2026: REYES wrote "need 2 more".',
        'Report, Tuesday, June 2, 2026, REYES wrote "need 2 more".',
        'Report, June 2, 2026, REYES wrote "need 2 more".',
        'REYES wrote "need 2 more", and on June 2, 2026 was in Miami.',
        'REYES wrote "need 2 more", then on June 2, 2026 went silent.',
        'REYES wrote "need 2 more", and June 2, 2026 was the drop.',
        'REYES wrote "need 2 more" as DIAZ, on June 2, 2026, slept.',
        'On June 2, 2026 DIAZ was in Miami, and REYES wrote "need 2 more".',
        'On June 2, 2026 DIAZ had a fever, and REYES wrote "need 2 more".',
        'On June 2, 2026 there was a call with DIAZ, and REYES wrote "need 2 more".',
        'On June 2, 2026 DIAZ was in Miami. REYES wrote "need 2 more".',
        'REYES wrote "need 2 more" on Viber (Exhibit 4, June 2, 2026).',
        'REYES wrote "need 2 more" on Viber (June 2, 2026 extraction).',
        'Exhibit 4 (June 2, 2026): REYES wrote "need 2 more".',
        'In Exhibit 4 (June 2, 2026) REYES wrote "need 2 more".',
        'DIAZ, June 2, 2026: REYES wrote "need 2 more".',
        'On June 2, 2026, DIAZ told agents that the message "need 2 more" was from REYES.',
        "Report; June 2, 2026, REYES wrote to DIAZ.",
        "Lab notes of June 2, 2026, REYES wrote to DIAZ.",
        "Lab notes of June 2, 2026. REYES wrote to DIAZ.",
        "REYES wrote to DIAZ [Exhibit 4 (Miami), June 2, 2026].",
        "DIAZ, who read REYES's message, was on June 2, 2026 in Miami.",
        "On June 2, 2026, REYES wrote to DIAZ, then went offline.",
        # what somebody did to a message that was there already
        'On June 2, 2026, DIAZ saved the Viber message "need 2 more" from REYES.',
        'On June 2, 2026, DIAZ forwarded the Viber message "need 2 more" from REYES.',
        'On June 2, 2026, DIAZ answered the Viber message "need 2 more" from REYES.',
        # what the message was about
        f"{SAID} for a call on June 2, 2026.",
        # the word before the date is a time word, and what comes before it is not
        f"During the trip of June 2, 2026, {SAID}.",
    ],
)
def test_a_date_that_is_not_the_acts_own_is_not_read(text):
    assert other(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        f"On June 2, 2026, {SAID}.",
        f"On June 2, 2026, at 9:05 p.m., two days after the raid, {SAID}.",
        f"On Tuesday, June 2, 2026, {SAID}.",
        f"At about 9:05 p.m. on June 2, 2026, {SAID}.",
        f"On the evening of June 2, 2026, {SAID}.",
        f"On the day of June 2, 2026, {SAID}.",
        f"Shortly before 9:05 p.m. on June 2, 2026, {SAID}.",
        f"After 9 a.m. and before 5 p.m. on June 2, 2026, {SAID}.",
        f"About three minutes later, at 9:05 p.m. on June 2, 2026, {SAID}.",
        f"Records show that on June 2, 2026, {SAID}.",
        f"In a message sent on June 2, 2026, {SAID}.",
        f"In June 2026, {SAID}.",
        f"{SAID} on June 2, 2026.",
        f"{SAID} at 9:05 p.m. on June 2, 2026.",
        "The records hold a LINE message received by the TARGET PHONE on June 2, 2026.",
        "Between REYES and DIAZ there were four calls on June 2, 2026.",
        f"From 9 p.m. to 11 p.m. on June 2, 2026, {SAID}.",
        "REYES texted DIAZ during June 2, 2026.",
        "REYES texted DIAZ throughout June 2026.",
        "On June 2, 2026, REYES used the TARGET PHONE to send a Viber message to DIAZ.",
        "On June 2, 2026, REYES called DIAZ, and they spoke for two minutes.",
        "REYES's call to DIAZ on June 2, 2026 began at 9:05 p.m.",
        "On June 2, 2026, both phones logged a call lasting one minute.",
        "The first recorded Viber message from REYES was received on June 2, 2026.",
        'On June 2, 2026, DIAZ received a Viber message sent by REYES that said "need 2 more".',
        "The TARGET PHONE logged five FaceTime video calls on June 2, 2026.",
        "The TARGET PHONE had no communication of any kind with (212) 555-0144 on June 2, 2026.",
        "The message from orlov.detailing to jr.parts.nyc was sent on June 2, 2026.",
        "On June 2, 2026, the TARGET PHONE missed an incoming call from (212) 555-0144.",
        "On June 2, 2026, inclusive, REYES called DIAZ.",
        "REYES spoke to DIAZ by phone at 9:05 p.m. on June 2, 2026 in the Pacific zone.",
        "REYES first contacted DIAZ on June 2, 2026, two days after the seizure.",
        "REYES had no contact with DIAZ on Telegram or SMS on June 2, 2026.",
        'REYES wrote "need 2 more" on Viber (June 2, 2026, at 9:05 p.m.).',
        'REYES texted DIAZ on June 2, 2026: "need 2 more".',
        'On Tuesday, June 2, 2026, REYES wrote "need 2 more".',
        'At 9:05 p.m., on Tuesday, June 2, 2026, REYES wrote "need 2 more".',
        'On the evening of Tuesday, June 2, 2026, REYES wrote "need 2 more".',
        'Tuesday, June 2, 2026: REYES wrote "need 2 more".',
        "The log records its call to (212) 555-0144 at 5:40 p.m. on Tuesday, June 2, 2026.",
        'REYES wrote "need 2 more" on Viber (June 2, 2026).',
        'June 2, 2026: REYES wrote "need 2 more".',
        "REYES and DIAZ had four calls on June 2, 2026, three of them placed by REYES.",
        "On June 2, 2026, there were three calls between REYES and DIAZ.",
        "Texts were exchanged between REYES and DIAZ on June 2, 2026.",
        'REYES\'s June 2, 2026 iMessage, "need 2 more", told DIAZ that he was busy.',
        'That day, June 2, 2026, REYES wrote "need 2 more".',
        'On Thanksgiving morning, June 2, 2026, REYES wrote "need 2 more".',
    ],
)
def test_the_acts_own_date_is_read(text):
    assert other(text) is None


@pytest.mark.parametrize(
    "text",
    [
        # claims the later guards are tested on with this rule off (`any_date_or_length`)
        'The Telegram message of June 2, 2026, "need 2 more", shows that DIAZ sold drugs.',
        'On June 2, 2026, REYES instructed DIAZ by Telegram to hide the car, writing "now".',
        'On June 2, 2026, REYES threatened DIAZ by text: "need 2 more".',
        "On June 2, 2026, about six minutes later, at about 9:00 p.m., REYES called DIAZ.",
        "On June 2, 2026, while driving, REYES wrote to DIAZ.",
        "REYES called DIAZ on June 2, 2026 at the same moment DIAZ placed a call.",
        'On June 2, 2026, REYES texted DIAZ "its done," which shows the job was finished.',
        "On June 2, 2026, REYES wrote to DIAZ, and DIAZ read it within a minute.",
        "On June 2, 2026, REYES and DIAZ exchanged messages, and REYES wrote to him.",
        "The call at 9:00 p.m. on June 2, 2026 was with DIAZ, whom REYES also phones.",
    ],
)
def test_a_claim_that_tells_two_acts_stays_unread(text):
    assert other(text) is not None


def test_a_long_heading_of_times_is_read_in_time():
    # each "p.m." and comma may be read two ways, which once doubled the work every time
    began = time.monotonic()
    assert other("at 9:05 p.m., " * 40 + f"Zed, June 2, 2026: {SAID}.") is not None
    assert time.monotonic() - began < 5


def test_an_open_or_a_two_ended_range_keeps_its_own_word():
    text = "There were no calls between PETROV and REYES before June 2, 2026."
    assert other(text) is not None and other(text, open_end=True) is None
    # never past another noun: before the contact is not before the day
    text = "There were no calls between PETROV and REYES before the June 2, 2026 meeting."
    assert other(text, open_end=True) is not None
    text = "Beginning on June 2, 2026 and ending on June 9, 2026, there were no calls."
    assert other(text) is not None
    start, end = text.index("June 2"), text.index(", there")
    assert another_acts_date(text, start, end, ranged=True) is None


CALLED = "On June 2, 2026, at 12:00 p.m., Item 1 called (212) 555-0199"


@pytest.mark.parametrize(
    "rest",
    [
        ", which rang for two minutes.",
        ", waited for two minutes and hung up.",
        " and was on hold for two minutes.",
        " and hung up after two minutes.",
        " for two minutes and another three minutes.",
        ", a call that lasted two minutes, and a second call.",
        " for two minutes and a second time.",
        " on a 30 second call that lasted two minutes.",
        " for two minutes until someone picked up.",
        " for two minutes, with no answer.",
        ", and a two minute voicemail was left.",
        " and left a voicemail lasting two minutes.",
        ". The meeting lasted two minutes.",
        " while driving for two minutes.",
        " on a call of two minutes.",
        " about a call that lasted two minutes.",
        ". The last such call lasted two minutes.",
        ". A typical call lasted two minutes.",
        ". They spoke again for two minutes.",
        " but spoke for two minutes with a relative.",
        ", and nobody spoke for two minutes.",
        " and both were silent, on a call of two minutes.",
        " for two minutes, then to her boss.",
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
        " and stayed on the phone for two minutes.",
    ],
)
def test_the_calls_own_length_is_read(rest):
    assert duration_range("two minutes", CALLED + rest) == (120, 179)


def test_a_length_before_the_word_for_the_call_is_the_calls():
    assert other_length("Item 1 had a {} call with REYES.") is None
    assert other_length("Item 1 had a {} phone call with REYES.") is None
    assert other_length("Item 1 left a {} voicemail for REYES.") is not None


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


@pytest.mark.parametrize("dates", ["June 2, 2026 to June 9, 2026", "June 2 through June 9, 2026"])
@pytest.mark.parametrize("lead", ["During the period from", "In the period from", "During"])
def test_a_range_that_opens_the_claim_is_its_own(lead, dates):  # noqa: ANN001
    # the filler hands over the whole range, so the comma stands right after it
    text = f"{lead} {dates}, REYES called DIAZ."
    at = text.index(dates)
    assert another_acts_date(text, at, at + len(dates), ranged=True) is None


def test_notes_for_a_period_still_leave_its_dates_unread():
    text = "Lab notes for the period from June 2 to June 9, 2026, REYES called DIAZ."
    at = text.index("June 2")
    end = text.index(", REYES")
    assert another_acts_date(text, at, end, ranged=True) is not None


@pytest.mark.parametrize(
    "text",
    [
        'On June 2, 2026, the day after the RAID, REYES wrote "need 2 more".',
        "On June 2, 2026, the day of the search, REYES and DIAZ had no contact.",
        'On June 2, 2026, two days before his arrest, REYES wrote "need 2 more".',
        'REYES wrote "need 2 more" on June 2, 2026, the day after the raid.',
        'REYES wrote "need 2 more" on June 2, 2026, the night of the raid, to DIAZ.',
        'On June 2, 2026, later that evening, REYES wrote "need 2 more".',
        "On June 2, 2026, 14 messages passed between them.",
    ],
)
def test_words_for_where_the_date_falls_leave_it_the_acts(text):
    assert other(text) is None


@pytest.mark.parametrize(
    "text",
    [
        'On June 2, 2026, the day after DIAZ called, REYES wrote "need 2 more".',
        'On June 2, 2026, the day after the raid REYES wrote "need 2 more".',
        'On June 2, 2026, the day after, REYES wrote "need 2 more".',
        'On June 2, 2026, later that night, REYES wrote "need 2 more".',
        "The phone passed between them on June 2, 2026.",
        "Notes for the day of June 2, 2026, REYES called DIAZ.",
        "Notes for the month of June 2026, REYES called DIAZ.",
        'On June 2, 2026, the day after the raid, DIAZ said that REYES wrote "need 2 more".',
        'The day after the raid of June 2, 2026, REYES wrote "need 2 more".',
        'REYES wrote "need 2 more" the day after the raid on June 2, 2026.',
        'REYES wrote "need 2 more" on June 2, 2026, the day after the raid, and DIAZ was in Miami.',
    ],
)
def test_words_for_another_day_beside_the_date_leave_it_unread(text):
    assert other(text) is not None


@pytest.mark.parametrize(
    ("text", "read"),
    [
        ("Item 1 called REYES, and its duration was {}.", True),
        ("Item 1 met REYES, and its duration was {}.", False),
        ("REYES and DIAZ spoke for {} and hung up.", True),
        ("Item 1 called REYES, waited for {} and hung up.", False),
        ("The call lasted {} and ended at 9 p.m.", True),
        ("The call lasted {} and ended at 9 p.m. and he called again.", False),
        ("The {} call to REYES was answered.", True),
        ("The call lasted {} in the evening of June 2, 2026.", True),
        ("The call lasted {} in the morning and 10 in the afternoon.", False),
        ("The call lasted {} on June 2 and 10 on June 3.", False),
    ],
)
def test_a_length_that_closes_with_the_end_of_its_call(text, read):
    assert (other_length(text) is None) is read


@pytest.mark.parametrize(
    "text",
    [
        # the date of what was sent (review of 5720a384)
        "REYES sent DIAZ the photo of June 2, 2026.",
        "REYES sent DIAZ a picture he took on June 2, 2026.",
        "REYES sent DIAZ a message he received on June 2, 2026.",
        "REYES forwarded DIAZ the text that ORLOV had received on June 2, 2026.",
        "REYES sent DIAZ the June 2, 2026 photo.",
        "REYES sent DIAZ ORLOV's June 2, 2026 message.",
        "REYES sent DIAZ June 2, 2026 photos.",
        "REYES sent DIAZ a photo from June 2, 2026.",
        "REYES sent DIAZ a photo dated June 2, 2026.",
        "REYES received the photo of June 2, 2026 from DIAZ.",
        "REYES answered the message of June 2, 2026.",
        "REYES forwarded DIAZ a message dated June 2, 2026.",
        "REYES sent DIAZ a photo of a text dated June 2, 2026.",
        "REYES sent DIAZ a message with a photo dated June 2, 2026.",
        "REYES told DIAZ of June 2, 2026.",
        # a topic, whatever its first letter
        "REYES called DIAZ about Court on June 2, 2026.",
        'REYES texted DIAZ "need 2 more" about Trial on June 2.',
        "REYES called DIAZ regarding Court on June 2, 2026.",
        'REYES texted DIAZ "need 2 more" for Trial on June 2.',
        "REYES called DIAZ over Court on June 2, 2026.",
        "REYES called DIAZ for June 2, 2026.",
    ],
)
def test_the_date_of_a_thing_sent_or_of_a_topic_is_not_the_acts(text):
    assert other(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "REYES called DIAZ for two minutes on June 2, 2026.",
        "REYES called DIAZ in the early morning hours of June 2, 2026.",
        'On June 2, 2026, REYES used WhatsApp to send DIAZ "need 2 more".',
        "On June 2, 2026, REYES used Item 1 to call DIAZ.",
        "REYES used Signal to text DIAZ on June 2, 2026.",
    ],
)
def test_the_date_of_the_act_beside_what_was_sent_is_read(text):
    assert other(text) is None


@pytest.mark.parametrize(
    ("text", "read"),
    [
        ("REYES called DIAZ and spoke to ORLOV for {}.", False),
        ("REYES called DIAZ, and he spoke with ORLOV for {}.", False),
        ("REYES called DIAZ and ORLOV spoke for {}.", False),
        ("REYES called DIAZ, and the call with ORLOV lasted {}.", False),
        ("REYES called DIAZ. REYES called ORLOV for {}.", False),
        ("REYES called DIAZ and spoke to him for {}.", True),
        ("REYES called DIAZ and spoke with DIAZ for {}.", True),
        ("REYES called DIAZ, and REYES and DIAZ spoke for {}.", True),
        ("REYES called DIAZ on Viber, and the call lasted {}.", True),
        # the act's own, in words that are on no list
        (
            "Item 1 shows a call to (212) 555-0144, and Item 2 shows the call from it lasting {}.",
            False,
        ),
    ],
)
def test_a_length_of_a_talk_with_somebody_else_is_not_read(text, read):
    assert (other_length(text) is None) is read


@pytest.mark.parametrize(
    "text",
    [
        # the act's own date, in sentences that are on no list: the price of reading whole ones
        f"After the raid, on June 2, 2026, {SAID}.",
        "For the day of June 2, 2026, the log shows no calls between REYES and DIAZ.",
        "When REYES called DIAZ on June 2, 2026, DIAZ answered.",
        "PETROV's text to REYES about the barn code was sent on June 2, 2026.",
        "SUBJECT-1 went home. On June 2, 2026, SUBJECT-1 called SUBJECT-2.",
        "REYES, her call with DIAZ was at about 9:05 p.m. on June 2, 2026.",
        "REYES sent DIAZ the photo on June 2, 2026.",
        "REYES sent DIAZ a WhatsApp message dated June 2, 2026.",
        'REYES said "need 2 more" in a WhatsApp message to DIAZ dated June 2, 2026.',
        "REYES placed the call of June 2, 2026 to DIAZ.",
        "REYES made the June 2, 2026 call to DIAZ.",
        "REYES left a voicemail for DIAZ on June 2, 2026.",
    ],
)
def test_a_sentence_that_is_on_no_list_stays_unread(text):
    assert other(text) is not None


THINGS = "pictures photos videos texts messages files gifs links pins stickers words".split()


@pytest.mark.parametrize("thing", THINGS)
@pytest.mark.parametrize(
    "tail",
    [
        "with {} he took on June 2, 2026.",
        "with {} that he took on June 2, 2026.",
        "with three {} he had received on June 2, 2026.",
        "with {} he personally took on June 2, 2026.",
        "with {} PETROV got on June 2, 2026.",
        "with {} of the party on June 2, 2026.",
        "with {} of a call on June 2, 2026.",
        "with {} from June 2, 2026.",
    ],
)
def test_the_date_of_what_came_with_a_message_is_not_the_acts(thing, tail):
    # review of 12323e4d: "with pictures he took on" had no article, so it was read
    assert other(f'PETROV texted REYES "dont text me" {tail.format(thing)}') is not None


@pytest.mark.parametrize("word", ["party", "Party", "trip", "deal", "blorp", "blorped", "blorping"])
@pytest.mark.parametrize(
    "text",
    [
        "REYES called the {} on June 2, 2026.",
        "REYES called DIAZ at the {} on June 2, 2026.",
        "REYES called DIAZ {} the raid on June 2, 2026.",
        "REYES called DIAZ, a {} of June 2, 2026.",
        "REYES called DIAZ and {} ORLOV on June 2, 2026.",
        "REYES called DIAZ. ORLOV {} on June 2, 2026.",
        "On June 2, 2026, REYES called DIAZ and {} ORLOV.",
        "On June 2, 2026, ORLOV {} that REYES called DIAZ.",
        "The {} of June 2, 2026 shows that REYES called DIAZ.",
        "{} on June 2, 2026, REYES called DIAZ.",
    ],
)
def test_a_word_the_code_has_never_seen_leaves_the_date_unread(word, text):
    said = text.format(word)
    if (
        word[0].isupper()
        and said.startswith("REYES called")
        and (" the P" in said or " at " in said)
    ):
        return  # with a capital it is a name: "called the PREPAID", and the date is the call's
    assert other(said) is not None


@pytest.mark.parametrize(
    "rest",
    [
        " and spoke for {} with ORLOV.",
        " and spoke for {}, with ORLOV.",
        " and spoke for {} on WhatsApp with ORLOV.",
        " and spoke to (212) 555-0188 for {}.",
        " and spoke to @northstar for {}.",
        " and spoke to orlov.detailing for {}.",
        " and spoke to orlov@x.com for {}.",
        " and spoke to 22000 for {}.",
        " and spoke with the number (212) 555-0188 for {}.",
        " and spoke for {} with (212) 555-0188.",
        " and spoke for {} with @northstar.",
        " and spoke for {} to the user of 212-555-0188.",
        " and had a {} call with ORLOV.",
        " and spoke to REYES and ORLOV for {}.",
        " and spoke for {} with REYES and ORLOV.",
        " and spoke to a contact saved as ORLOV for {}.",
        ' and spoke to a contact saved as "Orlov" for {}.',
        " and the call between PETROV and ORLOV lasted {}.",
        " and spoke for {} with Item 2.",
        ", and PETROV spoke to ORLOV for {}.",
        ", and they spoke for {} on ORLOV's phone with ORLOV.",
        " and spoke for {} with somebody else.",
        " and spoke for {} with a blorp.",
        " three times for {}.",
    ],
)
def test_a_third_party_anywhere_leaves_the_length_unread(rest):
    # review of 12323e4d: only a name before the length was looked at
    assert other_length(f"On June 2, 2026, PETROV called REYES{rest}") is not None


@pytest.mark.parametrize(
    "text",
    [
        "On June 2, 2026, Item 1 called Item 3 and spoke to Item 2 for {}.",
        "PETROV called Marcus REYES and spoke to Marcus DIAZ for {}.",
        "In a call between PETROV and REYES on June 2, 2026, PETROV spoke to ORLOV for {}.",
        "The TARGET PHONE received a call from Item 2 and spoke to ORLOV for {}.",
        "PETROV had two calls with REYES that lasted {}.",
        "PETROV called Marcus Reyes, and Ana Reyes and PETROV spoke for {}.",
        "PETROV called Lopez and spoke with Mrs. Lopez for {}.",
        "PETROV called REYES and spoke with a contact for {}.",
        "PETROV called REYES and spoke with the user for {}.",
        "PETROV called REYES. It was unanswered for {}.",
        "PETROV called REYES and left a voicemail. It lasted {}.",
        "PETROV placed an unanswered call to REYES that lasted {}.",
        "PETROV called REYES, and it was unanswered for {}.",
        "PETROV called REYES. They also spoke on Viber for {}.",
        "PETROV called REYES. They spoke for {} at 3:00 p.m.",
        "PETROV called REYES and spoke from 3:00 p.m. to 3:02 p.m. for {}.",
        "PETROV called REYES. The call was connected and lasted {} on hold.",
        "PETROV called REYES and spoke for {} at 9:02 p.m.",
    ],
)
def test_more_lengths_that_may_be_another_talks(text):
    assert other_length(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "PETROV called REYES and spoke for {} with REYES.",
        "PETROV called REYES and spoke to him for {}.",
        "PETROV called REYES for {} from the TARGET PHONE.",
        "PETROV called REYES and spoke for {} on WhatsApp.",
        "PETROV called REYES for {} at 9:02 p.m.",
        "PETROV called (212) 555-0199 and spoke to (212) 555-0199 for {}.",
        "PETROV called +1 212 555 0199 and spoke with 212-555-0199 for {}.",
        "@northstar called REYES and @northstar spoke with REYES for {}.",
        "PETROV spoke for {} with ORLOV on June 2, 2026.",
        "PETROV received a call from DIAZ's number, (919) 555-0186. The call lasted {}.",
        "On June 2, 2026, PETROV placed a Viber call to DIAZ at +1 919-555-0186 that lasted {}.",
        'PETROV placed a call of {} to +1 (212) 555-0122, the number saved as "Marc Garage".',
        "PETROV answered a call on the SECOND PHONE from (229) 555-0152 and spoke for {}.",
        'PETROV placed a call of {} to (212) 555-0122, a number the call log names "Marc Garage".',
    ],
)
def test_a_length_between_the_two_parties_is_read(text):
    assert other_length(text) is None


def test_every_line_and_word_of_the_grammar_is_one_the_code_knows():
    lines = plain_sentence._lines(plain_sentence.GRAMMAR)
    used = {w for text in lines.values() for w in re.findall(r"\w+", text)}
    kinds = {*plain_sentence._WORDS, *(kind for kind, _ in plain_sentence._PARTS)}
    marked = {"date", "openday", "range", "own", "any", "other"}
    assert {w for w in used if w.isupper()} <= lines.keys()
    assert {w for w in used if not w.isupper()} <= kinds | marked
    assert lines.keys() - used == {"WHOLE"}
    words = [w for line in plain_sentence._WORDS.values() for w in line.split()]
    assert sorted(words) == sorted(set(words))  # a word is of one kind


@pytest.mark.parametrize(
    "piece",
    [
        " to REYES",
        " to REYES and DIAZ",
        " on Viber",
        " at 9:05 p.m.",
        ", at about 9:05 p.m.,",
        " REYES",
        " from the TARGET PHONE at (212) 555-0199",
        " about",
        " the number",
        " and",
        " (",
        "        ",
    ],
)
def test_a_very_long_claim_is_read_in_time(piece):
    began = time.monotonic()
    other(f"REYES called DIAZ{piece * 400} on June 2, 2026.")
    other_length(f"REYES called DIAZ{piece * 400} and spoke for {{}}.")
    assert time.monotonic() - began < 5


@pytest.mark.parametrize(
    "text",
    [
        "REYES texted DIAZ before the call on June 2, 2026.",
        'On June 2, 2026, DIAZ responded to REYES\'s Viber message, "need 2 more".',
        'On June 2, 2026, REYES told DIAZ "need 2 more" by phone.',
        'On June 2, 2026, REYES told DIAZ "need 2 more" on a call.',
        'On June 2, 2026, REYES did not send DIAZ the Viber message "need 2 more".',
        'On June 2, 2026, REYES never wrote "need 2 more" to DIAZ.',
        "On June 2, 2026, DIAZ did not contact REYES.",
        "On June 2, 2026, DIAZ made no contact with REYES.",
        "On June 2, 2026, there was no further contact between DIAZ and REYES.",
        "On June 2, 2026, DIAZ had no other contact with REYES.",
        "On June 2, 2026, DIAZ had no voice contact with REYES.",
        "On June 2, 2026, DIAZ did not communicate with REYES by voice.",
        "On June 2, 2026, there were two more Viber messages between REYES and DIAZ.",
        "On June 2, 2026, there were two unanswered Viber messages between REYES and DIAZ.",
        "On June 2, 2026, DIAZ had no contact with REYES at the MEETING.",
        "The Viber message from REYES arrived at the Lab on June 2, 2026.",
        "REYES called DIAZ on June 2, 2026" + " and REYES" * 400 + ".",
        "REYES texted DIAZ. They spoke for ten minutes on June 2, 2026.",
        "REYES texted DIAZ. REYES spoke with ORLOV on June 2, 2026 for ten minutes.",
        "REYES texted DIAZ. The call lasted ten minutes on June 2, 2026.",
        'On June 2, 2026, the TARGET PHONE had the Viber message "ok" from REYES.',
        'On June 2, 2026, there was a Viber message from REYES, "ok", on the TARGET PHONE.',
        'On June 2, 2026, the extraction logged the Viber message "ok" from REYES.',
        "On June 2, 2026, REYES sent ORLOV to DIAZ.",
        "ORLOV was sent to DIAZ on June 2, 2026.",
        "On June 2, 2026, REYES sent DIAZ 10k.",
        "On June 2, 2026, REYES sent DIAZ 5000.",
        "REYES answered the message DIAZ sent on June 2, 2026.",
        "REYES told DIAZ of the call on June 2, 2026.",
        "REYES told DIAZ to call at 9 p.m. on June 2, 2026.",
        "REYES sent DIAZ the messages from ORLOV on June 2, 2026.",
        "REYES sent DIAZ messages from ORLOV on June 2, 2026.",
        "REYES sent DIAZ the messages with ORLOV on June 2, 2026.",
        "REYES sent DIAZ ORLOV's message on June 2, 2026.",
        "REYES sent DIAZ the call log of June 2, 2026.",
        "REYES had the account on June 2, 2026.",
        "REYES made the account on June 2, 2026.",
        "There was an account on June 2, 2026.",
        "The log shows the number on June 2, 2026.",
        "The call log was made on June 2, 2026.",
        "The call history began on June 2, 2026.",
        "Contact between REYES and DIAZ began on June 2, 2026.",
        "Calls between REYES and DIAZ ended on June 2, 2026.",
        'REYES called DIAZ and said "need 2 more by friday" on June 2, 2026.',
        'REYES called DIAZ on June 2, 2026, saying "need 2 more by friday".',
        'The call from REYES to DIAZ on June 2, 2026 said "need 2 more by friday".',
    ],
)
def test_a_trap_made_only_of_known_words_stays_unread(text):
    assert other(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "REYES sent DIAZ a message from ORLOV's phone on June 2, 2026.",
        "REYES sent DIAZ a message from Item 1 on June 2, 2026.",
        "REYES wrote to DIAZ from (212) 555-0199 on June 2, 2026.",
        "The TARGET PHONE has no call history with (212) 555-0199 on June 2, 2026.",
        "The FaceTime call to DIAZ on June 2, 2026 began at about 9 p.m.",
        "The TARGET PHONE contains no record of any call with DIAZ on June 2, 2026.",
        "The call of June 2, 2026 was answered.",
        "REYES did not message DIAZ on June 2, 2026.",
    ],
)
def test_a_plain_sentence_beside_such_a_trap_is_read(text):
    assert other(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "On June 2, 2026, at about 9:05 p.m. EDT, REYES sent DIAZ a WhatsApp message:    .",
        "REYES called DIAZ at (212) 555-0199 on Signal on June 2, 2026, at 9 p.m.",
        "The call from REYES to the TARGET PHONE was placed on June 2, 2026.",
        "The log shows 3 messages between REYES and DIAZ on June 2, 2026.",
    ],
)
def test_an_unknown_word_at_any_place_leaves_the_date_unread(text):
    day = "June 2, 2026"
    assert other(text) is None
    for at in [i for i, c in enumerate(text) if c == " "]:
        if not text.index(day) <= at < text.index(day) + len(day) and text[at - 1] != " ":
            assert other(f"{text[:at]} blorp{text[at:]}") is not None, at


@pytest.mark.parametrize("dates", ["June 2 to June 9, 2026", "June 2 and June 9, 2026"])
@pytest.mark.parametrize(
    ("lead", "read"),
    [
        ("over the period {}", True),
        ("over the time period {}", True),
        ("in the entire period {}", True),
        ("in the period of time {}", True),
        ("at various times {}", True),
        ("on several occasions {}", True),
        ("on multiple occasions {}", True),
        ("on numerous occasions {}", True),
        ("on fewer than three occasions {}", False),
        ("on at most three occasions {}", False),
        ("on few occasions {}", False),
        ("on two occasions {}", False),
        ("over the trip {}", False),
        ("over the same call {}", False),
        ("in the time {}", False),
        ("over {}", False),
        ("after the period {}", False),
        ("not in the period {}", False),
        ("not {}", False),
        ("at various times other than {}", False),
        ("on the occasions {}", False),
    ],
)
def test_a_range_is_read_after_plain_words_for_its_time(lead, read, dates):
    lead = lead.format("between" if " and " in dates else "from")
    for text in (
        f"{lead[0].upper()}{lead[1:]} {dates}, REYES called DIAZ.",
        f"REYES called DIAZ {lead} {dates}.",
    ):
        at = text.index(dates)
        got = another_acts_date(text, at, at + len(dates), ranged=True)
        assert (got is None) is read, text


@pytest.mark.parametrize("weekday", ["", "Tuesday, ", "Tuesday "])
@pytest.mark.parametrize("act", ["had no contact with", "did not call", "did not communicate with"])
def test_no_contact_at_various_times_is_not_read_as_none_in_the_whole_range(act, weekday):
    dates = "June 2 and June 9, 2026"
    for lead, read in (
        ("Between", True),
        ("Over the period between", True),
        ("At various times between", False),
        ("On several occasions between", False),
    ):
        text = f"{lead} {weekday}{dates}, REYES {act} DIAZ."
        at = text.index(dates)
        got = another_acts_date(text, at, at + len(dates), ranged=True)
        assert (got is None) is read, text
        text = f"REYES {act} DIAZ {lead[0].lower()}{lead[1:]} {weekday}{dates}."
        at = text.index(dates)
        got = another_acts_date(text, at, at + len(dates), ranged=True)
        assert (got is None) is read, text
