"""The one earlier place claim proposal sends beside a paragraph (core/claims/places.py)."""

from __future__ import annotations

import pytest

from core.claims import places
from core.contracts import GovDocParagraph
from tests.test_claim_pointers import _at, _doc

SENT = "On May 4, 2026 at 3:10 p.m., VANN texted ROSS."
RUNS_ON = "VANN then drove to the lot, and at 3:40 p.m. ROSS called VANN."


def _pick(*rows: str | tuple[str | None, str], n: int | None = None) -> places.Place | None:
    """What is picked for paragraph n (the last one) of a document with these paragraphs."""
    labelled = [r if isinstance(r, tuple) else (str(i), r) for i, r in enumerate(rows, 1)]
    doc = _doc(labelled)
    return places.pick(doc[(n or len(doc)) - 1], doc)


def test_a_paragraph_that_runs_on_from_the_day_before_it_gets_that_sentence():
    got = _pick(SENT + " ROSS did not answer.", RUNS_ON)
    assert got == places.Place(
        "date", _at(1), "paragraph 1", ((0, len(SENT)),), SENT, "May 4, 2026"
    )


def test_hours_written_for_soldiers_run_on_too():
    got = _pick(
        "The phone sent no iMessages between 2045 and 2115 hours on 05/14/2026.",
        "At 2119 hours the phone sent an iMessage.",
    )
    assert got is not None and got.day == "05/14/2026"


@pytest.mark.parametrize(
    "before",
    [
        "On May 4, 2026, officers extracted the phone. At 3:10 p.m., VANN texted ROSS.",
        "On May 4, 2026 at 3:10 p.m., VANN texted ROSS. On May 6, 2026, ROSS replied.",
        "On May 4, 2026 at 3:10 p.m., VANN texted ROSS. The next day, at 3:20 p.m., ROSS replied.",
        "On or about May 4, 2026, at 3:10 p.m., VANN texted ROSS.",
        "The log has no calls at 3:10 p.m. or later before May 4, 2026.",
        "Between 3:10 p.m. on May 4 and noon on May 5, 2026, VANN texted ROSS.",
        "At 3:10 p.m. VANN texted ROSS.",
        "On May 4, 2026 at 3:10 p.m., VANN texted ROSS. The report shows 19:10 UTC.",
        "On May 4, 2026 at 1:10 p.m., VANN texted ROSS.",  # more than an hour before
        "On May 4, 2026 at 3:50 p.m., VANN texted ROSS.",  # the clock went back
        'VANN texted ROSS "May 4, 2026 at 3:10 p.m. works".',  # a message's own words
        "On Tuesday at 3:10 p.m., VANN texted ROSS.",
        "On May 4, 2026 at 3:10 p.m., the lab extracted the phone.",
        "The last backup of the phone was made at 3:10 p.m. on May 4, 2026.",
    ],
)
def test_no_place_when_the_paragraph_before_does_not_give_one_running_day(before):
    assert _pick(before, RUNS_ON) is None


@pytest.mark.parametrize(
    "text",
    [
        "On May 5, 2026, at 3:40 p.m., ROSS called VANN.",  # it has its own day
        "The next day, at 3:40 p.m., ROSS called VANN.",
        "Two days later, at 3:40 p.m., ROSS called VANN.",
        "On the day of the flood, at 3:40 p.m., ROSS called VANN.",
        "At 3:40 p.m. on Friday, ROSS called VANN.",
        "At 3:40 p.m. ROSS called VANN. At 12:20 a.m. VANN called back.",  # past midnight
        "During the second purchase, at 3:40 p.m., ROSS called VANN.",
        "ROSS usually called VANN at 3:40 p.m.",
        "At 3:40 p.m. on the 5th, ROSS called VANN.",
        "At 3:40 p.m. on 5/9, ROSS called VANN.",
        "At 3:40 p.m. on Christmas Eve, ROSS called VANN.",
        "At 3:40 p.m. in March, ROSS called VANN.",
        "The witness said that at 3:40 p.m. one afternoon ROSS called VANN.",
        "The day he was arrested, ROSS called VANN at 3:40 p.m.",
        "At 3:40 p.m. on the date of the flood, ROSS called VANN.",
        "At 3:40 ROSS called VANN.",  # morning or afternoon is not said
        "ROSS called VANN again.",  # no time, so no date is missed
        'ROSS wrote "3:40 p.m. ok?" to VANN.',
    ],
)
def test_no_place_when_the_paragraph_may_be_about_another_day(text):
    assert _pick(SENT, text) is None


def test_no_place_across_a_heading_or_from_a_paragraph_further_up():
    assert _pick(("1", SENT), (None, "EVIDENCE FROM THE PHONE"), ("2", RUNS_ON)) is None
    assert _pick(SENT, "The phone was new.", RUNS_ON) is None


def test_a_document_with_no_paragraph_numbers_runs_on_too():
    assert _pick((None, SENT), (None, RUNS_ON)) is not None
    assert _pick(("1", SENT), (None, RUNS_ON)) is None  # a footnote


def test_no_place_from_another_document():
    doc = [*_doc([("1", SENT)], "gd1"), *_doc([("2", RUNS_ON)], "gd2")]
    assert places.pick(doc[1], doc) is None


def test_later_that_evening_takes_the_day_of_the_paragraph_before():
    before = "On Feb. 20, 2026, at 7:14 p.m., VANN texted ROSS."
    after = "Later that evening, at 11:02 p.m., ROSS replied to the 7:14 p.m. text of Feb. 20."
    got = _pick(before, after)
    assert got is not None and (got.day, got.words) == ("Feb. 20, 2026", before)
    # "that night" can be after midnight, and "that evening" can follow another day of its own
    assert _pick(before, "Later that night, at 12:40 a.m., ROSS replied.") is None
    assert _pick(before, "On May 2 ROSS slept. Later that evening, at 11:02 p.m., he woke.") is None
    assert _pick(before, "The next evening, at 11:02 p.m., ROSS replied.") is None


def test_a_record_named_by_its_words_or_exact_times_takes_that_records_day():
    log = (
        "The phone holds 17 texts with ROSS on May 4, 2026, all sent between 13:02 and 19:44. "
        'At 13:02 it sent "where my 1500 at."'
    )
    rows = (log, "The call log is empty.")
    got = _pick(*rows, 'The 13:02 message "where my 1500 at" is about a debt.')
    assert got is not None
    assert got.day == "May 4, 2026" and got.words.startswith("The phone holds 17 texts")
    tower = "The records place the phone at the ramp from 20:31 to 20:44 on May 4, 2026 (01:31 UTC on May 5, 2026)."  # noqa: E501
    got = _pick(tower, "The two met at the ramp between 20:31 and 20:44.")
    assert got is not None and got.day == "May 4, 2026"
    again = 'ROSS again wrote "where my 1500 at" that week.'
    assert _pick(*rows, again) is None
    # the same words or hours on two days, and hours so round that they come back
    assert (
        _pick(log, log, "Then nothing.", 'The 13:02 message "where my 1500 at" is a debt.') is None
    )
    round_ = "The phone was at the ramp from 20:00 to 21:00 on May 4, 2026."
    assert _pick(round_, "It is far.", "They met between 20:00 and 21:00.") is None


def test_the_day_of_an_event_only_where_the_document_defines_it_with_one_date():
    defined = 'On May 2, 2026, officers searched a storage unit (the "UNIT SEARCH"). It was full.'
    got = _pick(defined, "It rained.", "On the day of the UNIT SEARCH, VANN texted ROSS.")
    assert got is not None and got.day == "May 2, 2026"
    assert got.words == defined.removesuffix(" It was full.")
    for text in (
        "On the day after the UNIT SEARCH, VANN texted ROSS.",
        "On the night of the UNIT SEARCH, VANN texted ROSS.",  # a night has two dates
        "On the day of the search, VANN texted ROSS.",  # not the defined name
        "Two days before the UNIT SEARCH, VANN texted ROSS.",
    ):
        assert _pick(defined, "It rained.", text) is None, text
    two = 'Between May 2 and May 3, 2026, officers searched a unit (the "UNIT SEARCH").'
    assert _pick(two, "On the day of the UNIT SEARCH, VANN texted ROSS.") is None
    assert _pick(defined, defined, "On the day of the UNIT SEARCH, VANN texted ROSS.") is None


TABLE = [
    (None, "Table 2. Calls between VANN and ROSS"),
    (
        None,
        "Row  Date  Time\n1  05/04/2026  9:00 a.m.\n2  05/04/2026  9:30 a.m.\n12  05/05/2026  noon",
    ),
]


def test_the_cited_rows_come_with_the_column_names():
    got = _pick(*TABLE, ("1", "Table 2 is a list. The calls in rows 1 and 2 were short."))
    assert got is not None
    assert (got.kind, got.name, got.paragraph_id) == ("row", "Table 2", _at(2))
    assert got.words == "Row  Date  Time\n1  05/04/2026  9:00 a.m.\n2  05/04/2026  9:30 a.m."


def test_no_rows_when_one_is_missing_or_the_table_is_not_certain():
    assert _pick(*TABLE, ("1", "The calls in rows 2 and 9 of Table 2 were short.")) is None
    assert _pick(*TABLE, ("1", "The call in row 2 was short.")) is None
    assert _pick(*TABLE, *TABLE, ("1", "The call in row 2 of Table 2 was short.")) is None
    assert _pick(("1", "The call in row 2 of Table 2 was short."), *TABLE, n=1) is None


CITED = (
    'On May 4, 2026, VANN wrote to ROSS. At 10:31 a.m. ROSS replied, "my guy is out." '
    'At 6:38 p.m. ROSS wrote, "got the tickts," and VANN sent 63 photographs.'
)


@pytest.mark.parametrize(
    ("text", "starts"),
    [
        ('"my guy" in the 10:31 a.m. message described in paragraph 1 is KERR.', "At 10:31 a.m."),
        ('I believe "tickts" in the message described in paragraph 1 means pills.', "At 6:38 p.m."),
        ("The logs described in paragraph 1 show 63 photographs.", "At 6:38 p.m."),
    ],
)
def test_the_cited_sentence_is_the_one_the_citing_words_name(text, starts):
    got = _pick(CITED, "The phone was new.", text)
    assert got is not None and got.kind == "paragraph" and got.name == "paragraph 1"
    assert got.words.startswith(starts) and "May 4" not in got.words


def test_a_cited_thing_is_found_by_its_name_when_nothing_else_names_it():
    posted = "The account was new. It posted a Story video on 05/15/2026. I viewed the video."
    got = _pick(posted, "The photo is older than the Story video described in paragraph 1.")
    assert got is not None and got.words == "It posted a Story video on 05/15/2026."


@pytest.mark.parametrize(
    "text",
    [
        "The phone did not contain the messages described in paragraph 1.",  # which of them
        'The court order described in paragraph 1 names "my guy".',  # no record is cited
        "The messages described in paragraphs 1 and 2 were short.",
        'The message described in paragraph 3 says "my guy".',  # itself
        'The message described in paragraph 9 says "my guy".',  # not there
        'The message described in paragraph 1 of Exhibit B says "my guy".',
    ],
)
def test_no_cited_place_when_it_is_not_one_sentence(text):
    assert _pick(CITED, "The phone was new.", text) is None


def test_a_cited_time_is_not_sent_beside_another_day():
    """ "At 10:31 a.m." with no date, beside a paragraph about May 9, invites 10:31 on May 9."""
    text = 'On May {}, 2026, KERR said "my guy" in the 10:31 a.m. message described in paragraph 1.'
    assert _pick(CITED, text.format(9)) is None
    assert _pick(CITED, text.format(4)) is not None


def test_a_cited_name_comes_without_the_next_sentence():
    saved = 'The number is saved under the name "D." On May 5, 2026, the carrier sent records.'
    got = _pick(saved, 'The contact entry "D" (see paragraph 1) was made on May 9, 2026.')
    assert got is not None and got.words == 'The number is saved under the name "D."'


def test_a_date_before_a_time_is_not_an_hour():
    text = "Between 9:02 PM on May 4 and 1:30 AM on May 5, ROSS sent the 10:31 AM reply quoted in paragraph 1."  # noqa: E501
    got = _pick(CITED, text)
    assert got is not None and got.words.startswith("At 10:31 a.m.")


def test_a_later_paragraph_is_never_sent():
    assert _pick('"my guy" in the message described in paragraph 2 is KERR.', CITED, n=1) is None


def test_two_different_places_are_none():
    text = (
        'The call in row 2 of Table 2 came after "my guy" in the message described in paragraph 1.'
    )
    assert _pick(("1", CITED), *TABLE, ("2", text)) is None


def test_the_words_are_the_documents_own():
    doc = _doc([("1", "1. On May 4,\n2026 at 3:10 p.m., VANN\ntexted ROSS."), ("2", RUNS_ON)])
    got = places.pick(doc[1], doc)
    assert got is not None
    assert "\n".join(doc[0].text[s:e] for s, e in got.spans) == got.words
    assert isinstance(doc[0], GovDocParagraph) and got.day == "May 4, 2026"
