"""Quotes, exhibits and the Timeline: things the app and the report said that were untrue (bug
hunt, 2026-12-30). A quote that cuts a number or a word short was found, one whose marks are drawn
another way was not; an exhibit was not searched again after its phone file was replaced, and one
message printed twice counted as two; the Timeline read half a list of days, cut sentences at an
abbreviation and compared a record with a time the clocks showed twice or never. All data is
synthetic."""

from __future__ import annotations

import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path

import pytest

from core.audit.checks._common import _fold_places, fold_text, holds_quote, sentence_aligned
from core.audit.quotes import find_quote, verify_quote
from core.bundle import verify as bundle
from core.claims.limits import lost_limits
from core.contracts import ExcerptSplit
from core.db import connect
from core.enrich.text import extract_terms, quoted, term_matches, tokens
from core.enrich.text import normalize as plain
from core.report.timeline import compute, report_section
from core.restore.match import Body, Index, cuts_short, find, find_every
from core.restore.store import add_exhibit, match_exhibits, stale_reason
from core.review import audit_log
from core.selection.picks import Place, look_up, one_message
from core.timeline.check import TimelineRow, clock_change
from core.timeline.settings import Settings
from core.timeline.stated import StatedTime, read_paragraph, sentences
from eval import run_pipeline
from ui.app import App, Request

NOW = datetime(2026, 12, 30, tzinfo=UTC)
EXPERT = "expert:Test Expert"
NEW_YORK = ["America/New_York"]
PARA = "para:d5661ccd5bf38cb1:3:13"


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("quotes") / "case01.db"
    run_pipeline.build_case("case01", path).close()
    return path


@pytest.fixture
def db(built, tmp_path) -> Path:
    copy = tmp_path / "case.db"
    shutil.copy(built, copy)
    return copy


@pytest.fixture
def conn(db):
    c = connect(db)
    yield c
    c.close()


# ---------------------------------------------------------------- what a quote may cut


@pytest.mark.parametrize(
    ("quote", "body"),
    [
        ("meet me at 5", "meet me at 5:30"),
        ("bring 1", "bring 1,500"),
        ("need 2", "need 2.5 kilos"),
        ("pay 500", "pay 500% more"),
        ("500 to the lot", "bring $500 to the lot"),
        ("need 20", "need 20\u00a0000 now"),
        ("I can", "I can't come"),
        ("I can", "I can\u2019t come"),
        ("t come", "I can't come"),
        ("the car", "the car's gone"),
        ("bring two", "bring two hundred"),
        ("ok,two", "ok,two hundred"),  # no space typed after the mark
        ("bring two", "bring two dozen"),
        ("bring two", "bring two and a half"),
        ("bring 2", "bring 2 dozen"),
        ("bring twenty", "bring twenty two"),
        ("bring twenty", "bring twenty-two"),
        ("two bags", "twenty two bags"),
        ("hundred bucks", "two hundred bucks"),
        ("bring two hundred", "bring two hundred and fifty"),
        ("a dozen eggs", "half a dozen eggs"),
        ("meet at five", "meet at five thirty"),
        ("meet at five", "meet at five thirty tomorrow"),
        ("I paid one", "I paid one twenty"),
    ],
)
def test_a_quote_never_cuts_short(quote: str, body: str) -> None:
    assert find_quote(quote, body) is None
    assert not verify_quote(quote, body)
    assert not holds_quote(quote, body) and not sentence_aligned(quote, body)
    at = body.index(quote)
    assert cuts_short(body, at, at + len(quote))


@pytest.mark.parametrize(
    ("quote", "body"),
    [
        ("meet me at 5", "meet me at 5."),
        ("meet me at 5", "meet me at 5 pm"),
        ("meet me at 5", "not 5:30, meet me at 5"),
        ("bring 1,500", "bring 1,500 now"),
        ("I can't", "I can't come"),
        ("argent", "l'argent est la"),
        ("12125550122", "call +12125550122"),  # a phone number is whole without its plus sign
        ("the cars", "the cars' keys"),
        ("two", "two of us"),
        ("bring two", "bring two or three"),
        ("bring twenty two", "bring twenty two bags"),
        ("hundred bucks", "a hundred bucks"),
        ("see you at ten", "see you at ten and bring it"),
        ("one", "one more day"),
        ("the last one", "the last one ten minutes ago"),
        ("meet at 5", "meet at 5 twenty people come"),
        ("take two", "take two twenty minute breaks"),
        ("the code is 4821", "the code is 4821,3390 is old"),
    ],
)
def test_a_whole_quote_is_still_found(quote: str, body: str) -> None:
    assert verify_quote(quote, body) and holds_quote(quote, body)


@pytest.mark.parametrize(
    ("body", "loose", "near"),
    [
        ("so I can, come", 1, 0),
        ("so I can't come", 0, 0),  # another word, not other punctuation
        ("so I can't, or so I can, come", 1, 0),
    ],
)
def test_a_word_cut_short_is_not_the_same_words(body: str, loose: int, near: int) -> None:
    found = look_up(None, "so, I can", 1, Index([Body("m1", "p", "1", body)]), whole=True)  # type: ignore[arg-type]
    assert (found.found, found.loose, found.near) == (0, loose, near)


@pytest.mark.parametrize(
    ("line", "body", "count"),
    [
        ("bring two: call now", "bring two hundred: call now", 0),
        ("so I can: call now", "so I can't: call now", 0),
        ("the car - call now", "the car\u2019s here - call now", 1),  # its other words differ too
        ("bring two: call now", "call now", 1),
        ("so I can't: call now", "so I can't: call now", 1),
        ("One - call me now", "Two - call me now", 0),  # it may be the message's own
        ("bring two: call now", "bring 2: call now", 0),  # numbers are compared as written
    ],
)
def test_a_line_is_not_found_by_its_last_words_past_a_cut(line: str, body: str, count) -> None:
    index = Index([Body("m1", "p", "1", body)])
    assert len(find_every(line, index).found) == find(line, index).total == count


def test_a_line_with_another_number_in_words_is_not_other_punctuation() -> None:
    found = look_up(None, "bring, two", 1, Index([Body("m1", "p", "1", "bring two hundred")]))  # type: ignore[arg-type]
    assert (found.found, found.loose, found.near) == (0, 0, 1)


def test_a_later_whole_place_is_found_past_one_that_is_cut() -> None:
    body = "need 2.5  or need 2"
    assert find_quote("need 2", body) == (13, 19)
    assert holds_quote("need 2", body)  # the fold closes the two spaces before it


@pytest.mark.parametrize(
    ("quote", "body"),
    [
        ("meet me at 5", "ok \ufe0f meet me at 5:30"),
        ("meet me at 5", "ok\t\ufe0e\nmeet me at 5:30"),
        ("I can", "ok \ufe0f I can't"),
        ("x at 5", "x \ufe0f at 5:30"),
        ("bring two", "ok \ufe0e bring two hundred"),
    ],
)
def test_a_style_mark_beside_a_space_hides_no_cut(quote: str, body: str) -> None:
    assert not holds_quote(quote, body) and not sentence_aligned(quote, body)


def test_every_character_of_the_fold_has_its_place_in_the_body() -> None:
    draw = random.Random(5)  # noqa: S311
    for _ in range(20_000):
        body = "".join(draw.choices("ab25 \t\n.:'\u2019\u2764\ufe0f\ufe0f\ufe0e", k=12))
        places = _fold_places(body)
        assert "".join(fold_text(body[i]) for i in places) == fold_text(body)


MARKS = ["can't", "can\u2019t", "can\u2018t", "can\u201bt", "can\u02bct", "can\u2032t"]


@pytest.mark.parametrize("typed", MARKS)
@pytest.mark.parametrize("stored", MARKS)
def test_an_apostrophe_is_one_however_it_is_drawn(typed: str, stored: str) -> None:
    assert holds_quote(f"I {typed} come", f"ok I {stored} come")
    phrase = extract_terms(f"REYES wrote \u201cI {typed} come\u201d")[2][0]
    body = plain(f"ok I {stored} come")
    assert " " in phrase and term_matches(phrase, tokens(body), body)


@pytest.mark.parametrize(
    "marks", ['""', "\u201c\u201d", "\u201e\u201c", "\u00ab\u00bb", "\u2033\u2033"]
)
def test_the_words_a_claim_quotes_are_read_in_any_marks(marks: str) -> None:
    assert quoted(f"REYES wrote {marks[0]}bring the car{marks[1]} to PETROV") == ["bring the car"]


# ---------------------------------------------------------------- exhibits


def _get(db: Path, path: str, **query: str) -> str:
    app = App(db, expert="Test Expert", port=8765)
    page = app.handle(Request("GET", path, query, {"host": "127.0.0.1:8765"})).text
    main = re.sub(
        r"<svg.*?</svg>",
        "",
        page[page.index("<main" if "<main" in page else "<body") :],
        flags=re.S,
    )
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", main)).split())


def _exhibit(conn: sqlite3.Connection, text: str) -> str:
    ex = add_exhibit(conn, "GX 7", text, ExcerptSplit.LINE, EXPERT, clock=lambda: NOW)
    conn.commit()
    return ex.id


def test_a_message_printed_twice_is_said_to_be_one(conn, db) -> None:
    line = "got the money, come get it"
    ex = _exhibit(conn, f"{line}\nneed 2 more by friday\n{line}")
    same = "Lines 1 and 3 were found in one and the same message in the phone records."
    assert same in _get(db, "/exhibit", id=ex)
    assert same in _get(db, "/exhibits")
    report = _get(db, "/report/read")
    # the exhibit's own section and the Selection audit
    assert report.count(same.replace("Lines", "Quoted messages")) == 2


def test_a_line_another_message_holds_with_other_marks_is_said_to_be_one_nowhere(conn, db) -> None:
    line = "got the money, come get it"
    held = "SELECT id FROM messages WHERE body NOT LIKE '%got the money%' LIMIT 1"
    with conn:
        conn.execute(f"UPDATE messages SET body = 'got the money come get it!' WHERE id = ({held})")
    ex = _exhibit(conn, f"{line}\n{line}")
    for path in ("/exhibit", "/exhibits", "/report/read"):
        assert "one and the same message" not in _get(db, path, id=ex)


def test_two_messages_with_other_words_are_not_said_to_be_one(conn, db) -> None:
    ex = _exhibit(conn, "got the money, come get it\nneed 2 more by friday")
    for path in ("/exhibit", "/exhibits", "/report/read"):
        assert "one and the same message" not in _get(db, path, id=ex)


def test_lines_on_one_message_are_grouped_once() -> None:
    at = lambda *ids: tuple(Place(i, "thr", (), "exact") for i in ids)  # noqa: E731
    found = [(1, at("a", "b")), (2, at("c")), (3, at("b")), (4, ()), (5, at("c")), (6, ())]
    assert one_message(found) == [(1, 3), (2, 5)]


def test_an_exhibit_is_searched_again_after_its_file_is_replaced(conn, db) -> None:
    """A phone file taken out and another imported under the same name keeps the source's id."""
    ex = _exhibit(conn, "meet me at the pier tonight")
    assert stale_reason(conn, ex) is None
    first = "SELECT source_id, id FROM messages ORDER BY source_id, id LIMIT 1"
    source, message = conn.execute(first).fetchone()
    with conn:
        conn.execute(
            "UPDATE messages SET body = 'meet me at the pier tonight' WHERE id = ?", (message,)
        )
        audit_log.append(conn, NOW, "system", "import", {"source_id": source})
    assert stale_reason(conn, ex) == "Sources were imported or removed after it was searched."
    out = bundle._Out()
    bundle._exhibits(conn, {}, out, [])
    ((status, _what, said),) = [(f.level, f.check, f.detail) for f in out.items]
    assert status == bundle.NOTE and "matched before a source was added" in said
    due = "GX 7 : search it again, because what was found may have changed."
    assert due in _get(db, "/")
    match_exhibits(conn, clock=lambda: NOW)
    conn.commit()
    assert stale_reason(conn, ex) is None
    assert due not in _get(db, "/")


# ---------------------------------------------------------------- the dates of one phrase


def _read(text: str) -> list[StatedTime]:
    return read_paragraph("p", 1, 1, None, text, {2026})


def _days(st: StatedTime) -> tuple[date, date]:
    assert st.start and st.end
    return st.start.date(), st.end.date()


@pytest.mark.parametrize(
    ("phrase", "first", "after"),
    [
        ("March 17 and 18, 2026", 17, 19),
        ("March 17, 18 and 19, 2026", 17, 20),
        ("March 17/18, 2026", 17, 19),
        ("March 17 & 18", 17, 19),
        ("March 17 and March 18, 2026", 17, 19),
        ("March 17, March 18, and March 19, 2026", 17, 20),
        ("March 17-18, 2026", 17, 19),
        ("the 17th and 18th of March", 17, 19),
        ("17 March 2026", 17, 18),
        ("the 17th of March, 2026", 17, 18),
        ("17-19 March 2026", 17, 20),
        ("Tuesday, 17 March 2026", 17, 18),
        ("March 17/March 18, 2026", 17, 19),
        ("Tuesday, March 17/Wednesday, March 18, 2026", 17, 19),
    ],
)
def test_every_day_of_one_phrase_is_read(phrase: str, first: int, after: int) -> None:
    (st,) = _read(f'On {phrase}, ALEX sent "bring the red bag".')
    assert _days(st) == (date(2026, 3, first), date(2026, 3, after)), st
    assert phrase.removeprefix("the ") in st.raw


@pytest.mark.parametrize(
    ("text", "note"),
    [
        ('On March 17 and 24, 2026, ALEX sent "x y".', "do not follow each other"),
        ('On March 6 and March 9, 2026, ALEX sent "x y".', "do not follow each other"),
        ("On March 17, 19 and 24, 2026, (212) 555-0122 called.", "do not follow each other"),
        ("At 9 p.m. on March 17 and 18, 2026, ALEX left.", "one time of day for several days"),
        ("On March 5 to 7 and 9, 2026, ALEX left.", "a list of days with a range in it"),
        ("From March 5 to March 7 and 9, 2026, ALEX left.", "a list of days with a range in it"),
        ("Between March 5 and March 7 and 9, 2026, ALEX left.", "a list of days with a range"),
        ("Between March 5-7, 2026 and March 9-11, 2026, A left.", "a list of days with a range"),
        ("On March 30, 31 and April 2, 2026, ALEX left.", "do not follow each other"),
        ("On March 32 and 33, 2026, ALEX left.", "not a calendar date"),
    ],
)
def test_days_that_are_no_one_range_are_said_to_be_not_read(text: str, note: str) -> None:
    (st,) = _read(text)
    assert not st.compared and note in st.note


@pytest.mark.parametrize(
    "phrase",
    [
        "9999-12-31",
        "12/31/9999",
        "December 31, 9999",
        "December 30-31, 9999",
        "December 30 and 31, 9999",
        "December 30 to December 31, 9999",
        "at about 11:59 p.m. on December 31, 9999",
        "after 9999-12-31",
        "0001-01-01",
        "1/1/0001",
        "at about 12:00 a.m. on January 1, 0001",
        "before 0001-01-01",
    ],
)
def test_the_first_and_last_year_of_the_calendar_are_not_read(phrase: str) -> None:
    year = "9999" if "9999" in phrase else "0001"
    found = _read(f'The account says {phrase}, and ALEX sent "bring the red bag".')
    assert found and not any(st.compared for st in found)
    assert any(f"the year {year}; not read" in st.note for st in found)


def test_no_day_before_the_next_month_is_dropped() -> None:
    (st,) = _read("On March 30, 31 and April 1, 2026, ALEX left.")
    assert _days(st) == (date(2026, 3, 30), date(2026, 4, 2))


@pytest.mark.parametrize(
    "text",
    [
        "On March 17 and 12 more texts followed.",
        "On March 17, 14 messages were sent.",
        "See Exhibit 4 March 17, 2026.",
        "He was 9. March 17, 2026 came.",
    ],
)
def test_a_number_beside_a_date_is_no_day(text: str) -> None:
    (st,) = _read(text)
    assert _days(st) == (date(2026, 3, 17), date(2026, 3, 18))


@pytest.mark.parametrize("thing", ["an iPhone 12", "iOS 17", "Unit 4", "Exhibit 2", "unit 4"])
def test_the_number_of_a_thing_before_a_month_is_no_day(thing: str) -> None:
    assert not [st for st in _read(f"ALEX had {thing} March 2026.") if st.compared]


@pytest.mark.parametrize(
    ("text", "kind", "start", "end"),
    [
        ("Between March 17 and 19, 2026, he left.", "range", 17, 20),
        ("Between the 17th and 19th of March 2026, he left.", "range", 17, 20),
        ("On or about the 18th of March 2026, he left.", "day", 18, 19),
        ("Until the 20th of March 2026, he stayed.", "open", None, 21),
        ("At 3 a.m. on the 18th of March 2026, he left.", "moment", 18, 18),
    ],
)
def test_the_words_before_a_day_first_date_count(text, kind, start, end) -> None:
    (st,) = _read(text)
    assert st.kind == kind
    assert (st.start and st.start.day, st.end and st.end.day) == (start, end)


def test_a_date_that_opens_its_own_clause_is_its_own_row() -> None:
    text = 'ALEX left on March 17, 2026 and on March 20, 2026 REYES sent "bring the red bag".'
    assert [_days(st)[0].day for st in _read(text)] == [17, 20]


def test_a_date_written_in_digits_is_no_phone_number() -> None:
    text = "On March 17, 2026 and March 20, 2026, as the 2026-03-22 report says, he left."
    assert [_days(st)[0].day for st in _read(text)] == [17, 20, 22]


def test_a_weekday_in_a_list_is_checked_day_by_day() -> None:
    (st,) = _read("On Tuesday, March 17 and Tuesday, March 18, 2026, he left.")
    assert st.weekday_ok is False
    assert st.weekday_note == (
        "The document calls March 17, 2026 a Tuesday; the calendar agrees. "
        "The document calls March 18, 2026 a Tuesday; it was a Wednesday."
    )


# ---------------------------------------------------------------- where a sentence ends


@pytest.mark.parametrize(
    "sentence",
    [
        'On March 14, 2026, ALEX (Ex. 4) wrote "bring the red bag".',
        "On March 14, 2026, as Lt. Col. Bell reports, ALEX left.",
        "In State vs. Smith, on March 14, 2026, ALEX left.",
        "On March 14, 2026, at 5 Main Blvd. Apt. 4, ALEX left.",
        "On March 14, 2026, the Gov't Exh. 12 shows ALEX.",
    ],
)
def test_an_abbreviation_ends_no_sentence(sentence: str) -> None:
    text = f"{sentence} Then he left."
    assert [text[a:b].strip() for a, b in sentences(text)] == [sentence, "Then he left."]


@pytest.mark.parametrize(
    "sentence",
    [
        "He called at 9 pm.",
        "He called between 11 PM and 7 AM.",
        "It weighed 5 lbs.",
        "It was sent by SMS.",
        "He met Alex.",
        "He left in Dec.",
        "He paid by Cash App.",
        "He had no contact with CAL.",
        "He sold bags, etc.",
    ],
)
def test_a_time_an_amount_or_a_name_still_ends_one(sentence: str) -> None:
    text = f"{sentence} REYES left."
    assert [text[a:b].strip() for a, b in sentences(text)] == [sentence, "REYES left."]


# ---------------------------------------------------------------- the day the clocks change

TWICE = (
    "the clocks in America/New_York were set back that day, so this time came twice and the "
    "document does not say which one it means"
)
NEVER = "the clocks in America/New_York were set forward that day and never showed this time"


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("At 1:30 a.m. on November 1, 2026, he left.", TWICE),
        ("At 1:30 a.m. ET on November 1, 2026, he left.", TWICE),
        ("Between 1 and 4 a.m. on November 1, 2026, he left.", TWICE),
        ("At 2:30 a.m. on March 8, 2026, he left.", NEVER),
        ("At 1:30 a.m. EST on November 1, 2026, he left.", ""),
        ("At 12:59 a.m. on November 1, 2026, he left.", ""),
        ("At 2:00 a.m. on November 1, 2026, he left.", ""),
        ("At 1:59 a.m. on March 8, 2026, he left.", ""),
        ("At 3:00 a.m. on March 8, 2026, he left.", ""),
        ("At about 1:55 a.m. on March 8, 2026, he left.", ""),
        ("After 12:59 a.m. on November 1, 2026, he left.", ""),
        ("After 1:59 a.m. on March 8, 2026, he left.", ""),
        ("Before about 2:00 a.m. on November 1, 2026, he left.", ""),
        ("After 1:30 a.m. on November 1, 2026, he left.", TWICE),
        ("On November 1, 2026, he left.", ""),
        ("On March 8, 2026, he left.", ""),
    ],
)
def test_a_time_the_clocks_showed_twice_or_never(text: str, why: str) -> None:
    (st,) = _read(text)
    assert clock_change(st, NEW_YORK) == why
    assert clock_change(st, ["Etc/GMT+5"]) == (why if st.zone else "")


def test_the_timeline_asks_for_a_document_only_when_there_is_none(conn, db) -> None:
    ask = "Import the government document on"
    with conn:
        conn.execute("UPDATE govdoc_paragraphs SET text = 'ALEX sent a message.'")
    page = _get(db, "/timeline")
    assert "The document states no date or time Mabillon can read." in page and ask not in page
    assert "document states no date Mabillon could read" in report_section(conn, Settings())
    with conn:
        conn.execute(
            "INSERT INTO govdocs SELECT 'govdoc:two', source_id, 'Two', doc_kind"
            " FROM govdocs LIMIT 1"
        )
    assert "The documents state no date or time Mabillon can read." in _get(db, "/timeline")
    with conn:
        conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DELETE FROM govdocs")
    conn.execute("DELETE FROM govdoc_paragraphs")
    conn.commit()
    page = _get(db, "/timeline")
    assert "No date or time to show." in page and ask in page
    said = "No government document is imported, so there are no dates to compare."
    assert said in report_section(conn, Settings())
    page = _get(db, "/")
    assert "No government document yet, so there are no dates to compare." in page
    assert "No government document yet, so there are no quotes to place." in page
    assert "The document states" not in page and "The document quotes" not in page


def _row(conn: sqlite3.Connection, text: str) -> TimelineRow:
    with conn:
        conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = ?", (text, PARA))
    views = compute(conn, Settings())
    (row,) = [r for r in views.rows if r.stated.paragraph_id == PARA]
    return row


@pytest.mark.parametrize(
    ("said", "utc", "why"),
    [
        ("1:30 a.m. on November 1, 2026", "2026-11-01T06:30:20Z", TWICE),
        ("1:30 a.m. on November 1, 2026", "2026-11-01T05:30:20Z", TWICE),
        ("2:30 a.m. on March 8, 2026", "2026-03-08T07:30:20Z", NEVER),
    ],
)
def test_a_record_at_such_a_time_neither_matches_nor_differs(conn, said, utc, why) -> None:
    with conn:
        conn.execute(
            "UPDATE messages SET ts_utc = ? WHERE body = 'got the money, come get it'", (utc,)
        )
    row = _row(conn, f'At {said}, PETROV told REYES "got the money, come get it".')
    assert row.status == "not_compared" and row.summary == f"Not compared: {why}."
    assert not row.links and not row.nearby


@pytest.mark.parametrize("end", [".", ",", ""])
def test_the_documents_own_full_stop_is_not_the_messages(conn, end: str) -> None:
    text = f"On March 18, 2026, PETROV told REYES \u201cgot the money, come get it{end}\u201d"
    row = _row(conn, text)
    assert row.status == "matches"
    assert [(lk.words, lk.total) for lk in row.links] == [
        ("got the money, come get it", 2)
    ]  # the message, on both phones


def test_a_full_stop_where_the_message_goes_on_is_not_set_aside(conn) -> None:
    row = _row(conn, "On March 18, 2026, PETROV told REYES \u201cgot the money, come.\u201d")
    assert row.status == "not_tied"


# ---------------------------------------------------------------- the review of #417


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ('Messages from March 17 and 24, 2026 include "call me back".', "unread"),
        ('Between March 17 or 24, 2026 he wrote "call me back".', "unread"),
        ('Records from March 30, 2026 and April 2, 2026 show "call me back".', "unread"),
        ('Between March 17 and 24, 2026 he wrote "call me back".', "range"),
        ("From March 17 to 24, 2026 he wrote.", "range"),
        ("In 2026, on March 17 and 18 SMITH called.", "range"),
        ("In 2026, on March 17 and 18 WhatsApp calls were logged.", "day"),
        ("In 2026, on March 17 and 12 Samsung Galaxy phones were seized.", "day"),
        ("In 2026, on March 17 and 12 Signal voice messages were sent.", "day"),
    ],
)
def test_days_apart_are_no_range_and_a_count_is_no_day(text: str, kind: str) -> None:
    (st,) = _read(text)
    assert st.kind == kind
    if kind == "day":
        assert (st.start, st.end) == (datetime(2026, 3, 17), datetime(2026, 3, 18))


@pytest.mark.parametrize(
    "text",
    [
        "Agents reviewed 12 of April's messages from 2026.",
        "Agents reviewed 12 of April 2026's messages.",
    ],
)
def test_some_of_a_months_messages_are_no_date(text: str) -> None:
    assert _read(text) == []


def test_a_quote_goes_with_the_date_of_its_own_part(conn) -> None:
    with conn:
        conn.execute(
            "UPDATE messages SET ts_utc = '2026-03-09T16:00:00Z'"
            " WHERE body = 'got the money, come get it'"
        )
        conn.execute(
            "UPDATE govdoc_paragraphs SET text = ? WHERE id = ?",
            (
                "On March 5, 2026, SMITH met JONES in Tenn. SMITH texted "
                '"got the money, come get it" on March 9, 2026.',
                PARA,
            ),
        )
    rows = [r for r in compute(conn, Settings()).rows if r.stated.paragraph_id == PARA]
    assert [r.status for r in rows] == ["not_tied", "matches"]


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ("At 2:30 a.m. on Monday, March 8, 2026", NEVER),
        ("On Monday, March 17, 2026 and March 20, 2026", "several days that do not follow"),
    ],
)
def test_a_wrong_weekday_is_flagged_on_a_row_that_is_not_compared(conn, db, said, why) -> None:
    row = _row(conn, f'{said}, PETROV told REYES "got the money, come get it".')
    assert row.status == "weekday" and "Monday; it was a " in row.summary and not row.links
    assert row.notes[0].startswith(f"Not compared: {why}")
    section = report_section(conn, Settings())
    assert "1 names a weekday the calendar does not agree with." in section
    assert "Weekday differs" in _get(db, "/timeline")


def test_a_not_of_the_next_sentence_is_no_limit_of_the_claim() -> None:
    paragraph = "On March 5, 2026, SMITH met JONES in Tenn. SMITH did not text PETROV that day."
    claim = "SMITH met JONES in Tennessee on March 5, 2026."
    assert not lost_limits(claim, paragraph, "event", paragraph[:42])


_KIDDO = (
    'In the Skype message "We can try. Not sure when the kiddo is getting home.", "the kiddo" '
    "refers to SUBJECT-2's child."
)
_THERE = (
    'SUBJECT-1 texted SUBJECT-2, "Yeah. Might be a few minutes late, though. Want to meet me '
    'there?", "there" meant the monthly meeting.'
)
_HALF = 'SUBJECT-2 wrote that "the kiddo" was "getting home".'


def test_what_a_claims_quotes_leave_out_is_the_same_in_every_run() -> None:
    """The quotes were taken out of the message one by one, in the order of a set, so the same
    claim was left out of "Accept all" in one run and not in the next."""
    code = (
        "import json, sys; from core.claims.limits import lost_limits\n"
        "print(json.dumps([[x.words for x in lost_limits(c, p, 'content_meaning') if x.kind =="
        " 'quote'] for c, p in json.loads(sys.argv[1])]))"
    )
    pairs = json.dumps([(_KIDDO, _KIDDO), (_THERE, _THERE), (_HALF, _KIDDO)])
    said = {
        subprocess.run(  # noqa: S603 - this Python, on text of this test
            [sys.executable, "-c", code, pairs],
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
            cwd=Path(__file__).parent.parent,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in range(6)
    }
    # the claim that quotes the whole message leaves nothing out; the one that quotes two pieces
    # leaves out "Not sure"
    whole = "We can try. Not sure when the kiddo is getting home."
    assert [json.loads(x) for x in said] == [[[], [], [whole]]]
