"""The question about a phone's time zone, as the citation tracer reads it (phone_zones.py): the
Case page's form, the line beside a window on the claim's page and in the report, the report's
limitations and the stored detail. Synthetic case01, claim C10 ("At 2:31 a.m. on March 5, 2026"),
whose result another zone would change; its other pages are held in test_fidelity_reader.py.
"""

from __future__ import annotations

import html
import re
import sqlite3
from collections import Counter
from copy import copy
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core import pipeline
from core.db import connect
from core.review import actions
from eval import run_pipeline
from eval.fidelity import trace_citations as tc
from eval.fidelity.case_timeline import NOT_THERE
from eval.fidelity.check_statements import Statements
from eval.fidelity.phone_zones import reread
from eval.fidelity.read_words import PageReader
from tests.test_zone_hold import EXAMINER, PHONES, _components
from ui.app import App, Request

ZONES = {"item1": "America/New_York", "item2": "America/New_York"}
OURS = re.compile(r"about (?:a|this) phone's time zone|another zone|phone's zone|zone-", re.I)
Case = tuple[PageReader, dict[str, str], Path]


def _made(db: Path, before: tuple[str, ...], after: tuple[str, ...] = ()) -> Case:
    """The case with these answers, a phone each, given before its audit and after it."""
    conn = run_pipeline.build_case("case01", db)
    conn.execute("UPDATE claims SET status = 'removed' WHERE id != 'C10'")
    for phone, answer in zip(PHONES, before, strict=False):
        actions.answer_zone_question(conn, phone, answer, EXAMINER)
    pipeline.run_audit(conn, _components(conn), claim_ids=["C10"])
    for phone, answer in zip(PHONES, after, strict=False):
        actions.answer_zone_question(conn, phone, answer, EXAMINER)
    conn.commit()
    conn.close()
    app = App(str(db), expert="Test Expert", port=8765)

    def get(path: str, **query: str) -> str:
        return app.handle(Request("GET", path, dict(query), {"host": "127.0.0.1:8765"})).text

    pages = {
        "home": get("/"),
        "claim": get("/claim", id="C10"),
        "report": get("/report/read"),
        "front": get("/report"),  # the page before the report
    }
    r = tc.page_reader(db, ZONES)
    assert r is not None
    return r, pages, db


@pytest.fixture(scope="module")
def unanswered(tmp_path_factory) -> Case:
    return _made(tmp_path_factory.mktemp("zones") / "case01.db", ())


@pytest.fixture(scope="module")
def answered(tmp_path_factory) -> Case:
    return _made(tmp_path_factory.mktemp("zones") / "case01.db", ("other", "unknown"))


def _faults(r: PageReader, kind: str, page: str) -> Counter:
    found = r.read(kind, f"{kind}.html", page, "C10" if kind == "claim" else None)
    return Counter((f.kind, f.shown, f.should) for f in found)


def _about(case: Case, kind: str) -> list[tuple[str, str, str]]:
    """The faults about the question. The Timeline still compares a phone that was elsewhere in the
    zone its file states, which the tracer names (test_fidelity_untrue.py): not these."""
    r, pages, _ = case
    ours = [f for f in _faults(r, kind, pages[kind]) if OURS.search(f[1] + f[2])]
    return [f for f in ours if NOT_THERE not in f[2]]


def _new(case: Case, kind: str, old: str, new: str) -> Counter:
    r, pages, _ = case
    page = pages[kind]
    assert old in page, old
    return _faults(r, kind, page.replace(old, new, 1)) - _faults(r, kind, page)


def _bad(case: Case, sql: str = "", *values: str) -> list[str]:
    """What is wrong with the checks' own words about a zone, after a change to the case."""
    r, _, db = case
    s = Statements(db, r.zones)
    if sql:
        s.c.close()
        s.c = sqlite3.connect(":memory:")
        there = connect(db)
        there.backup(s.c)
        there.close()
        s.c.execute(sql, values)
    s.run()
    s.close()
    return [what for _, what in s.bad if OURS.search(what)]


@pytest.mark.parametrize("kind", ["home", "claim", "report", "front"])
def test_every_sentence_about_the_zone_is_read(unanswered, answered, kind):
    assert not _about(unanswered, kind)
    assert not _about(answered, kind)
    said = html.unescape(unanswered[1][kind])
    assert ("Was this phone in" in said) == (kind in ("home", "report"))


@pytest.mark.parametrize("answers", [("kept", "kept"), ("other",), ("unknown", "kept")])
def test_each_answer_is_read_and_so_is_one_newer_than_the_audit(tmp_path, answers):
    early = _made(tmp_path / "early.db", answers)
    late = _made(tmp_path / "late.db", (), answers)
    assert "ran before this answer" in late[1]["report"]
    for case in (early, late):
        # nor the next step of a case that was changed after its audit, only the question
        assert not [f for f in _about(case, "home") if not f[1].startswith("Next: ")]
        # the tracer does not read a claim that is "Not current", only the limitations beside it
        assert not [f for f in _about(case, "report") if not f[1].startswith("Not current: ")]
        assert not _bad(case)
    assert not _about(early, "claim")


def test_an_answer_the_audit_used_is_listed_before_a_newer_one(tmp_path):
    """#403: both answers for that phone, the first with what it means, in the order given."""
    case = _made(tmp_path / "both.db", ("other", "unknown"), ("kept",))
    assert not [f for f in _about(case, "report") if not f[1].startswith("Not current: ")]
    page = case[1]["report"]
    items = [x for x in re.findall(r"<li>.*?</li>", page, re.S) if "answered on" in x]
    assert len(items) == 3
    assert "ran before this answer" not in items[0] and "ran before this answer" in items[1]
    for old, new in ((items[0], ""), (items[0] + items[1], items[1] + items[0])):
        assert _new(case, "report", old, new)


def test_the_phones_a_window_waits_for(unanswered):
    """#403: the named phones that state its zone; when none does, every phone that states it, but
    none where the examiner gave a named phone that zone."""
    z = copy(unanswered[0].zones)
    one, two = PHONES
    ny = {"tz": "America/New_York"}
    z.stated, z.given = {one: ny["tz"], two: ny["tz"]}, {}
    assert z.phones({"window": ny}, {}) == [one, two]
    assert z.phones({"window": ny, "device_ids": [one]}, {}) == [one]
    assert z.phones({"window": ny, "device_ids": [one]}, {one: ("kept", "", "")}) == []
    assert z.phones({"window": ny, "device_ids": ["dev:x"]}, {}) == [one, two]
    z.given = {"dev:x": ny["tz"]}
    assert z.phones({"window": ny, "device_ids": ["dev:x"]}, {}) == []
    assert z.phones({"window": ny, "device_ids": ["dev:x", two]}, {}) == [two]
    assert z.phones({"window": ny, "device_ids": ["dev:y"]}, {}) == [one, two]
    z.given = {"dev:x": "America/Chicago"}
    assert z.phones({"window": ny, "device_ids": ["dev:x"]}, {}) == [one, two]


def test_a_phone_its_own_zone_records_cover_is_left_out_alone(unanswered):
    """Claude duet on e0e6013f: a LEAPP phone whose own dated zone records cover the window never
    waits, beside another phone of its zone answered or not; one they cover only in part does."""
    z = copy(unanswered[0].zones)
    one, two = PHONES
    w = {
        "tz": "America/New_York",
        "start_utc": "2026-03-05T07:00:00+00:00",
        "end_utc": "2026-03-05T08:00:00+00:00",
    }
    z.stated, z.given = {one: w["tz"], two: w["tz"]}, {}
    z.covered = {two: (datetime(2026, 3, 1, tzinfo=UTC), datetime(2026, 3, 10, tzinfo=UTC))}
    assert z.phones({"window": w}, {}) == [one]
    assert z.phones({"window": w}, {one: ("kept", "", "")}) == []
    assert z.phones({"window": w}, {one: ("other", "", "")}) == [one]
    assert z.phones({"window": w, "device_ids": [two]}, {}) == []
    z.covered = {two: (datetime(2026, 3, 5, 7, 30, tzinfo=UTC), datetime(2026, 3, 10, tzinfo=UTC))}
    assert z.phones({"window": w}, {}) == [one, two]


@pytest.mark.parametrize(
    ("kind", "old", "new"),
    [
        ("home", "<h2>Each phone's time zone</h2>", "<h2>The phones</h2>"),
        ("home", "Was this phone in America/New_York", "Was this phone in America/Chicago"),
        ("home", "Yes, it kept this zone", "Yes, it kept a zone"),
        ("home", "value='other' required", "value='kept' required"),
        ("home", "name='device' value='dev:item1'", "name='device' value='dev:item2'"),
        ("home", "in another zone earlier. A result", "in another zone. A result"),
        ("home", "Results wait for your answers about 2", "Results wait for your answers about 3"),
        ("home", "Answer about 2 phones", "Answer about 3 phones"),
        ("home", "an answer counts only in an audit", "an answer counts at once"),
        ("home", "href='#zone-question'>Go to the questions", "href='#record'>Go to the questions"),
        ("home", "Go to the questions", "Go to the question"),
        ("front", "results wait for your answers about 2", "results wait for your answers about 1"),
        ("front", "href='/#zone-question'", "href='/#record'"),
        ("front", "Steps 5 to 8", "Steps 6 to 8"),
        ("front", "Answer first, then run", "Run"),
        ("front", "The audit sets each verdict", "Up to date"),
        ("front", "lists what is not answered", "lists what is answered"),
        ("claim", "one time zone for this phone, America/New_York", "one time zone, UTC"),
        ("claim", "in another zone on March 5, 2026", "in another zone on March 6, 2026"),
        ("claim", "so it waits for your answer", "so it stands without your answer"),
        ("claim", "href='/#zone-question'", "href='/#record'"),
        ("report", "in another zone on March 5, 2026", "in another zone on March 6, 2026"),
        ("report", "are not used until it is.", "are used until it is."),
        ("report", "(dev:item1) states one", "(dev:item2) states one"),
    ],
)
def test_a_changed_word_before_an_answer_is_a_fault(unanswered, kind, old, new):
    assert _new(unanswered, kind, old, new)


@pytest.mark.parametrize(
    ("kind", "old", "new"),
    [
        ("home", "<strong>No, it was in another zone", "<strong>Yes, it kept this zone"),
        ("home", "Mabillon cannot read another zone", "Mabillon can read another zone"),
        ("home", "<span class='vh'> for ", "<span class='vh'> of "),
        ("home", "A change applies when you", "It applies when you"),
        ("claim", "so this result is not used", "so this result is used"),
        ("claim", "“I don&#x27;t know”, so", "“Yes, it kept this zone”, so"),
        ("report", "Mabillon does not read another zone", "Mabillon reads another zone"),
        ("report", "“No, it was in another zone”. Mabillon", "“I don&#x27;t know”. Mabillon"),
    ],
)
def test_a_changed_word_after_an_answer_is_a_fault(answered, kind, old, new):
    assert _new(answered, kind, old, new)


@pytest.mark.parametrize("which", ["unanswered", "answered"])
@pytest.mark.parametrize("kind", ["home", "claim", "report"])
def test_a_page_without_its_words_about_the_zone_is_a_fault(request, which, kind):
    case = request.getfixturevalue(which)
    page = case[1][kind]
    cut = {
        "home": r"<section class='zone-question'.*?</section>",
        "claim": r"<p class='zone-waits'>.*?</p>",
        "report": r"<p class='gap zone-wait'>.*?</p>",
    }[kind]
    (block,) = re.findall(cut, page, re.S)
    assert _new(case, kind, block, "")
    assert _new(case, kind, block, block + block)
    if kind == "report":
        for item in re.findall(
            r"<li><strong>(?:A question|The answer) about a phone.*?</li>", page
        ):
            assert _new(case, kind, item, "")


def test_a_held_result_that_is_not_so_is_a_fault(unanswered, answered):
    assert not _bad(unanswered)
    assert not _bad(answered)
    change = "UPDATE check_results SET detail = replace(detail, ?, ?)"
    for old, new, what in (
        ("Waits for the examiner's answer", "Waits for the examiner’s answer", ""),
        ("read in America/New_York it is", "read in America/Chicago it is", "its window is read"),
        ("Waits for the examiner's answer about this phone's time zone:",
         "Not used, as the answer about this phone's time zone was “I don't know”:",
         "the answers were not given"),
    ):  # fmt: skip
        got = _bad(unanswered, change, old, new)
        assert got and any(what in x for x in got), old
    assert any(
        "stored as pass" in x
        for x in _bad(unanswered, "UPDATE check_results SET outcome = ? WHERE detail LIKE ?",
                      "pass", "%Waits for the examiner%")
    )  # fmt: skip
    assert any(
        "the answers were" in x for x in _bad(answered, change, "“No, it was in", "“It was in")
    )


def test_a_window_read_in_another_zone_keeps_its_clock_times():
    a = datetime(2026, 3, 5, 7, 31, tzinfo=UTC)  # 2:31 in New York
    b = datetime(2026, 3, 5, 7, 31, 59, 999999, tzinfo=UTC)
    got = reread(a, b, "America/New_York", "Europe/Paris", "Europe/Paris")
    assert got == (a.replace(hour=1), b.replace(hour=1))
