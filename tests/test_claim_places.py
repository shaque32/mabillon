"""The one earlier place claim proposal sends beside a paragraph (core/claims/places.py)."""

from __future__ import annotations

import pytest

from core.claims import places
from tests.test_claim_pointers import _at, _doc


def _pick(*rows: str | tuple[str | None, str], n: int | None = None) -> places.Place | None:
    """What is picked for paragraph n (the last one) of a document with these paragraphs."""
    labelled = [r if isinstance(r, tuple) else (str(i), r) for i, r in enumerate(rows, 1)]
    doc = _doc(labelled)
    return places.pick(doc[(n or len(doc)) - 1], doc)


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


FULL = "On Feb. 20, 2026, at 9:14 p.m., VANN texted ROSS."


@pytest.mark.parametrize(
    ("rows", "day"),
    [
        ([FULL, "Later in the evening of Feb. 20, at 11:02 p.m., ROSS replied."], "Feb. 20, 2026"),
        ([FULL, "On February 20, and again on Feb. 20, ROSS replied."], "Feb. 20, 2026"),
        ([FULL.replace("2026", "2025"), FULL, "On Feb. 20 ROSS replied."], None),  # two years
        ([FULL, "On Feb. 21 ROSS replied."], None),  # no year is worked out
        ([FULL, "On Feb. 20 and Feb. 21 ROSS replied."], None),  # it would fit one of the two
        ([FULL, "On Feb. 20, 2026, ROSS replied; on Feb. 20 he called."], None),
        (["VANN had it from Feb. 18-20, 2026.", "On Feb. 20 ROSS replied."], None),
        (['VANN wrote "due Feb. 20, 2026".', "On Feb. 20 ROSS replied."], None),
        (["On Feb. 20 VANN texted ROSS.", "On Feb. 20 ROSS replied."], None),
        ([FULL, "On Friday, Feb. 20, ROSS replied."], "Feb. 20, 2026"),
        ([FULL, "On Monday, Feb. 20, ROSS replied."], None),  # that was another year
        ([FULL, "On Feb. 20 (Monday) ROSS replied."], None),
    ],
)  # fmt: skip
def test_a_day_without_its_year_gets_the_sentence_that_writes_both(rows, day):
    got = _pick(*rows)
    assert (got and got.day) == day
    if got:
        assert (got.kind, got.name, got.words) == ("date", "paragraph 1", FULL)
        assert places.stray_days("ROSS replied on Feb. 20, 2025.", rows[-1], [got]) == [
            "Feb. 20, 2025"
        ]
        assert places.stray_days("ROSS replied on Feb. 20, 2026.", rows[-1], [got]) == []


def test_no_year_when_a_later_paragraph_gives_the_day_another_one():
    rows = [FULL, "On Feb. 20 ROSS replied.", "VANN was born on Feb. 20, 1990."]
    assert _pick(*rows, n=2) is None
    assert _pick(*rows[:2], n=2) is not None
