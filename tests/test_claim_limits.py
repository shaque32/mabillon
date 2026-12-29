"""core/claims/limits.py: the hedges and limits a proposed claim lost."""

import pytest

from core import encryption
from core.claims import limits
from core.claims.limits import lost_limits, number_value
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


AT = "at 9:05 p.m. on March 3, 2026"


@pytest.mark.parametrize(
    ("text", "paragraph"),
    [
        # a denial of something else in the same sentence
        (f"REYES did not text DIAZ {AT}.", f"REYES missed a call and texted DIAZ {AT}."),
        (f"REYES did not text DIAZ {AT}.", f"REYES texted DIAZ {AT} from an unregistered phone."),
        (f"REYES did not text PETROV {AT}.", f"REYES did not call DIAZ and texted PETROV {AT}."),
        (f"REYES did not text DIAZ {AT}.", f"REYES texted DIAZ {AT} and got no answer."),
        (f"REYES did not text DIAZ {AT}.", f"REYES not only called DIAZ but texted DIAZ {AT}."),
        (f"REYES did not text DIAZ {AT}.", f"REYES did not say why he texted DIAZ {AT}."),
        (f"REYES did not text DIAZ {AT}.", f"REYES's text to DIAZ {AT} was not read."),
        (f"REYES did not text DIAZ {AT}.", f"DIAZ denied that REYES texted DIAZ {AT}."),
        ("Item 1 recorded no calls.", "Item 1 recorded 9 calls and no texts."),
        ("Item 1 recorded no outgoing calls.", "Item 1 recorded no incoming calls."),
        ("The log does not show that it was sent.", "The log shows that it was sent and not read."),
        # of another person, or another time
        (f"DIAZ did not text REYES {AT}.", f"REYES did not call DIAZ, and DIAZ texted REYES {AT}."),
        (f"DIAZ did not text REYES {AT}.", f"REYES did not text DIAZ, and DIAZ texted REYES {AT}."),
        (f"REYES did not text DIAZ {AT}.", f"REYES and not PETROV texted DIAZ {AT}."),
        ("REYES sent no texts to DIAZ.", "REYES received no texts from DIAZ."),
        (f"REYES did not text DIAZ {AT}.",
         "REYES did not text DIAZ at 9:15 p.m. but texted her at 9:05 p.m. on March 3, 2026."),
        # the claim denies in other words
        ("DIAZ missed the 9:05 p.m. call.", "DIAZ answered the 9:05 p.m. call."),
        ("REYES stopped texting DIAZ on March 3.", "REYES texted DIAZ on March 3."),
    ],
)  # fmt: skip
def test_a_not_the_paragraph_says_of_something_else_is_named(text, paragraph) -> None:
    assert [k for k, _ in said(text, paragraph, span=paragraph)] == ["added"]


def test_a_not_until_loses_its_until() -> None:
    para = "REYES did not text DIAZ until 9:05 p.m. on March 3, 2026."
    assert said(para, para, span=para) == []
    ((kind, words),) = said(f"REYES did not text DIAZ {AT}.", para, span=para)
    assert kind == "lost" and words.startswith("until 9:05 p.m.")


def test_a_not_lost_beside_another_is_named() -> None:
    para = "REYES did not call DIAZ and did not text PETROV."
    assert said("REYES did not call DIAZ and texted PETROV.", para) == [("lost", "not")]


@pytest.mark.parametrize(
    ("text", "paragraph"),
    [
        ("REYES never texted DIAZ.", "REYES did not text DIAZ."),
        ("REYES did not text DIAZ.", "REYES never called, texted or emailed DIAZ."),
        ("REYES did not text DIAZ.", "REYES sent no texts to DIAZ."),
        ("DIAZ did not text PETROV.", "Neither REYES nor DIAZ texted PETROV."),
        ("DIAZ did not answer the 9:05 p.m. call.", "DIAZ missed the 9:05 p.m. call from REYES."),
        ("The 9:05 p.m. call was unanswered.", "REYES called at 9:05 p.m. It was not answered."),
        ("Item 1 recorded no texts.", "Item 1 recorded 9 calls and no texts."),
        ("No calls were recorded on Item 1.", "Item 1 did not record any calls."),
        ("REYES did not text DIAZ after March 3.", "REYES had no contact with DIAZ after March 3."),
        ("DIAZ did not respond to REYES.", "REYES texted DIAZ, and DIAZ did not reply."),
        ("No texts were dated before May 4.", "It holds 28 texts, and none dated before May 4."),
    ],
)  # fmt: skip
def test_a_not_the_paragraph_says_in_other_words_is_not_named(text, paragraph) -> None:
    assert said(text, paragraph, span=paragraph) == []


@pytest.mark.parametrize(
    ("text", "paragraph", "words"),
    [
        ("They sent five messages.", "They sent approximately 5 messages.", "approximately 5"),
        ("They sent 5 messages.", "They sent approximately five (5) messages.",
         "approximately five"),
        ("They sent 1200 messages.", "They sent at least 1,200 messages.", "at least 1,200"),
        ("They sent 23 messages.", "They sent about twenty-three messages.", "about twenty-three"),
        ("They sent 120 messages.", "They sent over one hundred and twenty messages.",
         "over one hundred and twenty"),
        ("They sent 5 messages.", "They sent five or more messages.", "five or more"),
        ("It lasted 30 minutes.", "It lasted about half an hour.", "about half an hour"),
        ("REYES called at 9:00 p.m.", "REYES called at approximately 9 p.m.",
         "approximately 9 p.m."),
        ("REYES called on 3/3/2026.", "REYES called on or about March 3, 2026.",
         "on or about March 3"),
        ("REYES paid five thousand dollars.", "REYES paid approximately $5,000.",
         "approximately $5,000"),
        # a different bound, the first true of exactly five where the second is not
        ("They sent more than 5 messages.", "They sent at least 5 messages.", "at least 5"),
        ("They sent under five messages.", "They sent up to 5 messages.", "up to 5"),
        ("They sent fewer than 5 messages.", "They sent no more than 5 messages.",
         "no more than 5"),
        ("The call lasted less than two minutes.", "The call was no longer than two minutes.",
         "no longer than two"),
        # the number stands in the sentence twice, and the claim's own words say which it means
        ("They sent 5 messages.", "They made 5 calls and sent about 5 messages.", "about 5"),
    ],
)  # fmt: skip
def test_a_bound_is_named_however_the_number_is_written(text, paragraph, words) -> None:
    assert ("lost", words) in said(text, paragraph, "count", paragraph)


@pytest.mark.parametrize(
    ("text", "paragraph"),
    [
        ("They sent at least five messages.", "They sent 5 or more messages."),
        ("They sent 5 messages.", "They sent exactly five messages."),
        ("They made five calls.", "They made 5 calls and sent about 5 messages."),
        ("Item 5 sent about 6 messages.", "Item 5 sent approximately six messages."),
        ("At 9:05 p.m. he left.", "At 9:05 p.m., about two hours later, he left."),
        ("The call lasted 125 seconds.", "The call lasted 2 minutes and 5 seconds."),
    ],
)
def test_a_bound_that_is_kept_or_said_of_another_number_is_not_named(text, paragraph) -> None:
    assert said(text, paragraph, "count", paragraph) == []


@pytest.mark.parametrize(
    ("words", "value"),
    [("1,200", 1200), ("$5,000", 5000), ("5k", 5000), ("twenty-three", 23), ("a dozen", 12),
     ("twelve hundred", 1200), ("one thousand two hundred and five", 1205), ("2.5", 2.5),
     ("several", None)],
)  # fmt: skip
def test_a_number_is_read_by_value(words, value) -> None:
    assert number_value(words) == value


def test_what_the_data_covers_is_named_for_any_claim_that_denies() -> None:
    para = f"REYES did not text DIAZ {AT}. The extraction data ends on March 5, 2026."
    text = f"REYES did not text DIAZ {AT}."
    assert said(text, para, span=text) == [("lost", "extraction data ends on March 5")]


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
        ("The call lasted at most two minutes.", "The call was no longer than two minutes."),
        ("They sent less than 9 messages.", "They sent fewer than nine messages."),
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


# a fact of another record: the paragraph gives it, but not of the claim's own

TWO_CALLS = (
    "On May 5, 2026, at 9:05 p.m., REYES called DIAZ, and the call lasted 62 minutes. On May 9, "
    "2026, at 9:40 a.m., REYES called DIAZ, and the call lasted 45 minutes. REYES sent DIAZ 12 "
    "texts between May 1 and May 9, 2026. MORA sent DIAZ 31 photos from (555) 555-0177."
)
FIRST = "On May 5, 2026, at 9:05 p.m., REYES called DIAZ, and the call lasted 62 minutes"
TEXTS = "REYES sent DIAZ 12 texts between May 1 and May 9, 2026"
CARRIED = (
    "On May 5, 2026, REYES called DIAZ at 9:05 p.m. The call lasted 45 seconds. At 9:10 p.m. "
    "REYES texted DIAZ. On May 6, 2026, MORA called DIAZ at 7:15 a.m. for 3 minutes."
)
LISTED = (
    "On May 5, 2026, REYES called DIAZ at 9:05 p.m. for 45 seconds, at 9:10 p.m. for 62 seconds "
    "and at 9:20 p.m. for 3 minutes."
)
HALVES = "MORA called DIAZ at 9:05 a.m. REYES called DIAZ at 9:05 p.m."


def elsewhere(text: str, paragraph: str, span: str) -> list[str]:
    return [w for k, w in said(text, paragraph, span=span) if k == "elsewhere"]


@pytest.mark.parametrize(
    ("text", "paragraph", "span", "words"),
    [
        (f"{FIRST[:-10]}45 minutes.", TWO_CALLS, FIRST, ["45 minutes"]),
        ("At 9:05 p.m. on May 5, 2026, REYES called DIAZ for forty-five minutes.", TWO_CALLS,
         FIRST, ["forty-five minutes"]),
        ("REYES called DIAZ at 9:05 p.m. on May 9, 2026 for 62 minutes.", TWO_CALLS, FIRST,
         ["May 9, 2026"]),
        ("REYES called DIAZ at 9:40 a.m. on May 5, 2026.", TWO_CALLS, FIRST, ["9:40 a.m."]),
        # the span names the words of both calls
        ("REYES called DIAZ at 9:05 p.m. on May 5, 2026 for 45 minutes.", TWO_CALLS, TWO_CALLS,
         ["45 minutes"]),
        ("REYES sent DIAZ 31 texts between May 1 and May 9, 2026.", TWO_CALLS, TEXTS, ["31"]),
        # the paragraph has the number, but of nothing that lasted
        ("REYES called DIAZ at 9:05 p.m. on May 5, 2026 for 31 minutes.", TWO_CALLS, FIRST,
         ["31 minutes"]),
        ("REYES sent DIAZ 12 texts from (555) 555-0177 between May 1 and May 9, 2026.", TWO_CALLS,
         TEXTS, ["(555) 555-0177"]),
        # its own sentence gives no date, no length, no time
        ("At 9:10 p.m. on May 6, 2026, REYES texted DIAZ.", CARRIED, "At 9:10 p.m. REYES texted",
         ["May 6, 2026"]),
        ("REYES called DIAZ at 9:05 p.m. on May 5, 2026 for 3 minutes.", CARRIED,
         "REYES called DIAZ at 9:05 p.m.", ["3 minutes"]),
        ("The 9:10 p.m. call from REYES to DIAZ on May 5, 2026 lasted 45 seconds.", CARRIED,
         "The call lasted 45 seconds.", ["9:10 p.m."]),
        # one sentence that lists several records
        ("REYES called DIAZ at 9:05 p.m. on May 5, 2026 for 62 seconds.", LISTED, LISTED,
         ["62 seconds"]),
        # the same time in the other half of the day, and the same day of another year
        ("REYES called DIAZ at 9:05 a.m.", HALVES, "REYES called DIAZ at 9:05 p.m.",
         ["9:05 a.m."]),
        ("REYES called DIAZ on May 4, 2025.",
         "REYES called DIAZ on May 4, 2026. On May 4, 2025, he called MORA.",
         "REYES called DIAZ on May 4, 2026.", ["May 4, 2025"]),
    ],
)  # fmt: skip
def test_a_fact_of_another_record_is_named(text, paragraph, span, words) -> None:
    assert elsewhere(text, paragraph, span) == words


@pytest.mark.parametrize(
    ("text", "paragraph", "span"),
    [
        (f"{FIRST}.", TWO_CALLS, FIRST),
        ("At 21:05 on May 5, 2026, REYES called DIAZ for 62 minutes.", TWO_CALLS, FIRST),
        ("REYES sent DIAZ twelve texts between May 1 and May 9, 2026.", TWO_CALLS, TEXTS),
        # the date and the time of the sentence it goes on from
        ("At 9:10 p.m. on May 5, 2026, REYES texted DIAZ.", CARRIED, "At 9:10 p.m. REYES texted"),
        ("The 9:05 p.m. call from REYES to DIAZ on May 5, 2026 lasted 45 seconds.", CARRIED,
         "The call lasted 45 seconds."),
        ("REYES called DIAZ at 9:10 p.m. on May 5, 2026 for 62 seconds.", LISTED, LISTED),
        # the claim is about both
        ("REYES called DIAZ for 62 minutes on May 5, 2026 and 45 minutes on May 9, 2026.",
         TWO_CALLS, TWO_CALLS),
        # how long before is not how long it lasted
        ("At 5:51 a.m. REYES called DIAZ, and the call lasted 3 minutes.",
         "At 5:51 a.m., twelve minutes before the 6:03 a.m. text, REYES called DIAZ, and the call "
         "lasted 3 minutes.", "REYES called DIAZ, and the call lasted 3 minutes"),
    ],
)  # fmt: skip
def test_a_fact_of_the_claims_own_record_is_not_named(text, paragraph, span) -> None:
    assert elsewhere(text, paragraph, span) == []


AROUND = "ZELMAN did not call OSTREL on May 9, 2026. {} A later call lasted 45 seconds."
SAME = {
    "unanswered": [
        "PELLIC called MARBIN at 9:05 p.m., but MARBIN did not answer.",
        "MARBIN failed to answer the call PELLIC placed at 9:05 p.m.",
        "PELLIC's 9:05 p.m. call to MARBIN went unanswered.",
        "PELLIC called MARBIN at 9:05 p.m. and got no answer.",
        "At 9:05 p.m., PELLIC called MARBIN without getting an answer.",
    ],
    "answered": [
        "PELLIC called MARBIN at 9:05 p.m., and MARBIN answered.",
        "At 9:05 p.m., PELLIC called MARBIN, who answered.",
        "PELLIC's 9:05 p.m. call to MARBIN was answered.",
    ],
    "unread": [
        "The message PELLIC sent MARBIN at 9:05 p.m. was not read.",
        "The message PELLIC sent MARBIN at 9:05 p.m. remained unread.",
        "MARBIN left the message PELLIC sent at 9:05 p.m. unread.",
    ],
    "read": [
        "The message PELLIC sent MARBIN at 9:05 p.m. was read.",
        "MARBIN read the message PELLIC sent at 9:05 p.m.",
    ],
    "no reply": [
        "MARBIN did not reply to the text PELLIC sent at 9:05 p.m.",
        "PELLIC texted MARBIN at 9:05 p.m. and received no response.",
        "PELLIC's 9:05 p.m. text to MARBIN got no reply.",
    ],
    "no reply from the other": [
        "PELLIC did not reply to the text MARBIN sent at 9:05 p.m.",
        "MARBIN texted PELLIC at 9:05 p.m. and received no response.",
    ],
    "reply": ["MARBIN replied to the text PELLIC sent at 9:05 p.m."],
}
CALLED = "Item 1 lists {} calls from PELLIC to MARBIN on May 5, 2026."
SAME |= {
    kind: [CALLED.format(n) for n in numbers]
    for kind, numbers in {
        "least": ("at least 39", "not fewer than thirty-nine", "a minimum of 39", "39 or more"),
        "about": ("about 39", "some 39", "approximately thirty-nine"),
        "only": ("only 39", "just 39"),
        "bare": ("39", "thirty-nine"),
        "more": ("more than 39", "upwards of 39"),
    }.items()
}
FAMILIES = (
    ("unanswered", "answered"),
    ("unread", "read"),
    ("no reply", "no reply from the other", "reply"),
    ("least", "about", "only", "bare", "more"),
)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("around", ["{}", AROUND])
def test_other_words_for_the_same_are_not_named_and_for_the_opposite_are(family, around) -> None:
    wrong = []
    for meant in family:
        for sentence in SAME[meant]:
            for claimed in family:
                for text in SAME[claimed]:
                    found = said(text, around.format(sentence), span=sentence)
                    if bool(found) != (meant != claimed):
                        wrong.append((sentence, text, found))
    assert wrong == []


@pytest.mark.parametrize(
    ("text", "paragraph"),
    [
        ("The call lasted a minimum of 16 minutes.", "The call lasted 16 or more minutes."),
        ("REYES texted DIAZ on or about March 5, 2026.",
         "REYES texted DIAZ on or about Tuesday, March 5, 2026."),
        ('DIAZ wrote "where are you".', '"where are you", DIAZ wrote. REYES is not PETROV.'),
        ('DIAZ wrote "only 2 left".', 'REYES was not at home. "only 2 left", DIAZ wrote.'),
        ("REYES sent no texts between May 5 and May 9, 2026.",
         "Between May 5 and May 9, 2026, REYES sent no texts."),
        ("There were no calls between March 5, 2026 and March 9, 2026.",
         "There were no calls from Mar. 5, 2026 through Mar. 9, 2026."),
    ],
)  # fmt: skip
def test_the_same_limit_in_other_words_is_not_named(text, paragraph) -> None:
    assert said(text, paragraph, "absence", paragraph.split(". ")[0]) == []


def test_no_claim_or_paragraph_stays_in_memory_once_a_case_is_locked() -> None:
    """The reading of a text is kept, with the text, for the next claim of its paragraph, and
    dropped with the case's key."""
    cached = {name: f for name, f in vars(limits).items() if hasattr(f, "cache_info")}
    for read in cached.values():
        read(CALLS)
    assert cached and all(f.cache_info().currsize for f in cached.values())
    encryption.forget_all()
    assert {name for name, f in cached.items() if f.cache_info().currsize} == set()
