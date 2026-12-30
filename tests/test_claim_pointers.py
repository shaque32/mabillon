"""Where a claim's missing date, table row or cited paragraph stands (core/claims/pointers.py)."""

from __future__ import annotations

import html
import re
from typing import get_args

import pytest

from core.claims.pointers import Kind, Pointer, _written, pointers
from core.contracts import GovDocParagraph
from core.ingest.govdoc import WholeParagraph
from ui import setup_claims

DOC = [
    ("1", 'On May 2, 2026, officers searched a storage unit (the "UNIT SEARCH"). It was full.'),
    ("2", "On May 4, 2026 at 3:10 p.m., VANN texted ROSS. The call log lists no other contact."),
    ("3", 'At 8:15 p.m., VANN texted ROSS "running late". ROSS answered at 8:17 p.m.'),
    (
        "4",
        'Later that night, ROSS texted "ok". The message of May 9 and that of May 11 are longer.',
    ),
    (None, "Table 2. Calls between VANN and ROSS"),
    (
        None,
        "Row  Date  Time\n1  05/04/2026  9:00 a.m.\n2  05/04/2026  9:30 a.m.\n12  05/05/2026  noon",
    ),
    ("5", "The call in row 2 of Table 2 was not answered. The call in row 9 was short."),
    ("6", "On the day of the flood, at 1712 hours, VANN called ROSS. At 1715 hours ROSS called."),
    ("7", "The same records show no calls after 9 p.m. on May 4, 2026."),
]


def _doc(rows=DOC, govdoc: str = "gd1") -> list[GovDocParagraph]:
    return [
        GovDocParagraph(
            id=f"para:{govdoc}:{n}",
            govdoc_id=govdoc,
            page=1,
            para_no=n,
            label=label,
            char_start=0,
            char_end=len(text),
            text=text,
        )
        for n, (label, text) in enumerate(rows, start=1)
    ]


def _at(n: int) -> str:
    return f"para:gd1:{n}"


def test_a_claim_with_its_own_date_points_nowhere():
    for text in (
        "On May 4, 2026 at 3:10 p.m., VANN texted ROSS.",
        "VANN texted ROSS at 1510 hours on 05/04/2026.",
        "VANN texted ROSS at 1510 hours on 5/4/26.",
        "VANN texted ROSS at 3:10 p.m. on 2026-05-04.",
        "VANN is the user of the account.",  # no time at all: nothing is missing
        "VANN and ROSS spoke at night in May 2026, later that week.",
    ):
        assert pointers(text, _at(3), _doc()) == (), text


def test_a_time_with_no_date_points_to_the_last_dated_sentence_before_it():
    got = pointers('At 8:15 p.m., VANN texted ROSS "running late".', _at(3), _doc())
    assert got == (
        Pointer(
            "date_before", "8:15 p.m.", _at(2), ("On May 4, 2026 at 3:10 p.m., VANN texted ROSS.",)
        ),
    )


def test_a_date_written_day_first_is_a_date():
    doc = _doc(
        [
            ("1", "On May 1, 2026, VANN left."),
            ("2", "On 4 May 2026, VANN texted ROSS. At 9:15 p.m., ROSS called VANN."),
            ("3", "On May 4 and 6, 2026, VANN left. At 9 p.m. he called."),
        ]
    )
    (p,) = pointers("At 9:15 p.m., ROSS called VANN.", _at(2), doc)
    assert (p.kind, p.paragraph_id, p.words) == ("date_here", _at(2), ("4 May 2026",))
    for said in ("On 4 May", "On the 4th of May", "On 4 May 2026"):
        assert pointers(f"{said} at 9:15 p.m., ROSS called VANN.", _at(2), doc) == ()
    (p,) = pointers("At 9 p.m. he called.", _at(3), doc)
    assert p.words == ("May 4 and 6, 2026",)


def test_a_claim_that_says_its_day_without_a_month_is_pointed_out():
    """Code gives such a paragraph no day (core/claims/days.py), so Set up has to say it."""
    doc = _doc([("1", "On May 4, 2026, VANN left."), ("2", "He called.")])
    for text, said in (
        ("On the 7th, VANN called ROSS.", "On the 7th"),
        ("The following Monday, VANN called ROSS.", "following Monday"),
        ("Two hours later, VANN called ROSS.", "hours later"),
        ("The evening after, VANN called ROSS.", "The evening after"),
        ("Over the weekend, VANN called ROSS.", "Over the weekend"),
        ("At 9 p.m. on Monday, VANN called ROSS.", "9 p.m."),
    ):
        (p,) = pointers(text, _at(2), doc)
        assert (p.kind, p.said, p.paragraph_id) == ("date_before", said, _at(1)), text
    assert pointers("VANN lived on 7th Street.", _at(2), doc) == ()


def test_a_date_in_quoted_words_is_not_the_claims_date():
    """And neither is one in a message the document quotes."""
    doc = _doc([("1", "On May 4, 2026 VANN left."), ("2", 'At 9 p.m. ROSS wrote "back June 3".')])
    (p,) = pointers('At 9 p.m. ROSS wrote "back June 3".', _at(2), doc)
    assert (p.kind, p.paragraph_id) == ("date_before", _at(1))
    assert pointers('ROSS wrote "see you at 9 p.m."', _at(2), doc) == ()


def test_the_claims_own_paragraph_comes_first_with_every_date_it_writes():
    """Two dates: the examiner picks. Code never does."""
    got = pointers('Later that night, ROSS texted "ok".', _at(4), _doc())
    assert got == (Pointer("date_here", "Later that night", _at(4), ("May 9", "May 11")),)


def test_a_day_named_only_by_an_event_never_gets_the_nearest_date():
    """The nearest date before "on the day of the flood" can be any other day, and a wrong day can
    become a wrong Contradicted. So the pointer names the event and no date."""
    for text, said in (
        ("On the day of the flood, at 1712 hours, VANN called ROSS.", "On the day of the flood"),
        # the claim lost the words, the paragraph has them
        ("At 1715 hours ROSS called VANN.", "On the day of the flood"),
    ):
        assert pointers(text, _at(8), _doc()) == (Pointer("event", said, None, ()),)


def test_an_event_the_document_defines_points_to_its_definition():
    for text in (
        "Two days after the UNIT SEARCH, VANN texted ROSS.",
        "VANN did not text ROSS during the UNIT SEARCH.",
    ):
        (p,) = pointers(text, _at(3), _doc())
        assert (p.kind, p.said, p.paragraph_id) == ("defined", "UNIT SEARCH", _at(1))
        assert p.words == ('On May 2, 2026, officers searched a storage unit (the "UNIT SEARCH").',)
        # the expert has entered that event: the audit reads it, so nothing is missing
        assert pointers(text, _at(3), _doc(), entered=("UNIT SEARCH",)) == ()
    # a defined name that dates nothing
    assert pointers("ROSS rented the UNIT SEARCH.", _at(3), _doc()) == ()


def test_an_event_is_found_however_the_document_names_it():
    doc = _doc(
        [
            ("1", 'Item 1 (the "BLUE PHONE") is a phone. It was found on May 1, 2026.'),
            ("2", 'On May 2, 2026, a shop was hit. That is referred to below as the "SHOP JOB".'),
            ("3", "On the night of the SHOP JOB, VANN called ROSS. ROSS called back at 9 p.m."),
        ]
    )
    want = ("On May 2, 2026, a shop was hit.",)
    for text in (
        "On the day after the SHOP JOB, VANN called ROSS.",
        "ROSS called VANN back at 9 p.m.",  # only the paragraph still names the event
    ):
        (p,) = pointers(text, _at(3), doc)
        assert (p.kind, p.said, p.paragraph_id, p.words) == ("defined", "SHOP JOB", _at(2), want)
    # a phone is no event: a time counted from its text names no day
    got = pointers("ROSS called two days after the BLUE PHONE's text.", _at(1), doc)
    assert got == ()


def test_a_cited_paragraph_is_pointed_to():
    doc = _doc()
    (p,) = pointers("The messages described in paragraph 3 were on the phone.", _at(9), doc)
    assert (p.kind, p.said, p.paragraph_id) == ("paragraph", "paragraph 3", _at(3))
    got = pointers("The messages in paragraphs 2, 3 and 4 were on the phone.", _at(9), doc)
    assert [(p.said, p.paragraph_id) for p in got] == [
        ("paragraph 2", _at(2)),
        ("paragraph 3", _at(3)),
        ("paragraph 4", _at(4)),
    ]
    assert [p.paragraph_id for p in pointers("Findings 2 and 3 agree.", _at(9), doc)] == [
        _at(2),
        _at(3),
    ]
    # its own number, and a number no paragraph carries
    assert pointers("As paragraph 7 and paragraph 40 say, ROSS called.", _at(9), doc) == ()


def test_a_table_row_is_copied_from_the_table():
    got = pointers("The call in row 2 of Table 2 was not answered.", _at(7), _doc())
    assert got == (
        Pointer("table", "row 2 of Table 2", _at(6), ("Row Date Time", "2 05/04/2026 9:30 a.m.")),
    )
    # the table is named only in the paragraph
    (p,) = pointers("The call in row 1 was short.", _at(7), _doc())
    assert p.words == ("Row Date Time", "1 05/04/2026 9:00 a.m.")
    (p,) = pointers("The calls in rows 1 through 2 of Table 2 were short.", _at(7), _doc())
    assert len(p.words) == 3


def test_a_row_the_table_does_not_have_shows_no_row():
    """Row 9 is not there, and "1" never matches row 12."""
    (p,) = pointers("The call in row 9 of Table 2 was short.", _at(7), _doc())
    assert (p.kind, p.paragraph_id, p.words) == ("table", _at(5), ())
    assert pointers("The call in row 1 of Table 5 was short.", _at(7), _doc()) == ()


def test_a_row_gives_the_date_so_the_time_needs_no_other_pointer():
    got = pointers("The 9:30 a.m. call in row 2 of Table 2 was not answered.", _at(7), _doc())
    assert [p.kind for p in got] == ["table"]


def test_the_same_records_point_to_the_paragraph_before():
    text = "The same records show no calls after 9 p.m. on May 4, 2026."
    (p,) = pointers(text, _at(9), _doc())
    assert (p.kind, p.said, p.paragraph_id) == ("before", "The same records", _at(8))
    # "the same" later in its paragraph can mean something the paragraph itself names
    doc = _doc([("1", "x"), ("2", "Toll records list calls. The same records list texts.")])
    assert pointers("The same records list texts.", _at(2), doc) == ()


def test_only_the_same_document_is_read():
    other = _doc([("1", "On June 1, 2026, ROSS called.")], govdoc="gd0")
    doc = [*other, *_doc([("1", "At 9 p.m., ROSS called.")])]
    (p,) = pointers("At 9 p.m., ROSS called.", _at(1), doc)
    assert (p.kind, p.paragraph_id) == ("no_date", None)


def test_every_word_shown_is_the_documents():
    doc = _doc()
    folded = {p.id: " ".join(p.text.split()) for p in doc}
    for para in doc:
        for text in (para.text, "At 9 p.m., ROSS called about row 2 of Table 2 and paragraph 3."):
            for p in pointers(text, para.id, doc):
                assert all(w in folded[p.paragraph_id] for w in p.words)


@pytest.mark.parametrize(
    ("said", "sure", "may"),
    [
        ("On 05/07/2026 he called VANN.", ["05/07/2026"], ["05/07/2026"]),
        ("Date of incident: 05-07-2026", [], ["05-07-2026"]),
        ("On 05-07-2026 ROSS left.", ["05-07-2026"], ["05-07-2026"]),
        # no word settles these: shown as the paragraph's words, never as the date before a claim
        ("On 5/7 he called VANN.", [], ["5/7"]),
        ("From 5/7 to 5/9 ROSS called.", [], ["5/7", "5/9"]),
        ("ROSS left from 05-07-26 to 05-09-26.", [], ["05-07-26", "05-09-26"]),
        ("About 1/2 block from the 7/11 on Main Street", [], ["1/2", "7/11"]),
        ("See Complaint 12-05-2026.", [], ["12-05-2026"]),
        ("The case number is CR-05-07-26, not CR-05-07-2027.", [], ["05-07-26", "05-07-2027"]),
        ("VANN bought a total of 1/2, and left.", [], ["1/2"]),
        ("between 1/4 and 1/2 ounce of it", [], []),
        ("about 1/2 of the calls", [], []),
        ("iOS 16.1.2 phone, used 24/7", [], []),
        ("On 01-02-26 a full extraction was made.", [], ["01-02-26"]),
        ("VANN's date of release 05-07-2026 was set.", [], ["05-07-2026"]),
    ],
)
def test_a_number_that_may_be_a_date_is_told_apart(said, sure, may) -> None:
    assert [said[a:b] for a, b in _written(said)] == sure
    assert [said[a:b] for a, b in _written(said, or_may=True)] == may


def test_a_nearer_number_that_may_be_a_date_is_shown_beside_the_last_date() -> None:
    claim = "At 9:15 p.m., ROSS called VANN."
    dated, store = "On May 4, 2026, VANN left.", "VANN met ROSS at the 7/11 on Main Street."
    (p,) = pointers(claim, _at(3), _doc([("1", dated), ("2", store), ("3", claim)]), ())
    assert (p.kind, p.paragraph_id, p.words) == ("may_before", _at(2), (dated, store))
    (p,) = pointers(claim, _at(2), _doc([("1", store), ("2", claim)]), ())
    assert (p.kind, p.words) == ("may_before", (store,))
    (p,) = pointers(claim, _at(3), _doc([("1", store), ("2", dated), ("3", claim)]), ())
    assert (p.kind, p.words) == ("date_before", (dated,))


def test_a_claim_with_a_number_that_may_be_a_date_is_not_said_to_have_none() -> None:
    claim = "ROSS called VANN after 1/2, at 9:15 p.m."
    assert pointers(claim, _at(1), _doc([("1", claim)]), ()) == ()


def test_a_later_number_in_the_dated_paragraph_is_shown_too() -> None:
    claim, words = (
        "At 9:15 p.m., ROSS called VANN.",
        ("On May 4, 2026, VANN left.", "On 1/2 he came."),
    )
    (p,) = pointers(claim, _at(2), _doc([("1", " ".join(words)), ("2", claim)]), ())
    assert (p.kind, p.paragraph_id, p.words) == ("may_before", _at(1), words)


def test_the_defining_sentence_is_shown_when_its_date_is_in_digits() -> None:
    said = 'On 1/2, officers searched a unit (the "SEARCH").'
    text = f"{said} The report was signed on May 9, 2026."
    claim = "ROSS called VANN after the SEARCH."
    (p,) = pointers(claim, _at(2), _doc([("1", text), ("2", claim)]), ())
    assert (p.kind, p.words) == ("defined", (said,))
    # "7/11" does not date an event, and hides no date
    text = 'They met at the 7/11. On May 9, 2026, they went in. They searched it (the "SEARCH").'
    (p,) = pointers(claim, _at(2), _doc([("1", text), ("2", claim)]), ())
    assert (p.kind, p.words) == ("defined", ("On May 9, 2026, they went in.",))


NO_DATE = "No date in this claim or its paragraph."
# what Set up says of a claim that leaves "it" open, for each kind the code can find
SAID = {
    "date_here": "No date in this claim. Its paragraph writes \u201cone\u201d and \u201ctwo\u201d: "
    "check the day, then reword.",
    "date_before": f"{NO_DATE} The last date before it may be another day: check, then reword. "
    "The last date before it (page 1, paragraph 2) one two",
    "may_before": f"{NO_DATE} A number before it may be a date: check, then reword. "
    "Dates and numbers before it (up to page 1, paragraph 2) one two",
    "event": "No date in this claim. Its paragraph gives the day only as \u201cit\u201d: find that "
    "day in the document, then reword.",
    "no_date": "No date in this claim, and the document writes none before it.",
    "defined": "This claim is dated only by \u201cit\u201d. Enter that event, or reword the claim. "
    "Where the document defines it (page 1, paragraph 2) one two",
    "table": "\u201cit\u201d points to page 1, paragraph 2 one two",
    "paragraph": f"\u201cit\u201d points to page 1, paragraph 2 {DOC[1][1]}",
    "before": f"\u201cit\u201d points to page 1, paragraph 2 {DOC[1][1]}",
}


@pytest.mark.parametrize("kind", get_args(Kind))
def test_set_up_has_words_of_its_own_for_every_kind(monkeypatch, kind) -> None:
    """So a kind that is added never borrows the words of another, which would be untrue of it."""
    p = _doc()[1]
    found = Pointer(kind, "it", p.id, ("one", "two"))
    monkeypatch.setattr(setup_claims.Claims, "open_ends", lambda self, id: (found,))
    paras = (WholeParagraph(p, p.text, (p.id,), (1,), (0,)),)
    c = setup_claims.Claims(None, paras, {}, {}, {"gd1": "Affidavit"}, frozenset())  # type: ignore[arg-type]
    said = re.sub(r"</(?:p|summary)>|<br>", " ", setup_claims._open_ends(c, "C1"))
    assert html.unescape(re.sub(r"<[^>]+>", "", said)).strip() == SAID[kind]
