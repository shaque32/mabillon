"""The time zone a document writes, as the citation tracer reads it again (doc_zone.py): beside a
time, once for all its times, and on the Timeline, the Gaps page and in the report. Every sentence
is invented; synthetic case01."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from core import pipeline
from core.audit import document_zone
from core.timeline.stated import _ZONES, read_paragraph, sentences
from eval import run_pipeline
from eval.fidelity import trace_citations as tc
from eval.fidelity.doc_times import times_in
from eval.fidelity.doc_zone import of_sentences, phones_in
from eval.fidelity.doc_zone import plain as unquoted
from tests.test_fidelity_reader import fake_components
from tests.zone_sentences import (
    DATES_ALONE,
    DATES_APPROXIMATE,
    DATES_HARMLESS,
    DATES_HARMLESS_THAT_STOP,
    FRESH_NONE,
    FRESH_NONE_2,
    FRESH_ZONE,
    FRESH_ZONE_2,
    GIVES_A_ZONE,
    GIVES_NONE,
    IN_ONE_NUMBER,
    PHONE_SET_ANOTHER_LISTED,
    PHONE_SET_ELSEWHERE,
    PHONE_SET_IN_NEW_YORK,
    REFUSED_ALL_THE_SAME,
    SET_TO_NO_ZONE,
    STILL_PASSED_OVER,
)
from tests.zone_sentences import ZONES as ZONE_NAMES
from ui.app import App, Request

ZONES = {"item1": "America/New_York", "item2": "America/New_York"}
UTC = "All times in this affidavit are in Coordinated Universal Time (UTC)."
UNREAD = "All times are Springfield time."


@pytest.mark.parametrize(
    "words",
    ["", " UTC", " (EST)", " [CT]", " Eastern", " Eastern Time", " Eastern Standard Time", " HST",
     " AKDT", " New York time", " (Chicago time)", " Phoenix time", " UTC-5", " Zulu",
     " US Eastern", " Springfield time", " Central Park", " Chicago police", " CET", " (BST)",
     " IST", " JST", " E.S.T.", " EST5EDT", " cet", " pdt", " MET", " EST (UTC-5)",
     " Eastern Time (UTC-5)", " Eastern Time (EST)", " Eastern (EST)", " Pacific Standard (PST)",
     " ICT staff", ", DIAZ and he"],
)  # fmt: skip
def test_a_zone_beside_a_time_is_read_by_both_sides(words):
    text = f"On June 2, 2026, at 9:07 p.m.{words}, DIAZ called REYES."
    (tool,) = [s for s in read_paragraph("p", 1, 1, None, text, {2026}) if s.start or s.note]
    (mine,) = [s for s in times_in("p", text, {2026}) if s.start or s.why]
    assert (mine.kind, mine.zone, mine.start, mine.why) == (
        tool.kind, tool.zone, tool.start, tool.note if tool.kind == "unread" else ""
    )  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [UTC, UNREAD, "All times are in Eastern Time.", "All times are in Eastern Standard Time (EST).",
     "Unless otherwise noted, all times are Chicago time.",
     "I converted all times to Pacific Time.",
     "All dates and times herein are in UTC unless otherwise noted.",
     "The times stated in this affidavit are in Honolulu time.",
     "All times are in UTC. All times are in Eastern Time.", "All times are in EST/PDT.",
     "The report lists its timestamps in UTC.", "At 9:07 p.m. UTC DIAZ called REYES several times.",
     "DIAZ called REYES several times at 9:07 p.m.", 'REYES wrote: "all times are in UTC".',
     "DIAZ was at home at all times.", "All times are approximate.", "All dates are in UTC.",
     "All dates in this affidavit are in Eastern Time.", "The dates in this affidavit are in UTC.",
     "The times listed below are in UTC.", "Times above are in UTC.",
     "All other times in this affidavit are in UTC.",
     "All time references in this affidavit are in UTC.",
     "The time listed for each message is in UTC.",
     "All calls and messages below are listed in UTC.",
     "The dates and times of the Signal/Telegram messages are listed below.",
     "The dates and times of the Face Time calls came from Apple.",
     "All times are in Europe/London.", "The messages were recorded in Mountain View."],
)  # fmt: skip
def test_a_zone_for_all_times_is_read_by_both_sides(text):
    _both_sides(text)


@pytest.mark.parametrize(
    "texts",
    [
        GIVES_A_ZONE,
        GIVES_NONE,
        REFUSED_ALL_THE_SAME,
        IN_ONE_NUMBER,
        DATES_ALONE,
        DATES_APPROXIMATE,
        DATES_HARMLESS,
        DATES_HARMLESS_THAT_STOP,
    ],
)
def test_the_two_readers_agree_on_every_sentence_of_the_class(texts):
    for text in texts:
        for z in ZONE_NAMES if "{}" in text else [""]:
            _both_sides(text.format(z))


@pytest.mark.parametrize("whose", ["The phone", "DIAZ's phone's clock", "My phone", "The laptop"])
def test_the_two_readers_agree_on_what_a_phone_was_set_to(whose):
    for z in (*ZONE_NAMES, "Chicago", "New York", "Raleigh", "-05", "COT", "silent", "English"):
        _both_set(f"{whose} was set to {z}.")


@pytest.mark.parametrize(
    "texts",
    [
        PHONE_SET_ELSEWHERE,
        PHONE_SET_ANOTHER_LISTED,
        PHONE_SET_IN_NEW_YORK,
        SET_TO_NO_ZONE,
        STILL_PASSED_OVER,
        FRESH_ZONE,
        FRESH_NONE,
        FRESH_ZONE_2,
        FRESH_NONE_2,
    ],
)
def test_the_two_readers_agree_on_every_shape_of_a_phones_setting(texts):
    for text in texts:
        _both_set(text)


@pytest.mark.parametrize(
    "text",
    [
        "I converted all times from UTC to Pacific Time.",
        "All times were converted from UTC to CST/CDT.",
        "I have converted all times herein from UTC to Mountain Time.",
        "All times are in CST/CDT.",
        "All times are EST and EDT.",
        "All times are in Eastern Time (EST/EDT).",
        "All times herein: Mountain Time.",
        "Times herein: Mountain.",
        "Times in this report: Central.",
        "All times: EST.",
        # none of these is read by either
        "All times are in Eastern Time (EST).",
        "All times are in CST/EDT.",
        "The times are in EST.",
        "Times: UTC.",
        "Times herein: from UTC to EST.",
        "The times were converted from Pacific Time to UTC.",
    ],
)
def test_a_document_that_gives_its_zone_in_short_is_read_by_both_sides(text):
    """The tracer called the first ten unread and the page wrong (CodeRabbit on #413)."""
    _both_sides(text)


@pytest.mark.parametrize(
    "text",
    [
        "The phone had Chicago as its home city.",
        "The phone was on CHICAGO.",
        # harmless, and refused by both: a name in capitals may be a place's
        "The phone was on DIAZ when he was arrested.",
    ],
)
def test_the_tracer_refuses_what_the_tool_refuses(text):
    _both_set(text)
    assert document_zone.statements(text)[0].zone is None


def _both_set(text: str) -> None:
    _both_sides(text)
    tool = {
        _ZONES[s.zone.removesuffix(" time")]
        for s in document_zone.statements(text)
        if s.phone_set and s.zone
    }
    assert phones_in([unquoted(text)]) == tool, text


def _both_sides(text: str) -> None:
    try:
        one = document_zone.settle(document_zone.statements(text))
        tool = (_ZONES[one.zone.removesuffix(" time")] if one and one.zone else None, "")
    except document_zone.Unread as e:
        tool = (None, e.note)
    words = unquoted(text)
    assert of_sentences(words[a:b] for a, b in sentences(text)) == tool, text


_PLACE = re.compile(
    r"(?:Chats|Call Log) sheet, Excel row \d+|at (?:Chats|Call Log)!\d+( more)?|\d+ more|\s+"
)


def _read(db: Path, pages: dict[str, str]) -> Counter:
    """What the tracer finds wrong on these pages, less what a case without its files always
    shows: where in the file a record stands, and the scripted run."""
    r = tc.page_reader(db, ZONES)
    assert r is not None
    out: Counter = Counter()
    for kind, text in pages.items():
        for f in r.read(kind, f"{kind}.html", text):
            shown, should = (_PLACE.sub("", x) for x in (f.shown, f.should))
            if shown != should and "this kind of run" not in f.should:
                out[f.kind, shown, should] += 1
    return out


def _case(db: Path, *more: str) -> dict[str, str]:
    """The Timeline, the Gaps page and the report of case01 with these paragraphs added."""
    conn = run_pipeline.build_case("case01", db)
    (doc, page, last) = conn.execute(
        "SELECT govdoc_id, max(page), max(para_no) FROM govdoc_paragraphs"
    ).fetchone()
    for i, t in enumerate(more, 1):
        conn.execute(
            "INSERT INTO govdoc_paragraphs VALUES (?,?,?,?,NULL,0,?,?,0)",
            (f"zone{i}", doc, page, last + i, len(t), t),
        )
    pipeline.run_audit(conn, fake_components(accept=False))
    conn.commit()
    conn.close()
    app = App(str(db), expert="Test Expert", port=8765)
    return {
        kind: app.handle(Request("GET", path, {}, {"host": "127.0.0.1:8765"})).text
        for kind, path in (("timeline", "/timeline"), ("gaps", "/gaps"), ("report", "/report/read"))
    }


@pytest.fixture(scope="module")
def plain(tmp_path_factory) -> Counter:
    db = tmp_path_factory.mktemp("zones") / "plain.db"
    return _read(db, _case(db))


@pytest.mark.parametrize(
    ("sentence", "said", "wrong"),
    [
        (
            UTC,
            " UTC, the zone the document states for all its times (",
            " UTC, the zone the phones state for all their times (",
        ),
        (
            UNREAD,
            "writes about its times or a time zone in words Mabillon does not read",
            "states no time zone for its times",
        ),
        (
            "The phone was set to UTC.",
            "says a phone was set to another time zone than the one Mabillon reads it in",
            "says a phone was set to the time zone Mabillon reads it in",
        ),
        (
            "All dates and times are approximate.",
            "says that its times are approximate",
            "says that its times are exact",
        ),
    ],
)
def test_the_pages_of_a_document_that_states_its_zone_are_read(
    tmp_path, plain, sentence, said, wrong
):
    db = tmp_path / "case.db"
    pages = _case(db, sentence)
    assert said in pages["timeline"] and said in pages["report"]
    assert not _read(db, pages) - plain
    changed = {**pages, "timeline": pages["timeline"].replace(said, wrong, 1)}
    assert _read(db, changed) - plain
