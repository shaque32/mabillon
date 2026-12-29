"""The one earlier place claim proposal sends beside a paragraph (core/claims/places.py)."""

from __future__ import annotations

import pytest

from core.claims import places
from core.claims.pointers import pointers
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


def _rows_of(*table: str, own: str = "The call in row 2 of Table 2 was short.") -> str | None:
    got = _pick(TABLE[0], *((None, t) for t in table), ("1", own))
    return got.words if got else None


@pytest.mark.parametrize(
    "table",
    [
        ("Date  Time\n30 April 2026  7:05 p.m.\n1 May 2026  7:10 p.m.\n2 May 2026  7:15 p.m.",),
        ("Date  Time\n1 May 2026  7:10 p.m.\n2 May 2026  7:15 p.m.",),
        ("Calls  Number\n14  555-0118\n2  555-0119",),
        ("Calls  Number\n1  555-0118\n3  555-0119\n2  555-0120",),
        ("Calls  Number\n-  555-0118\n1  555-0119\n2  555-0120",),
        ("From  To\nVANN  ROSS\nROSS  VANN", "1. The first phone\n2. The second phone"),
    ],
)
def test_no_row_from_a_table_that_does_not_number_them(table):
    assert _rows_of(*table) is None
    doc = _doc([TABLE[0], *((None, t) for t in table), ("1", "Row 2 of Table 2 was short.")])
    (p,) = pointers("Row 2 of Table 2 was short.", doc[-1].id, doc)
    assert (p.kind, p.words) == ("table", ())


def test_a_table_numbered_without_a_heading_is_read_by_its_numbers():
    body = "1  05/04/2026  9:00 a.m.\n2  05/04/2026  9:30 a.m."
    for table in (body, f"No.  Date  Time\n{body}", f"Date  Time\n{body}"):
        assert (_rows_of(table) or "").splitlines()[-1] == "2  05/04/2026  9:30 a.m."
    # on to the next page, and a row wrapped under a "Row" heading
    assert _rows_of("Row  Date\n1  May 4\n   again", "2  May 5\n3  May 6") == "2  May 5"


def test_a_range_of_rows_written_backwards_stops_nothing():
    table = "Row  Date\n" + "\n".join(f"{n}  05/0{n}/2026" for n in range(1, 7))
    want = "Row  Date\n3  05/03/2026\n4  05/04/2026\n5  05/05/2026"
    assert _rows_of(table, own="Table 2, rows 5 to 3, show calls.") == want
    assert _rows_of(table, own="Table 2, rows 3 to 5, show calls.") == want
    for own in ("In row 5 - 3 minutes later - of", "In row 3 - 5 minutes later - of"):
        assert _rows_of(table, own=f"{own} Table 2, he called.") is None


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


def test_a_day_without_its_year_gets_none_from_the_same_day_elsewhere():
    assert _pick(FULL, "On Feb. 20 at 11:02 p.m. ROSS replied.") is None
    assert _pick("VANN was born on Feb. 20, 1990.", "On Feb. 20 ROSS replied.") is None


def test_a_tables_name_right_above_its_columns_does_not_hide_them():
    one = (None, f"{TABLE[0][1]}\n{TABLE[1][1]}")
    got = _pick(one, ("1", "The call in row 2 of Table 2 was short."))
    assert got is not None
    assert got.words.splitlines() == [
        "Table 2. Calls between VANN and ROSS",
        "Row  Date  Time",
        "2  05/04/2026  9:30 a.m.",
    ]


def test_a_row_on_a_tables_next_page_comes_without_the_row_before_it() -> None:
    first = "Table 1. Calls\nRow  Date  Time\n1  05/04/2026  9:05 a.m.\n2  05/05/2026  9:10 a.m."
    wrapped = "wrapped note of row 2, on 05/09/2026"
    second = f"{wrapped}\nRow  Date  Time\n6  05/06/2026  9:33 a.m."
    own = "The call in row 6 of Table 1 was short."
    got = _pick((None, first), (None, second), ("1", own))
    assert got is not None and got.words == "Row  Date  Time\n6  05/06/2026  9:33 a.m."
    doc = _doc([(None, first), (None, second), ("1", own)])
    (shown,) = pointers(own, doc[-1].id, doc)
    assert shown.words == ("Row Date Time", "6 05/06/2026 9:33 a.m.")


def test_a_date_in_digits_told_in_words_is_not_a_stray_one() -> None:
    para = "On 5/7/2026, ROSS answered the message quoted in paragraph 3."
    assert places.stray_days("On May 7, 2026, ROSS answered the message.", para, ()) == []
    assert places.stray_days("On May 8, 2026, ROSS answered the message.", para, ()) != []
    assert places.stray_days("On July 5, 2026, ROSS answered the message.", para, ()) != []


@pytest.mark.parametrize(
    "day", ["7MAY2026", "07MAY26", "7/May/2026", "7-May-26", "5/7", "05.07.2026"]
)
def test_a_date_in_any_short_form_is_not_a_stray_one(day) -> None:
    para = f"On {day}, ROSS answered the message quoted in paragraph 3."
    year = "" if day == "5/7" else ", 2026"
    assert places.stray_days(f"On May 7{year}, ROSS answered the message.", para, ()) == []
    assert places.stray_days(f"On May 8{year}, ROSS answered the message.", para, ()) != []


def test_a_range_in_digits_gives_both_days_and_a_day_without_its_year_gives_none() -> None:
    for para, y in (("Between 5/7/2026-5/9/2026, ROSS wrote.", ", 2026"), ("5/7-5/9: ROSS.", "")):
        assert places.stray_days(f"Between May 7{y} and May 9{y}, ROSS wrote.", para, ()) == []
    claim = "On May 7, 2025, VANN answered."
    assert places.stray_days(claim, "On 5/7, VANN answered.", ()) == ["May 7, 2025"]
    assert places.stray_days(claim, "In 2025, on 5/7, VANN answered.", ()) == []


@pytest.mark.parametrize(
    "said",
    ["On or about 5-7-2026,", "On Thursday, 05-07-2026,", "Between 5-7-2026 and 5-9-2026,"]
    + ["05-07-2026,", "On\n5-7-26,", "On 07MAY 2026,", "On 07-MAY26,", "From 5.7.2026 on,"],
)
def test_a_date_with_dashes_is_read_whatever_stands_before_it(said) -> None:
    text = f"{said} at 9:15 p.m., VANN texted ROSS."
    doc = _doc([("1", "On May 1, 2026, ROSS called VANN."), ("2", text)])
    assert pointers(text, doc[-1].id, doc) == ()


@pytest.mark.parametrize(
    "thing", ["running iOS 16.7.10", "with version 7.10.22", "in case number 24-12-1234"]
)
def test_a_version_or_a_case_number_is_no_date(thing) -> None:
    rows = ("On May 1, 2026, ROSS called VANN.", f"The phone, {thing}, was read.")
    doc = _doc([("1", rows[0]), ("2", rows[1]), ("3", "At 9:15 p.m., VANN texted ROSS.")])
    (p,) = pointers(doc[-1].text, doc[-1].id, doc)
    assert p.paragraph_id == doc[0].id


@pytest.mark.parametrize(
    "day", ["5-7-2026", "05.07.2026", "2026/05/07", "5/7", "7MAY2026", "5/7/2026"]
)
def test_set_up_never_says_no_date_beside_a_date_in_digits(day) -> None:
    text = f"On {day} at 9:05 p.m., ROSS called VANN."
    doc = _doc([("1", "On May 1, 2026, ROSS was seen."), ("2", text)])
    assert pointers(text, doc[-1].id, doc) == ()
    doc = _doc([("1", text), ("2", "At 9:15 p.m., VANN texted ROSS.")])
    (p,) = pointers(doc[-1].text, doc[-1].id, doc)
    assert p.kind == ("may_before" if day == "5/7" else "date_before")
    assert p.paragraph_id == doc[0].id


@pytest.mark.parametrize(
    ("said", "days"),
    [
        ("2026/10/12", ["October 12, 2026"]),
        ("20261012", ["October 12, 2026"]),
        ("12-Oct-26", ["October 12, 2026"]),
        ("12OCT2026-14OCT2026", ["October 12, 2026", "October 14, 2026"]),
        ("10/12-14/2026", ["October 12, 2026", "October 14, 2026"]),
        ("10-12-2026-10-14-2026", ["October 12, 2026", "October 14, 2026"]),
    ],
)
def test_a_day_the_paragraph_writes_in_digits_in_any_form_is_not_made_up(said, days) -> None:
    para = f"Between {said}, ROSS called VANN."
    for day in days:
        assert places.stray_days(f"On {day}, ROSS called VANN.", para, ()) == []
    for day in ("October 16, 2026", "November 12, 2026"):
        assert places.stray_days(f"On {day}, ROSS called VANN.", para, ()) == [day]


@pytest.mark.parametrize(
    "said",
    [
        "In 2026, from 5/7-5/9, ROSS called.",
        "In 2026, on 5/7 - 21:20, ROSS called.",
        "In 2026, on 5/7. 3 calls followed.",
        "3. 5/7 at 9:15 p.m. in 2026, ROSS called.",
        "In 2026, on 7 May 21:20, ROSS called.",
        "On May 7, ROSS wrote. The build is 5.7.1. It is of 2026.",
        "On 5/5-6-7/2026, ROSS called.",
        "Between 25/04/2026 - 07/05/2026, ROSS called.",
        "On 07-13.05.2026, ROSS called.",
    ],
)
def test_numbers_beside_a_day_in_digits_do_not_hide_it(said) -> None:
    assert places.stray_days("On May 7, 2026, ROSS called.", said, ()) == []


def test_a_long_run_of_numbers_is_read_quickly() -> None:
    assert len(places._in_digits("5-" * 20_000 + "5")) < 5


def test_a_day_first_date_after_a_paragraph_number_is_read() -> None:
    para = "12. 25.04.2026, at 9:15 p.m., ROSS called VANN."
    assert places.stray_days("On April 25, 2026, ROSS called VANN.", para, ()) == []
    para = "45. 10.07.2026, at 9:15 p.m., ROSS called VANN."
    for day in ("July 10", "October 7"):  # nothing says which stands first
        assert places.stray_days(f"On {day}, 2026, ROSS called VANN.", para, ()) == []
    for number in (5, 25, 45):  # the dot after a paragraph's number is no such dot
        para = f"{number}. 5/7/2026 at 9:15 p.m., ROSS called VANN."
        assert places.stray_days("On July 5, 2026, ROSS called VANN.", para, ()) == ["July 5, 2026"]
        assert places.stray_days("On May 7, 2026, ROSS called VANN.", para, ()) == []
