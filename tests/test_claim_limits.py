"""core/claims/limits.py: the hedges and limits a proposed claim lost."""

import pytest

from core.claims.limits import lost_limits
from core.contracts import ClaimType


def said(text: str, paragraph: str, kind: str = "communication", span: str = "") -> list:
    return [(x.kind, x.words) for x in lost_limits(text, paragraph, ClaimType(kind), span)]


SMS = (
    "7. Item 1 recorded no outgoing calls, SMS messages or other user-generated messages after "
    "19:41 on September 27, 2026."
)
CALLS = (
    "Between March 1 and March 15, 2026, Item 1 exchanged 47 calls with Item 2, none of which "
    "lasted longer than two minutes, and 63 text messages with Item 3."
)


@pytest.mark.parametrize(
    ("text", "paragraph", "words"),
    [
        ("REYES replied to PETROV after March 3.", "REYES did not reply to PETROV after March 3.",
         "not"),
        ("The 47 calls lasted longer than two minutes.", CALLS, "none of"),
        ("The 212 messages were sent between 11 PM and 7 AM.",
         "Notably, none of the 212 messages was sent between 11 PM and 7 AM.", "none of"),
        ("PETROV called REYES after the raid.", "PETROV never called REYES after the raid.",
         "never"),
        ("PETROV messaged REYES on Signal in May.",
         "PETROV stopped messaging REYES on Signal in May.", "stopped messaging"),
        ("Messages were deleted from Item 1.",
         "The lab found no indication that messages were deleted from Item 1.", "no"),
        ("REYES answered the 9:05 p.m. call.",
         "PETROV called at 9:05 p.m. REYES didn't answer. REYES never answered the 9:05 p.m. "
         "call.", "never"),
    ],
)  # fmt: skip
def test_a_claim_that_says_the_opposite_is_always_named(text, paragraph, words) -> None:
    assert ("lost", words) in said(text, paragraph)


def test_a_not_the_paragraph_never_says_is_named() -> None:
    assert said("REYES did not call PETROV.", "REYES called PETROV at 9:05 p.m.") == [
        ("added", "not")
    ]


@pytest.mark.parametrize(
    ("text", "paragraph", "words"),
    [
        ("Item 1 recorded only 9 calls.", "Item 1 recorded 9 calls. It is the only phone.", "only"),
        ("REYES only called PETROV.", "REYES called PETROV at 9:05 p.m.", "only"),
        ("Item 1 recorded only 9 calls.", "Item 1 recorded 9 calls, none of them long.", "only"),
        ("Item 1 recorded at least 9 calls.", "Item 1 recorded 9 calls.", "at least 9"),
        ("Item 1 recorded exactly 9 calls.", "Item 1 recorded nine calls.", "exactly 9"),
        ("Item 1 recorded exactly 9 calls.", "Item 1 recorded about 9 calls.", "exactly 9"),
        ("Item 1 recorded at most 9 calls.", "Item 1 recorded at least 9 calls.", "at most 9"),
    ],
)
def test_a_limit_the_paragraph_never_gives_is_named(text, paragraph, words) -> None:
    assert ("added", words) in said(text, paragraph, "count", paragraph.split(".")[0])


def test_a_not_is_read_against_the_sentence_the_claim_came_from() -> None:
    para = "On May 4, 2026, REYES called PETROV. PASHA did not reply to PETROV's text."
    span = "REYES called PETROV"
    assert said("REYES did not call PETROV on May 4, 2026.", para, span=span) == [("added", "not")]
    # the paragraph's own "not", though the model cited the sentence before it
    assert said("PASHA did not reply to PETROV's text.", para, span=span) == []
    twice = "Item 1 did not record a call from REYES on May 4, 2026."
    assert ("added", "not") in said(
        "Item 1 did not record a call that was not from REYES on May 4, 2026.", twice, span=twice
    )


@pytest.mark.parametrize(
    ("text", "paragraph"),
    [
        ("Item 1 recorded only one call.", "Item 1 recorded a single call."),
        ("The call lasted more than 40 seconds.", "The call lasted over 40 seconds."),
        ("The call lasted less than two minutes.", "The call was no longer than two minutes."),
        ("They sent at least 9 messages.", "They sent a minimum of nine messages."),
        ("They sent exactly 9 messages.", "They sent precisely 9 messages."),
        ("No calls came after these.", "These are the last calls between them."),
    ],
)
def test_an_added_limit_the_paragraph_gives_in_other_words_is_not_named(text, paragraph) -> None:
    assert said(text, paragraph, "count", paragraph) == []


@pytest.mark.parametrize(
    ("text", "paragraph"),
    [
        ("Item 1 exchanged 47 calls with Item 2.", CALLS),
        ("Item 1 exchanged 63 text messages with Item 3.", CALLS),
        ("The 9:05 p.m. call was unanswered.", "The 9:05 p.m. call was not answered."),
        ('PETROV wrote "dont call me, not now".', 'PETROV wrote "dont call me, not now".'),
        ("REYES called PETROV.", "REYES called PETROV. PASHA did not call anyone."),
        ("The phone placed a call at 9:16 p.m.",
         "The phone placed a call at 9:16 p.m. The phone did not reply to REYES."),
        ("The number ends in 5.", "The number ends in 5 (Exhibit No. 5)."),
    ],
)  # fmt: skip
def test_a_not_about_something_else_is_not_named(text, paragraph) -> None:
    assert said(text, paragraph) == []


@pytest.mark.parametrize(
    ("text", "paragraph", "words"),
    [
        ("The call lasted 40 seconds.", "The call lasted approximately 40 seconds.",
         "approximately 40"),
        ("They exchanged six messages.", "They exchanged at least six messages.", "at least six"),
        ("The call lasted four minutes.", "The call lasted up to four minutes.", "up to four"),
        ("It was sent on May 4, 2026.", "It was sent on or about May 4, 2026.",
         "on or about May 4"),
        ("REYES used Signal.", "REYES used only Signal.", "only Signal"),
        ('"plates" refers to cash.', 'I believe that "plates" refers to cash.', "I believe"),
        ("PETROV was the caller.", "PETROV appears to be the caller.", "appears to"),
        ("PETROV called REYES in May.", "According to CS-1, PETROV called REYES in May.",
         "According to CS-1"),
        ("Item 2 was near the ramp.", "Item 2 was within approximately 40 meters of the ramp.",
         "within approximately 40 meters"),
    ],
)  # fmt: skip
def test_a_lost_hedge_or_bound_is_named_in_the_paragraphs_words(text, paragraph, words) -> None:
    assert ("lost", words) in said(text, paragraph)


@pytest.mark.parametrize(
    ("text", "paragraph"),
    [
        ("The call lasted roughly 40 seconds.", "The call lasted approximately 40 seconds."),
        ("The affiant believes PETROV is the caller.", "I believe that PETROV is the caller."),
        ("The call was at 9 p.m. and lasted about four minutes.",
         "The call was at 9 p.m. and lasted about four minutes."),
        ("On May 4, 2026, REYES called.", "On May 4, 2026, I believe in error, REYES called."),
        ("The extraction shows REYES called PETROV.",
         "According to the extraction report, REYES called PETROV."),
    ],
)  # fmt: skip
def test_a_hedge_kept_in_other_words_is_not_named(text, paragraph) -> None:
    assert said(text, paragraph) == []


def test_an_absence_keeps_the_kind_of_record_the_app_and_the_period() -> None:
    text = "Item 1 recorded no SMS messages after 19:41 on September 27, 2026."
    assert said(text, SMS, "absence") == [("lost", "outgoing")]
    para = "From March 3 through March 7, 2026, there were no Signal messages between them."
    assert said("There were no messages between them.", para, "absence") == [
        ("lost", "From March 3 through March 7"),
        ("lost", "Signal"),
    ]


def test_an_absence_keeps_what_the_data_covers_from_the_sentence_beside_it() -> None:
    para = (
        "I did not locate any messages between them dated before Feb. 25, 2026. The Instagram data "
        "recovered from Item 1 covers only Feb. 18, 2026 through Feb. 27, 2026."
    )
    text = "The affiant did not locate any messages between them dated before Feb. 25, 2026."
    ((kind, words),) = said(text, para, "absence")
    assert kind == "lost" and "covers only Feb. 18, 2026 through Feb. 27" in words


def test_a_count_keeps_its_period_and_its_phone() -> None:
    para = (
        "In the five days before the BURGLARY, REYES sent PETROV five text messages, all recorded "
        "on the ONEPLUS."
    )
    assert said("REYES sent PETROV five text messages.", para, "count") == [
        ("lost", "before the BURGLARY"),
        ("lost", "recorded on the ONEPLUS"),
    ]


def test_a_claim_read_from_half_a_sentence_is_named() -> None:
    para = "the 212 messages was sent between 11 PM and 7 AM. REYES called at 8 AM."
    assert said("The 212 messages were sent between 11 PM and 7 AM.", para) == [
        ("cut", "the 212 messages was sent between")
    ]
    assert said("REYES called at 8 AM.", para) == []


@pytest.mark.parametrize(
    ("text", "paragraph", "whole"),
    [
        ('REYES wrote "take it."', 'At 9:05 p.m. REYES wrote, "i did not take it."',
         "i did not take it."),
        ("PETROV wrote \u201cbring the money\u201d to REYES.",
         'PETROV wrote REYES, "dont bring the money"', "dont bring the money"),
        ('REYES texted "ill be there".', 'REYES texted, "ill be there only if u pay."',
         "ill be there only if u pay."),
        ('REYES texted "i was there".', 'REYES texted, "i was there. never touched it"',
         "i was there. never touched it"),
        ("REYES wrote 'i took the bag' to PETROV.",
         "REYES wrote PETROV, 'if i took the bag u would know'",
         "if i took the bag u would know"),
        # cut inside a quotation of its own (Claude duet review on #379)
        ("PETROV wrote \"she said 'I took it\".",
         "PETROV wrote \"she said 'I took it' but that was a lie\" to REYES.",
         "she said 'I took it' but that was a lie"),
        ("PETROV wrote \"she said ‘I took it\".",
         "PETROV wrote “she said ‘I took it’ but that was a lie” to REYES.",
         "she said ‘I took it’ but that was a lie"),
        # the first part of an interrupted message
        ('PETROV wrote "I will".', '"I will," PETROV wrote, "never pay you."',
         "I will, ... never pay you."),
        ('PETROV wrote "I have it".', '"I have it," PETROV told REYES, "but not for long."',
         "I have it, ... but not for long."),
        ("PETROV wrote 'I took it all'.", "'I took it all,' PETROV said, 'not really at all.'",
         "I took it all, ... not really at all."),
        # the same words are a whole message elsewhere, maybe another person's
        ('MORA wrote "I took it".', 'PETROV wrote "I took it" and MORA wrote "I took it not".',
         "I took it not"),
        ('REYES wrote "take it".', 'REYES wrote, "dont take it," then "take it."',
         "dont take it,"),
        # a bare number is a message's words, not a label
        ('REYES wrote "1200".', 'REYES wrote, "1400 each, dont go under 1200"',
         "1400 each, dont go under 1200"),
    ],
)  # fmt: skip
def test_a_quote_cut_from_a_message_that_says_not_or_if_is_named(text, paragraph, whole) -> None:
    assert ("quote", whole) in said(text, paragraph)


@pytest.mark.parametrize(
    ("text", "paragraph"),
    [
        # the whole message, its edge punctuation aside
        ('REYES wrote "i did not take it".', 'REYES wrote, "i did not take it."'),
        # nothing in the part left out limits it
        ('REYES wrote "take it".', 'REYES wrote, "ok take it tmrw."'),
        # the left-out words are quoted too
        ('REYES wrote "i did not" and "take it".', 'REYES wrote, "i did not take it."'),
        # the message was only interrupted, and nothing in its other part limits it
        ('REYES wrote "bring it".', 'REYES wrote, "bring it," and then, "to the lot."'),
        # a new sentence is not the rest of the message
        ('REYES wrote "bring it".', 'REYES wrote, "bring it." PETROV wrote, "not now."'),
        ('REYES wrote "i will" and "never pay you".', '"i will," REYES wrote, "never pay you."'),
        # a "not" outside the quotation marks is the paragraph's (named by its own rule)
        ('REYES wrote "take it".', 'REYES wrote, "take it." She is not PETROV.'),
        # a label, not a record's words
        ('REYES used the "PHONE".', 'REYES used the "PHONE NOT SEIZED".'),
        ('REYES wrote "now".', 'REYES wrote, "knot now"'),
    ],
)  # fmt: skip
def test_a_quote_that_leaves_no_limit_out_is_not_named(text, paragraph) -> None:
    assert not [x for x in said(text, paragraph) if x[0] == "quote"]
