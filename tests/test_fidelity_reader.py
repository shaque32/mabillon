"""Every word of a page accounted for (eval/fidelity/read_words.py and what it uses).

The pages are the app's own, drawn for the synthetic case01 audited with stand-in components. That
case has features the reader does not know (Excel reports, a stand-in reviewer), so its pages are
not clean here: what is checked is that a change to a page changes what is said of it. That a
clean page gives no fault at all is held on the pages of three public phones (docs/changelog/).
"""

from __future__ import annotations

import html
import json
import random
import re
import shutil
import sqlite3
import urllib.parse
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from core import pipeline
from core.db import connect
from core.ingest import coverage
from core.ingest.cellebrite_excel import CellebriteExcelImporter
from core.report.html import TWO_TEXTS
from core.review.audit_log import append
from eval import run_pipeline
from eval.fidelity import plant_faults
from eval.fidelity import plant_words as pw
from eval.fidelity import trace_citations as tc
from eval.fidelity.case_facts import Fact, Facts
from eval.fidelity.case_quotes import CaseQuotes
from eval.fidelity.case_timeline import CaseTimeline
from eval.fidelity.check_counts import Counts
from eval.fidelity.check_totals import _IMPORT_NOTES
from eval.fidelity.claim_state import R0, R1, ClaimStates
from eval.fidelity.import_lines import SECOND, fill, lines
from eval.fidelity.listed_names import ListedNames
from eval.fidelity.page_floor import _place
from eval.fidelity.page_tree import fold, parse, pattern, text_of
from eval.fidelity.read_leads import _NOTES, _dated, _name_words, _note_holds
from eval.fidelity.read_report import _limits, _made, _produced
from eval.fidelity.read_words import PageReader
from eval.fidelity.signs import holds
from eval.fidelity.time_words import time_said
from eval.pipeline_fakes import fake_components
from eval.synthetic.ufdr import model, report_xml, write_package
from tests.test_sides_table import _db, _import
from tests.test_written_twice import CALL, CALLS, MESSAGES, XL_HEAD, XL_ROW, _package, _payload
from ui.app import App, Request

ZONES = {"item1": "America/New_York", "item2": "America/New_York"}
HOST = {"host": "127.0.0.1:8765"}


@pytest.fixture(scope="module")
def case(tmp_path_factory) -> tuple[Path, dict[str, str]]:
    """An audited case and its pages, by file name."""
    db = tmp_path_factory.mktemp("reader") / "case01.db"
    run_pipeline.build_case("case01", db).close()
    conn = connect(db)
    pipeline.run_audit(conn, fake_components(accept=False))
    conn.commit()
    conn.close()
    app = App(str(db), expert="Test Expert", port=8765)

    def get(path: str, **query: str) -> str:
        return app.handle(Request("GET", path, dict(query), dict(HOST))).text

    # the report itself, and the page before it
    at = {"home": "/", "report": "/report/read", "front": "/report"}
    pages = {f"{x}.html": get(at.get(x, f"/{x}")) for x in tc.SCREENS}
    for cid in ("C01", "C05"):
        pages[f"claim_{cid}.html"] = get("/claim", id=cid)
    link = re.search(r"href='/evidence\?id=([^'#]+)", "".join(pages.values()))
    assert link is not None
    item = urllib.parse.unquote(html.unescape(link[1]))
    pages["evidence_0001.html"] = get("/evidence", id=item)
    return db, pages


@pytest.fixture(scope="module")
def reader(case) -> PageReader:
    r = tc.page_reader(case[0], ZONES)
    assert r is not None
    return r


def _faults(r: PageReader, name: str, page: str) -> Counter:
    kind, _, claim = name.removesuffix(".html").partition("_")
    found = r.read(kind, name, page, claim if kind == "claim" else None)
    return Counter((f.kind, f.shown, f.should) for f in found)


def test_every_page_kind_the_app_draws_has_a_reader(case, reader):
    for name, page in case[1].items():
        said = _faults(reader, name, page)
        assert reader.heard, name  # its fixed sentences were read
        assert not any("no kind" in x for _, x, _ in said)


@pytest.mark.parametrize("kind", sorted(pw.PLANTS))
def test_an_error_planted_anywhere_is_a_new_fault(case, reader, kind):
    db, pages = case
    words, rng = pw.Words(db), random.Random(f"reader {kind}")  # noqa: S311 - a seeded sample
    tried = 0
    for name in (
        "claims.html",
        "timeline.html",
        "gaps.html",
        "claim_C05.html",
        "evidence_0001.html",
        "home.html",
        "front.html",
        "selection.html",
        "identities.html",
    ):
        page = pages[name]
        got = pw.planted(kind, page, pw.visible(page), words, rng)
        if got is not None:
            tried += 1
            # a part the reader cannot read here (a stand-in's) is a fault until it is left out
            assert _faults(reader, name, page) != _faults(reader, name, got[0]), f"{name}: {got[1]}"
    if kind != "link to another record":
        assert tried


def test_each_count_in_a_claim_pages_line_on_its_quotes_is_worked_out_again(case, reader):
    """Selection audit: "¶6 quotes 2 messages from 1 exchange; ...". PageCounts leaves the line to
    this reader, which writes it again from the case, so any other number fails the trace."""
    name = "claim_C05.html"
    page = case[1][name]
    line = re.search(r"<p class='caution'>Selection audit: .*?</p>", page)
    assert line is not None
    drawn = _faults(reader, name, page)
    assert not any("Selection audit" in x for _, *said in drawn for x in said)
    # quoted, from how many exchanges, not quoted, and of those between two quoted ones
    counts = list(re.finditer(r"(?<=[a-z;,] )\d+(?= )", line[0]))
    assert [m[0] for m in counts] == ["2", "1", "2", "2"]
    for m in counts:
        other = f"{line[0][: m.start()]}{int(m[0]) + 1}{line[0][m.end() :]}"
        new = _faults(reader, name, page.replace(line[0], other)) - drawn
        assert new and {kind for kind, _, _ in new} <= tc.MISMATCH, other


@pytest.mark.parametrize("name", ["claim_C05.html", "report.html"])
def test_a_record_a_lead_gives_twice_is_a_fault(reader, name):
    """In the report too, where no other page is read yet to hold the lead against."""

    def said(*rows: str) -> bool:
        listed = "".join(f"<li>{x}</li>" for x in rows)
        lead = f"<div class='alt' data-kind='clock'><ul>{listed}</ul></div>"
        return any(
            should == "each record of a lead once" for _, _, should in _faults(reader, name, lead)
        )

    assert said("item1 Call[1]", "item1 Call[2]", "item1 Call[1]")
    assert not said("item1 Call[1]", "item1 Call[2]")


@pytest.mark.parametrize(
    ("before", "logged", "right", "wrong"),
    [
        ("08:13:58.1", "08:14:00.8", ("08:13", "08:14"), ("08:12", "08:15", "09:14")),
        ("08:00:00", "08:14:00.8", ("08:13", "08:14"), ("08:12", "08:05", "08:00")),
        ("08:00:00", "08:14:30", ("08:14",), ("08:13", "08:00")),
        ("08:14:00.1", "08:14:00.8", ("08:14",), ("08:13",)),
        ("08:14:00.2", "08:13:59.9", ("08:13",), ("08:14",)),  # two writers' clocks crossed
    ],
)
def test_a_reports_time_is_its_log_entrys_or_seconds_before(reader, before, logged, right, wrong):
    """However long ago the log's entry before the report's was."""

    def made(shown: str) -> str:
        reader.root = parse(f"<p class='made'>Case x · made 2026-12-24 {shown} UTC</p>")
        times = (f"2026-12-24T{before}Z", f"2026-12-24T{logged}Z")
        return _made(reader, [(1, t, "", "", "", "") for t in times])

    for shown in right:
        assert made(shown) == f"2026-12-24 {shown}"
    for shown in wrong:
        assert made(shown) == f"2026-12-24 {logged[:5]}"


def test_a_report_dated_minutes_early_is_a_wrong_time(case, reader):
    page = case[1]["report.html"]
    shown = re.search(r" · made ([\d-]{10} [\d:]{5}) UTC", page)
    assert shown
    early = f"{datetime.fromisoformat(shown[1]) - timedelta(minutes=9):%Y-%m-%d %H:%M}"
    wrong = page[: shown.start(1)] + early + page[shown.end(1) :]
    new = _faults(reader, "report.html", wrong) - _faults(reader, "report.html", page)
    assert any(kind == "wrong text" and early in said for kind, said, _ in new)


STRAY = "The defendant deleted the messages at 3:02 AM."


@pytest.mark.parametrize(
    ("name", "box"),
    [
        ("home.html", "<ul class='ov-tally'>"),
        ("home.html", "<ol class='k-steps'>"),
        ("front.html", "<ul class='rep-tally'>"),
        ("gaps.html", "<table class='gap-recs'>"),
        ("identities.html", "<table class='ids-t n2'>"),
        ("selection.html", "<table class='pl-list'>"),
        ("evidence_0001.html", "<dl class='k-facts'>"),
        ("claim_C05.html", "<ul class='needs'>"),
        ("report.html", "<table class='summary'>"),
    ],
)
def test_a_word_beside_the_parts_a_rule_compares_is_read_too(case, reader, name, box):
    """A rule that reads a table's cells or a list's lines leaves no other word there unread."""
    page = case[1][name]
    at = page.index(box) + len(box)
    before = _faults(reader, name, page)
    for new in (f"<caption>{STRAY}</caption>", f"<b>{STRAY}</b>", STRAY):
        said = _faults(reader, name, page[:at] + new + page[at:]) - before
        assert any(STRAY in shown for _, shown, _ in said), new
    labelled = f'{page[: at - 1]} aria-label="{STRAY}"{page[at - 1 :]}'
    assert any(STRAY in shown for _, shown, _ in _faults(reader, name, labelled) - before)


def test_no_element_of_a_page_takes_a_word_unread(case, reader):
    """One word more, first or last in an element: a sample of every kind of page's elements."""
    rng = random.Random("stray")  # noqa: S311 - a seeded sample
    words = pw.Words(case[0])
    for name, page in case[1].items():
        before = _faults(reader, name, page)
        for kind in ("words added", "label added"):
            for _ in range(12):
                got = pw.planted(kind, page, "", words, rng)
                assert got is not None
                assert _faults(reader, name, got[0]) != before, f"{name}: {got[1]}"


@pytest.mark.parametrize("kind", sorted(tc.WHOLE))
def test_a_page_no_pattern_check_reads_has_each_of_its_numbers_read(case, reader, kind):
    """The checks that find counts and times by their shape skip these pages, so the reader of
    the page has to find a number that is one off, wherever it stands."""
    name = {"evidence": "evidence_0001"}.get(kind, kind) + ".html"
    page, rng = case[1][name], random.Random(kind)  # noqa: S311 - a seeded sample
    before, tried = _faults(reader, name, page), 0
    for _ in range(40):
        got = plant_faults.page_count(page, rng)
        if got is not None:
            tried += 1
            assert _faults(reader, name, got[0]) != before, got[1]
    assert tried


def test_a_time_the_tool_stored_is_planted_beside_the_computers_clock(case, reader):
    page, rng = case[1]["home.html"], random.Random(1)  # noqa: S311 - a seeded sample
    new, what = plant_faults.tool_minute(page, rng) or ("", "")
    assert what.startswith("tool time ") and len(new) == len(page)
    assert _faults(reader, "home.html", new) != _faults(reader, "home.html", page)


@pytest.mark.parametrize("kind", sorted(tc.WHOLE))
def test_an_element_added_anywhere_is_read(case, reader, kind):
    """One more element in a box whose parts are read one by one is no part anybody read."""
    name = {"evidence": "evidence_0001"}.get(kind, kind) + ".html"
    page, rng = case[1][name], random.Random(kind)  # noqa: S311 - a seeded sample
    before = _faults(reader, name, page)
    inside = [
        m.end()
        for m in re.finditer(r"<(?:div|section|ul|ol|li|table|tr|td|p|dl|span)\b[^>]*>", page)
    ]
    for at in rng.sample(inside, 30):
        for new in (f"<caption>{STRAY}</caption>", f"<div>{STRAY}</div>"):
            assert _faults(reader, name, page[:at] + new + page[at:]) != before, page[:at][-80:]


def test_a_stray_element_among_the_strips_is_named(reader, case):
    page = re.sub(r"(<div class=.strips.[^>]*>)", r"\1<b>stray</b>", case[1]["gaps.html"], count=1)
    kinds = {k for k, _, _ in _faults(reader, "gaps.html", page)}
    assert "wrong text" in kinds or "unread text" in kinds


def test_a_case_with_no_verdict_fails_every_page(case, tmp_path):
    """An audit that stopped before its verdicts leaves nothing to read a page against."""
    db = tmp_path / "case01.db"
    shutil.copy(case[0], db)
    c = sqlite3.connect(db)
    c.execute("DELETE FROM verdicts")
    c.commit()
    c.close()
    with tc.Tracer(db, {}, ZONES, None, None, None) as t:
        for name, page in case[1].items():
            rep = tc.Report()
            t.check_page(name, page, rep)
            assert any(f.kind == tc.UNREAD_TEXT and "no verdict" in f.detail for f in rep.findings)
            assert not rep.ok()


@pytest.mark.parametrize("name", [f"{x}.html" for x in tc.SCREENS])
def test_an_empty_page_is_missing_what_it_must_say(reader, name):
    for page in ("", "<!doctype html><html><body></body></html>"):
        assert any(k == "missing text" for k, _, _ in _faults(reader, name, page))


def test_a_date_no_calendar_has_is_a_fault_and_not_the_end_of_the_run(case):
    db, pages = case
    page = pages["timeline.html"]
    bad = re.sub(r"title='2026-(\d\d)-\d\d ", r"title='2026-\1-32 ", page, count=1)
    assert bad != page
    with tc.Tracer(db, {}, ZONES, None, None, None) as t:
        before, after = tc.Report(), tc.Report()
        t.check_page("timeline.html", page, before)
        t.check_page("timeline.html", bad, after)
    kinds = [
        {(f.kind, f.shown) for f in r.findings if f.kind in tc.MISMATCH} for r in (before, after)
    ]
    assert kinds[1] - kinds[0]


def test_a_check_that_stops_fails_the_page_and_the_others_still_run(case, monkeypatch):
    db, pages = case
    with tc.Tracer(db, {}, ZONES, None, None, None) as t:

        def stop(page: str, text: str, rep: tc.Report) -> None:
            raise ValueError("month must be in 1..12")

        stop.__name__ = "blocks"
        monkeypatch.setattr(t, "blocks", stop)
        rep = tc.Report()
        t.check_page("gaps.html", pages["gaps.html"], rep)
    stopped = [f for f in rep.findings if f.kind == tc.STOPPED]
    assert [f.page for f in stopped] == ["gaps.html"] and "month must be" in stopped[0].shown
    assert not rep.ok()
    assert rep.counts["tool-stored times shown"] or rep.counts["pages read word for word"]


def test_a_marked_drop_down_choice_is_held_to_the_account_it_names(case):
    """An account's app and number stand in no input as one phrase, so the choice is compared
    with the account its value names and not looked up as a quote."""
    db, pages = case
    choice = ">Phone +12125550105 · Bay Ridge Tire</option>"
    marked = re.sub(
        r">(.*) · (.*)</", r'><span class="q">\1</span> · <span class="q">\2</span></', choice
    )
    page = pages["identities.html"]
    assert page.count(choice) == 1

    def found(text: str) -> set[tuple[str, str]]:
        rep = tc.Report()
        with tc.Tracer(db, {}, ZONES, None, None, None) as t:
            t.check_page("identities.html", text, rep)
        return {(f.kind, f.shown) for f in rep.findings if f.kind in tc.MISMATCH}

    as_drawn = found(page)
    assert found(page.replace(choice, marked)) == as_drawn
    for wrong in ("Bay Ridge Tyre", "Dan P"):
        assert found(page.replace(choice, marked.replace("Bay Ridge Tire", wrong))) - as_drawn


def test_a_page_of_no_known_kind_fails(case):
    with tc.Tracer(case[0], {}, ZONES, None, None, None) as t:
        rep = tc.Report()
        t.check_page("exhibits.html", "<p>Hello</p>", rep)
    assert any(f.kind == tc.UNREAD_TEXT for f in rep.findings)


def test_a_line_break_between_blocks_may_be_there_or_not_but_a_space_in_a_name_may_not(reader):
    def same(page: str, should: str) -> bool:
        node = parse(page).kids[0]
        reader.out = []
        reader.same(node, should)
        return not reader.out

    assert same("<li><b>C01</b><span>page 1</span></li>", "C01 page 1")
    assert same("<li><b>C01</b><span>page 1</span></li>", "C01page 1")
    assert same("<li>sent by <span class='q'>ThisIsDFIR</span>.</li>", "sent by ThisIsDFIR.")
    assert not same("<li>sent by <span class='q'>ThisIs DFIR</span>.</li>", "sent by ThisIsDFIR.")
    assert not same("<li>not found</li>", "found")


def test_what_a_person_hears_or_hovers_is_text_too():
    page = "<p>Seen<a title='Open it' href='/x'>here</a><input type='hidden' value='x'></p>"
    assert "Open it" in text_of(parse(page))
    seen = pw.visible(page)
    assert len(seen) == len(page)
    assert "Open it" in seen and "/x" not in seen and "'x'" not in seen
    assert fold(seen.replace("\x00", " ")) == "Seen Open it here"


def test_a_sentence_is_read_only_whole():
    pat = pattern("Not found in {n#} messages?.")
    assert pat.fullmatch("Not found in 12 messages.")
    assert pat.fullmatch("Found in 12 messages.") is None
    assert pat.fullmatch("Not found in twelve messages.") is None


def test_two_stated_times_worded_alike_are_told_apart_by_their_dates():
    def on(day: int) -> SimpleNamespace:
        w = {"raw": "that night", "start_utc": f"2026-03-0{day}T23:00:00Z"}
        return SimpleNamespace(params={"window": w | {"end_utc": f"2026-03-0{day + 1}T11:00:00Z"}})

    claim = SimpleNamespace(assumptions=[on(2), on(4)])
    second = _dated(claim, "that night (2026-03-04 23:00 to 2026-03-05 11:00 UTC)")
    assert second is not None and second["start_utc"] == "2026-03-04T23:00:00Z"
    assert _dated(claim, "that night (2026-03-04 23:00 to 2026-03-06 11:00 UTC)") is None
    assert _dated(claim, "that day (2026-03-04 23:00 to 2026-03-05 11:00 UTC)") is None


def test_a_record_that_reads_as_another_does_carries_its_time():
    def record(kind: str, minute: int | None) -> SimpleNamespace:
        at = None if minute is None else datetime(2026, 3, 4, 18, minute, tzinfo=UTC)
        return SimpleNamespace(kind=kind, name="", source="item1", utc=at)

    facts = Facts.__new__(Facts)
    facts.recs = {
        "msg:item1:1": record("message", 14),
        "msg:item1:2": record("message", 15),
        "msg:item1:3": record("message", None),
        "msg:item1:4": record("message", None),
        "call:item1:1": record("call", 16),
    }
    facts.called = lambda source: "Item 1"
    facts.zone = lambda f: None
    states = ClaimStates.__new__(ClaimStates)
    states.facts, states.cited, states.numbered = facts, [], {}
    lines = [states.links(["msg:item1:4"], 3), states.links(list(facts.recs), 5)]
    first, second = (x.replace(R0, "").replace(R1, "") for x in states.with_numbers(lines))
    # one number for a record through the whole claim, in the order its lines show them
    assert first == "msg:item1:4(1)"
    assert second == "msg:item1:1@; msg:item1:2@; msg:item1:3(2); msg:item1:4(1); and call:item1:1"


Q = '<span class="q">{}</span>'.format
ROWS = {
    "A": f"<li>[account name 1]: “{Q('Deleted Account')}” (account name, {Q('Telegram 1')},"
    f" {Q('Telegram 2')}, {Q('Telegram 3')} and 1 more)</li>",
    "B": f"<li>[name 1]: “{Q('O&#x27;Brien, leader')}” (account name, {Q('Telegram 5')}; contact"
    f" name, {Q('contact:1')})</li>",
}


def _listed(*rows: str) -> str:
    return (
        "<div class='names-here'><p>Names that hold a word Mabillon never prints in a sentence of"
        f" its own:</p><ul>{''.join(rows)}</ul></div>"
    )


@pytest.fixture
def names(tmp_path) -> ListedNames:
    db = tmp_path / "case.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE accounts (app TEXT, identifier TEXT, display_name TEXT)")
    c.execute("CREATE TABLE contacts (id TEXT, name TEXT, identifier TEXT)")
    c.execute("CREATE TABLE audit_log (actor TEXT)")
    held = [(str(n), "Deleted Account") for n in (3, 1, 4, 2)] + [("5", "O'Brien, leader")]
    c.executemany("INSERT INTO accounts VALUES ('Telegram', ?, ?)", [*held, ("6", "Dan P")])
    c.execute("INSERT INTO contacts VALUES ('contact:1', 'O''Brien, leader', '555')")
    c.execute("INSERT INTO contacts VALUES ('contact:Deleted 7', 'Bo', '556')")
    c.commit()
    c.close()
    return ListedNames(db)


SAID = "<p>From telegram 1 ([account name 1]) to [name 1]</p>"


def test_a_name_is_read_where_its_label_stands(names):
    """#380: a sentence says "[account name 1]", and the list under it gives the name."""
    a, b = ROWS["A"], ROWS["B"]
    whole = "<p>From telegram 1 (Deleted Account) to O&#x27;Brien, leader</p>"
    assert names.read(f"<div>{SAID}{_listed(a, b)}</div>") == f"<div>{whole}</div>"
    assert names.count == 2
    # one list for each part, the same labels in both, a tooltip, and a message that says a label
    cited = Q("[account name 1]")
    page = f"<div><p title='[account name 1]'>{cited}</p>{_listed(a)}</div><div>{SAID}{{}}</div>"
    assert names.read(page.format(_listed(a, b))) == (
        f"<div><p title='Deleted Account'>{cited}</p></div><div>{whole}</div>"
    )
    # a record's id is cited in a sentence only for its words; another span stays
    ids = "<p>From {} by {}</p>".format
    assert names.read(ids(Q("contact:Deleted 7"), Q("Deleted 7"))) == ids(
        "contact:Deleted 7", Q("Deleted 7")
    )
    # a label holds only in the part its list ends
    left = names.read(f"<div>{SAID}{_listed(a, b)}</div><p>[account name 1]</p>")
    assert left.endswith("<p>[account name 1]</p>")


@pytest.mark.parametrize(
    ("right", "wrong"),
    [
        ("Deleted Account", "Deleted Accounts"),
        ("[account name 1]", "[contact name 1]"),
        ("[account name 1]", "[account name 2]"),
        ("Telegram 2", "Telegram 6"),
        ("and 1 more", "and 2 more"),
        ("(account name, ", "("),
        (ROWS["A"], ""),
        (ROWS["A"], ROWS["A"] * 2),
        ("never prints", "prints"),
    ],
)
def test_a_list_that_is_wrong_in_anything_stays_to_be_read(names, right, wrong):
    lists = _listed(*ROWS.values())
    assert right in lists
    read = names.read(f"<div>{SAID}{lists.replace(right, wrong)}</div>")
    assert "names-here" in read or "[account name 1]" in read
    # and so does one with a name that nothing above it gives
    assert "names-here" in names.read(f"<div><p>[name 1]</p>{lists}</div>")


def test_one_element_may_hold_several_lists(names):
    """The report has a list below its opening part and one at its end, both in the body."""
    first, last = _listed(ROWS["A"]), _listed(*ROWS.values())
    said = SAID.replace("to [name 1]", "")
    read = names.read(f"<body>{said}{first}<h2>More</h2>{SAID}{last}</body>")
    assert "names-here" not in read
    assert "[" not in read
    # a name below its list is not one the list explains
    assert "[account name 1]" in names.read(f"<body>{said}{first}{said}</body>")


def test_the_records_of_two_fields_of_one_kind_count_together(tmp_path):
    """An app's name stands on its conversations and on its calls."""
    db = tmp_path / "case.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE threads (id TEXT, title TEXT, app TEXT)")
    c.execute("CREATE TABLE calls (id TEXT, app TEXT)")
    c.execute("CREATE TABLE audit_log (actor TEXT)")
    c.executemany("INSERT INTO threads VALUES (?, 'Bo', 'Deleted')", [("thr:1",), ("thr:2",)])
    c.executemany("INSERT INTO calls VALUES (?, 'Deleted')", [("call:1",), ("call:2",)])
    c.commit()
    c.close()
    said = "app name, call:1, call:2, thr:1 and 1 more"
    assert ListedNames(db).names == {"Deleted": ("app name", said)}


def test_a_given_zone_is_told_as_set_aside_for_a_phone_that_changed_zone(case, tmp_path):
    """#336: the expert's zone is not read, and the report says whose it was and when."""
    db = tmp_path / "case01.db"
    shutil.copy(case[0], db)
    c = sqlite3.connect(db)
    given = {"device_id": "dev:item1", "zone": "America/New_York"}
    c.execute(
        "INSERT INTO audit_log SELECT max(seq) + 1, '2026-12-01T00:00:00Z', 'expert:jane',"
        " 'device.timezone', ?, 'x', 'y' FROM audit_log",
        (json.dumps(given),),
    )
    c.commit()
    said = {}
    for spans in (None, []):
        payload = json.dumps({"leapp": {"device": {"zone_spans": spans}}})
        c.execute(
            "UPDATE source_coverage SET payload_json = ? WHERE source_id = 'item1'", (payload,)
        )
        c.commit()
        r = tc.page_reader(db, ZONES)
        assert r is not None
        r.log_length = len(r.words.log)
        said[spans is None] = " ".join(x for part in _limits(r) for x in part)
    c.close()
    aside = " kept time in America/New_York; Mabillon did not read it"
    assert "The phone's time zone is an expert statement" in said[True]
    assert aside not in said[True]
    assert "The phone's time zone is an expert statement" not in said[False]
    assert aside in said[False]
    assert "expert:jane said on 2026-12-01T00:00:00Z that" in said[False]


def test_a_cited_message_that_holds_two_texts_is_read_as_the_pages_say_it(case, tmp_path):
    """The line beside the cited record, and the Selection audit's, and no word of a cut quote."""
    db = tmp_path / "case01.db"
    shutil.copy(case[0], db)
    c = sqlite3.connect(db)
    rows = c.execute(
        "SELECT DISTINCT a.claim_id, m.id, m.body FROM evidence_items e JOIN messages m"
        " ON m.id = e.record_id JOIN assumptions a ON a.id = e.assumption_id"
        " WHERE e.stance != 'irrelevant' AND e.quote = m.body ORDER BY 1, 2"
    ).fetchall()
    placed = tc.page_reader(db, ZONES).quotes.quotes.values()
    quoted = {i for quotes in placed for q in quotes for i in q.sure}
    cid, mid, body = next(x for x in rows if x[1] in quoted)

    def drawn(name: str, path: str, **query: str) -> Counter:
        r = tc.page_reader(db, ZONES)
        page = App(str(db), expert="Test Expert", port=8765).handle(
            Request("GET", path, dict(query), dict(HOST))
        )
        said.append(page.text)
        return _faults(r, name, page.text)

    read = tc.page_reader(db, ZONES)
    cited = [
        it for c_ in read.words.claims.values() for it in c_.items if it.stance != "irrelevant"
    ]
    own = next(it.id for it in cited if it.record == mid)
    thread = read.facts.recs[mid].thread
    beside_it = next(
        it.id for it in cited if it.record != mid and read.facts.recs[it.record].thread == thread
    )
    pages = [("report.html", "/report/read", {}), (f"claim_{cid}.html", "/claim", {"id": cid})]
    pages += [("evidence_1.html", "/evidence", {"id": i}) for i in (own, beside_it)]
    pages.append(("selection.html", "/selection", {}))
    said: list[str] = []
    before = [drawn(n, p, **q) for n, p, q in pages]
    assert not any("two different texts" in x for x in said)
    c.execute("UPDATE messages SET body = ? WHERE id = ?", (f"{body}\n‖\nsee you never", mid))
    c.commit()
    c.close()
    said.clear()
    after = [drawn(n, p, **q) for n, p, q in pages]
    assert all("two different texts" in x for x in said)
    # as many faults as before (the stand-in case has its own), and none on the lines themselves
    assert [f.total() for f in after] == [f.total() for f in before]
    assert not any("both are shown" in " ".join(f) for faults in after for f in faults)
    r = tc.page_reader(db, ZONES)
    beside = {r.beside(it) for it in r.words.items.values() if it.record == mid}
    assert beside == {TWO_TEXTS}
    assert all(TWO_TEXTS in html.unescape(x) for x in said[:2])
    counts = Counts(db, ZONES)
    counts.selection("report.html", said[0])
    assert counts.read["of two texts"] and counts.read["quoted in part"]
    assert not [x for x in counts.bad if "two texts" in x[2] or "in part" in x[2]]


def test_the_message_of_an_attachment_is_read_when_it_holds_two_texts(case, tmp_path):
    """The page is about the file, so the note on its message's row speaks of no quoted words."""
    db = tmp_path / "case01.db"
    shutil.copy(case[0], db)
    c = sqlite3.connect(db)
    att, mid, name = c.execute("SELECT id, message_id, file_name FROM attachments").fetchone()
    # no claim of the stand-in case cites its one attachment: a message's item is copied for it
    c.execute(
        "INSERT INTO evidence_items SELECT 'ev:att', x.assumption_id, x.source_id, m.locator, ?,"
        " x.stance, ?, x.rationale, x.tier, x.model_run_id FROM evidence_items x, messages m"
        " WHERE m.id = ? AND x.source_id = m.source_id AND x.record_id LIKE 'msg:%' LIMIT 1",
        (att, name, mid),
    )
    c.commit()

    def drawn() -> tuple[str, Counter]:
        r = tc.page_reader(db, ZONES)
        page = App(str(db), expert="Test Expert", port=8765).handle(
            Request("GET", "/evidence", {"id": "ev:att"}, dict(HOST))
        )
        return page.text, _faults(r, "evidence_1.html", page.text)

    before, faults = drawn()
    c.execute("UPDATE messages SET body = body || ? WHERE id = ?", ("\n‖\nsee you never", mid))
    c.commit()
    c.close()
    after, now = drawn()
    assert "two different texts" not in before and after.count("two different texts") == 1
    assert "the words quoted may be" not in after
    assert now.total() == faults.total()
    assert not any("two different texts" in " ".join(f) for f in now)


def test_the_timeline_names_the_phones_it_cannot_place(case, tmp_path):
    """One with no zone, and one whose import found a change of zone (#336)."""
    db = tmp_path / "case01.db"
    shutil.copy(case[0], db)
    c = sqlite3.connect(db)
    payload = json.dumps({"leapp": {"device": {"zone_spans": []}}})
    c.execute("UPDATE source_coverage SET payload_json = ? WHERE source_id = 'item1'", (payload,))
    c.commit()
    c.close()

    def notes(zones: dict[str, str]) -> set[str]:
        r = tc.page_reader(db, zones)
        assert r is not None
        rows = CaseTimeline(r.facts, r.words, r.quotes.counts, 5).rows
        return {n for row in rows for n in row.notes if n.endswith("not compared here.")}

    assert notes(ZONES) == set()
    one, two = notes({}), notes({"item2": "America/New_York"})
    assert len(one) == 2 and len(two) == 1
    (moved,) = two
    assert moved in one
    assert " recorded more than one time zone or a change of zone, so its times are" in moved
    assert any(" does not state its time zone, so its records" in n for n in one)


@pytest.mark.parametrize(
    ("raw", "note"),
    [
        ("1705345982", " (UTC epoch seconds)"),
        ("1705345982.6", " (UTC epoch seconds)"),
        ("1705345983.5", ""),  # a count that gives another time
        ("1705345982 (LEAPP UTC epoch)", ""),
        ("1/15/2024 7:13:02 PM", ""),
        (None, ""),
    ],
)
def test_a_bare_count_of_seconds_is_named_only_when_it_gives_the_time(raw, note):
    utc = datetime(2024, 1, 15, 19, 13, 2, tzinfo=UTC)
    f = Fact(
        "msg:p:t/1", "message", "p", "t/1", utc, "2024-01-15T19:13:02Z", raw, "hello", stored=utc
    )
    assert f.seconds_note == note


# the draft request 1.2.0 in its own words, as #389 changes it from 1.1.0
LETTER = (
    (
        " consists of the examiner-generated report(s) listed below. A report",
        " includes the files listed below. Each is an examiner-generated report. A report",
    ),
    ("for each device listed:", "for each device listed, except what has already been produced:"),
    ("Reports produced so far:", "Files this request covers:"),
    ("request draft 1.1.0)", "request draft 1.2.0)"),
)


@pytest.mark.parametrize("version", ["1.1.0", "1.2.0"])
def test_the_draft_request_is_read_in_either_version(case, reader, version):
    page = case[1]["report.html"]
    letter = html.unescape(re.search(r"<pre class='letter'>(.*?)</pre>", page, re.S)[1])
    for old, new in LETTER:
        now, other = (new, old) if version == "1.2.0" else (old, new)
        assert (now in letter) != (other in letter), old
        letter = letter.replace(other, now)

    def faults(text: str) -> int:
        said = _faults(reader, "report.html", f"<pre class='letter'>{html.escape(text)}</pre>")
        return sum(n for (kind, shown, _), n in said.items() if "DRAFT FOR COUNSEL" in shown)

    assert not faults(letter)
    assert faults(letter.replace("item1.xlsx", "item9.xlsx"))
    for old, new in LETTER[:3]:  # one version's words in the other's letter
        now, other = (new, old) if version == "1.2.0" else (old, new)
        assert faults(letter.replace(now, other))


@pytest.mark.parametrize(
    ("curated", "said"),
    [
        ([True], "file listed below. It is an examiner-generated report. A report"),
        ([False], "file listed below. It does not state whether"),
        ([True, True], "files listed below. Each is an examiner-generated report. A report"),
        ([False, False], "files listed below. Each does not state whether"),
        ([True, False], "Item 1 is an examiner-generated report. A report"),
        ([True, False], "from. Item 2 does not state whether"),
        ([True, False, True, False], "Items 1, 3 are examiner-generated reports. A report"),
        ([True, False, True, False], "from. Items 2, 4 do not state whether"),
    ],
)
def test_the_request_says_of_each_file_only_what_it_states(curated, said):
    assert said in _produced(curated)


@pytest.mark.parametrize(
    ("key", "said"),
    [
        ("app_notice_without_direction", "is a notice the app put in the chat itself"),
        ("service_columns_disagree", "has two columns stating different message services"),
        ("call_kind_not_read", "about whether it is a voice or a video call"),
        ("call_kind_columns_disagree", "a voice call, a video call or a voicemail"),
    ],
)
def test_an_import_line_on_a_service_or_a_call_kind_is_known(key, said):
    table = {"name": "Messages", "flagged_locators": {key: ["Messages row 4"]}}
    (line,) = lines({"importer": "ufdr", "tables": [table]})
    assert line.startswith("In Messages, 1 record ") and said in line
    assert "cannot read" not in line and "(see Messages row 4)" in line


SERVICE_NOTES = {
    False: "Its records do not say which kind a message is, so a record from Native Messages may be"
    " either, whatever word the claim uses.",
    True: "Unless a record's own line says which service it was stored as, it may be either,"
    " whatever word the claim uses.",
}


@pytest.mark.parametrize("new", [False, True])
def test_the_note_on_messages_held_together_is_read_in_either_wording(reader, new):
    def faults(note: str) -> int:
        page = f"<p class='warn'>Native Messages holds iMessages and SMS together. {note}</p>"
        return sum(
            k == "unread text" and "Native Messages holds" in x
            for k, x, _ in _faults(reader, "claim_C01.html", page)
        )

    assert not faults(SERVICE_NOTES[new])
    assert faults(SERVICE_NOTES[new].replace("either", "an SMS"))
    page = f"<p>Native Messages holds iMessages and SMS together. {SERVICE_NOTES[new]}</p>"
    _faults(reader, "claim_C01.html", page)
    assert reader.heard[_place("claim", "Native Messages holds iMessages and SMS together")] == 1


def test_a_report_words_what_it_reads_of_a_service_one_way(reader):
    """The services an import reads, named as the report's own note on them is worded."""
    table = {"name": "Messages", "flagged_locators": {"service_not_read": ["Messages row 4"]}}
    p = {"importer": "ufdr", "tables": [table]}
    for new, note in SERVICE_NOTES.items():
        _faults(reader, "report.html", f"<p>{note}</p>")
        assert reader.services_told is new
        assert ("SMS, MMS or RCS)" in lines(p, new)[0]) is new


# ---------------------------------------------------------------- what CodeRabbit found on #388


@pytest.mark.parametrize(
    ("quote", "held"),
    [
        ("meet me ... at noon", True),
        ("Meet me… noon.", True),
        ("at noon ... meet me", False),
        ("meet me, at noon", False),
    ],
)
def test_a_quote_with_words_left_out_is_held_part_by_part(quote, held):
    assert holds("Meet me tomorrow at noon", quote) is held


def test_a_link_to_a_claim_whose_id_only_starts_alike_is_a_fault(case, reader):
    page = case[1]["claim_C05.html"]
    before = _faults(reader, "claim_C05.html", page)
    link = "href='/claim?id=C06'"
    assert page.count(link) >= 3  # the pager's, and the next claim's at the top and the foot
    for k in range(page.count(link)):
        parts = page.split(link)
        new = link.join(parts[: k + 1]) + link.replace("C06", "C060") + link.join(parts[k + 1 :])
        assert _faults(reader, "claim_C05.html", new) - before, k


def test_an_items_label_opens_that_item(case, reader):
    page = case[1]["claim_C05.html"]
    before = _faults(reader, "claim_C05.html", page)
    for old, new in (
        ("for='pick-1'>Item 1", "for='pick-2'>Item 1"),
        ("id='pick-1'", "id='pick-3'"),
    ):
        assert old in page
        assert _faults(reader, "claim_C05.html", page.replace(old, new, 1)) - before


def test_each_person_has_one_part_of_the_table(case, reader):
    page = case[1]["identities.html"]
    before = _faults(reader, "identities.html", page)
    parts = re.findall(r"<tbody>.*?</tbody>", page, re.S)[:2]
    assert len(parts) == 2 and all("rowgroup" in p for p in parts)
    a, b = parts
    for new in (b + b, a, a + b + b, b + a):  # one twice, one gone, one more, the other way round
        assert _faults(reader, "identities.html", page.replace(a + b, new, 1)) - before


def test_an_appendix_with_no_claim_left_is_missing(case, reader):
    page = case[1]["report.html"]
    assert "claim-ids" in page
    said = _faults(reader, "report.html", page.replace("claim-ids", "x-ids"))
    assert any("the rule _ids reads (0 of" in should for *_, should in said)
    assert not any("_ids reads" in x for *_, x in _faults(reader, "report.html", page))


def test_a_list_of_names_cut_short_or_with_a_hover_text_stays(names):
    whole = f"<div>{SAID}{_listed(*ROWS.values())}</div>"
    assert "names-here" not in names.read(whole)
    cut = whole[: whole.index("</ul>")]
    assert names.read(cut) == cut
    hover = whole.replace("Telegram 1", "<span title='wrong'>Telegram 1</span>")
    assert hover != whole and "names-here" in names.read(hover)


def test_a_phone_with_no_zone_has_its_bars_read_in_utc(case):
    counts = Counts(case[0], {})
    seen: list[str] = []
    counts.unread = lambda page, line, why: seen.append(why)  # type: ignore[method-assign]
    counts.strips("gaps.html", case[1]["gaps.html"])
    assert not any("strip of counts" in why for why in seen)


def test_the_quiet_stretches_beside_a_quote_follow_the_cases_own_setting(reader):
    asked: list[int] = []
    counts = SimpleNamespace(stretches=lambda hours=72: asked.append(hours) or [])
    quotes = SimpleNamespace(counts=counts, said=SimpleNamespace(settings={"gap_hours": 24}))
    row = [SimpleNamespace(utc=None)]
    assert CaseQuotes._quiet(quotes, SimpleNamespace(row=row), "", 0, 0) == []  # type: ignore[arg-type]
    assert asked == [24]


def test_a_case_with_one_record_has_no_other_to_link(reader):
    page = "<a href='/evidence?id=msg%3A1'>x</a>"
    words = SimpleNamespace(records=["msg:1"])
    assert pw.other_link(page, "", words, random.Random(1)) is None  # type: ignore[arg-type]  # noqa: S311


def _lead(reader: PageReader, params: dict, note: str, rid: str) -> bool:
    claim = SimpleNamespace(assumptions=[SimpleNamespace(params=params)])
    kind, m = next((k, x) for k, p in _NOTES.items() if (x := p.match(note)))
    return _note_holds(reader, claim, rid, "record", kind, m)  # type: ignore[arg-type]


def test_a_record_on_a_named_app_is_not_elsewhere(reader):
    f = next(f for f in reader.facts.recs.values() if f.kind == "message" and f.utc)
    day = {"raw": "that day", "tz": "UTC"}
    day |= {
        "start_utc": f"{f.utc - timedelta(hours=1)}",
        "end_utc": f"{f.utc + timedelta(hours=1)}",
    }
    for apps, right in ((["Signalgram"], True), ([f.app], False), ([f.app.upper()], False)):
        note = f"A {f.app} message between the same people inside that day, outside {apps[0]}."
        assert _lead(reader, {"channels": apps, "window": day}, note, f.id) is right


def test_the_same_words_are_in_the_quotes_own_conversation(reader):
    counts = reader.quotes.counts
    long = [r for r in counts.messages if len(r.text.split()) > 5]
    quote = next(r for r in long if len(counts.holding(r.text)) == 1)
    words = {w.strip(".,?!").casefold() for w in quote.text.split() if len(w) > 2}
    other = next(
        (r, w)
        for r in counts.messages
        for w in words
        if r.thread != quote.thread and re.search(rf"\b{re.escape(w)}\b", r.text)
    )
    note = "Uses “{}” in the same conversation.".format
    params = {"quoted_text": quote.text}
    assert not _lead(reader, params, note(other[1]), other[0].id)
    own = quote.text.split()[0].strip(".,?!")
    assert not _lead(reader, params, note(own), quote.id)  # the quoted message itself


def test_a_name_that_shares_a_word_is_not_said_to_share_none(reader, monkeypatch):
    a = next(a for a, x in reader.facts.accounts.items() if x[2])
    _app, _ident, name = reader.facts.accounts[a][:3]
    who = reader.facts.account(a)
    monkeypatch.setattr("eval.fidelity.read_leads._who", lambda *_: True)
    monkeypatch.setattr("eval.fidelity.read_leads._account_like", lambda *_: [a])
    source = a.split(":")[1]
    for person, right in (("Zed Quill", True), (f"Zed {name.split()[0].upper()}", False)):
        m = _NOTES["no part"].fullmatch(
            f"{source} account name for {who} shares no part of {person}."
        )
        assert m is not None
        claim = SimpleNamespace(assumptions=[])
        assert _note_holds(reader, claim, a, "account name", "no part", m) is right  # type: ignore[arg-type]


def test_a_number_is_no_part_of_a_name():
    assert not _name_words("DFIR Part 2") & _name_words("SUBJECT-2")
    assert _name_words("Alice O'Neil") & _name_words("O\u2019NEIL, Pat")


@pytest.mark.parametrize(
    ("sentence", "status", "said"),
    [
        (
            "On March 1, 2026, PETROV then told REYES {q}.",
            "Not at the stated time",
            "is 16 days 16 h after it",
        ),
        (
            "On March 1, 2026, before he drove home, PETROV told REYES {q}.",
            "Order or distance stated",
            'uses the word "before" with the date, so Mabillon cannot tell whether the date is the'
            " message's own. The record is 16 days 16 h after it",
        ),
        (
            "On March 1, 2026, two weeks later PETROV told REYES {q}.",
            "Order or distance stated",
            "after the stated time by a distance Mabillon does not read; the record is 16 days",
        ),
        (
            "Two days after March 16, 2026, PETROV told REYES {q}.",
            "Distance not read",
            "gives a distance from the stated time that Mabillon does not read; the record is"
            " within the stated time",
        ),
        (
            "At 2:40 p.m. on March 18, 2026, PETROV left; after that PETROV told REYES {q}.",
            "Order or distance stated",
            "after the stated time, and the record is 2 h 59 min after it",
        ),
        (
            "At 2:40 p.m. on March 18, 2026, then, before he left, PETROV told REYES {q}.",
            "Order or distance stated",
            "both before and after the stated time, so Mabillon reads no order; the record is 2 h",
        ),
        (
            "On March 18, 2026, two days later, before he left, PETROV told REYES {q}.",
            "Distance not read",
            "is within the stated time (\ufdd6msg:item1:Chats!1028\ufdd7). The sentence also gives"
            " a distance Mabillon does not read.",
        ),
        (
            "At 2:40 p.m. on March 18, 2026, before he drove home, PETROV told REYES {q}.",
            "Order or distance stated",
            'uses the word "before" with the time, so Mabillon cannot tell whether the time is',
        ),
        (
            'PETROV wrote "see you after work" on March 1, 2026 and told REYES {q}.',
            "Not at the stated time",
            "is 16 days 16 h after it",
        ),
        (
            "On March 18, 2026, the man who had met PETROV two weeks earlier told REYES {q}.",
            "Time words not read",
            'also says "two weeks"',
        ),
        (
            "The phone holds no message {q} before March 18, 2026.",
            "Absence not checked",
            "speaks of records that are absent",
        ),
        (
            "No message was sent to REYES saying {q} on March 18, 2026.",
            "Absence not checked",
            "speaks of records that are absent",
        ),
        (
            "PETROV had no answer to his calls and told REYES {q} on March 1, 2026.",
            "Negation not read",
            'the word "no"',
        ),
        (
            "On March 18, 2026, PETROV told REYES {q}, and no other message was sent.",
            "At the stated time",
            "Records the sentence names are at the stated time (within 5 min).",
        ),
        (
            "On March 1, 2026, PETROV met the man who two weeks later sent {q}.",
            "Time words not read",
            'also says "two weeks"',
        ),
        (
            "On March 18, 2026 at 5:40 p.m., after that call PETROV told REYES {q}.",
            "At the stated time",
            "Records the sentence names are at the stated time (within 5 min).",
        ),
        (
            "PETROV wrote {q} and then, on March 1, 2026, met REYES.",
            "Order differs",
            "before the stated time; the record is 16 days 16 h after it",
        ),
        (
            "On March 1, 2026, PETROV did not say who the money was for when he texted REYES {q}.",
            "Negation not read",
            'uses the word "not", and Mabillon does not read what it denies, so the message',
        ),
        (
            "On March 18, 2026, no message was sent after lunch saying {q}.",
            "Negation not read",
            "The record is within the stated time",
        ),
        (
            "On March 1, 2026, the message {q} was never sent.",
            "Negation not read",
            'the word "never"',
        ),
        (
            "On March 1, 2026, there is no record that PETROV texted {q}.",
            "Absence not checked",
            "speaks of records that are absent",
        ),
        (
            "PETROV was arrested on March 1, 2026, and the same month he told REYES {q}.",
            "Order or distance stated",
            "gives a distance from the stated time that Mabillon does not read; the record is 16",
        ),
        (
            "On March 1, 2026, PETROV was away, and later that month he told REYES {q}.",
            "Order or distance stated",
            "after the stated time by a distance Mabillon does not read; the record is 16 days",
        ),
        (
            "On March 1, 2026, PETROV was away, and later that day he told REYES {q}.",
            "Not at the stated time",
            "is 16 days 16 h after it",
        ),
        (
            "Following March 20, 2026, PETROV told REYES {q}.",
            "Order differs",
            "after the stated time; the record is 1 day 6 h before it",
        ),
        (
            "REYES was arrested on March 18, 2026, and the next day PETROV told him {q}.",
            "Time words not read",
            'also says "next day", and Mabillon does not read what time that gives, so the message',
        ),
        (
            "On March 18, 2026, PETROV told REYES {q} two days later.",
            "Time words not read",
            "The record is within the stated time",
        ),
        (
            "In the evening hours of March 18, 2026, PETROV told REYES {q} (in English: tomorrow).",
            "At the stated time",
            "are at the stated time",
        ),
        (
            "On March 18, 2026, the phone holds no messages except {q}.",
            "Negation not read",
            'the word "no"',
        ),
        (  # the stops of "p.m." end no sentence
            "PETROV told REYES {q} at 3:40 p.m. on March 18, 2026, so that they would not see it.",
            "Negation not read",
            'the word "not"',
        ),
        (
            "On March 1, 2026, PETROV wrote {q}, but the phone does not hold it.",
            "Negation not read",
            'the word "not"',
        ),
        (
            "After a meeting at 3:40 p.m. on March 18, 2026, PETROV wrote {q}.",
            "Order or distance stated",
            'uses the word "After" with the time',
        ),
    ],
)
def test_an_order_word_is_read_as_the_timeline_reads_it(case, tmp_path, sentence, status, said):
    db = tmp_path / "case01.db"
    shutil.copy(case[0], db)
    c = sqlite3.connect(db)
    (paragraph,) = c.execute(
        "SELECT id FROM govdoc_paragraphs WHERE text LIKE '%Instagram%'"
    ).fetchone()
    text = sentence.format(q='"got the money, come get it"')
    c.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = ?", (text, paragraph))
    c.commit()
    c.close()
    r = tc.page_reader(db, ZONES)
    assert r is not None
    (row,) = [x for x in r.timeline.rows if x.said.paragraph == paragraph]
    assert (row.status, said in row.summary) == (status, True), row.summary


def test_words_about_time_are_shown_as_the_document_has_them():
    """Never two words with the record or a stated time taken out from between them."""
    assert time_said("On |||, PETROV called ", " days later") == "days"
    assert time_said("The ||| weekend he called ", "") == "weekend"
    assert time_said("He was held 17 nights, and ", "") == "17 nights"


TWICE = {  # what a record writes twice -> the start of its line in the report
    "two senders": "name{s0}, or may name, two different senders",
    "two texts": "{have} two different texts",
    "two times": "{be} written twice in one record",
    "a further direction not known": "{have} another field written twice",
    "two callers": "{have}, or may have, more than one caller or more than one callee",
    "two lengths": "{have} two different lengths",
}


@pytest.mark.parametrize("n", [1, 2])
@pytest.mark.parametrize("name", TWICE)
def test_the_line_on_a_field_written_twice_is_the_imports_word_for_word(tmp_path, name, n):
    """One package per line, imported; the line its report draws against the tracer's own."""
    path = tmp_path / "p.ufdr"
    if name in ("two callers", "two lengths"):
        calls = [model("Call", *CALL, *CALLS[name][0], id=f"k{k}") for k in range(n)]
        write_package(path, report_xml({"Call": calls}))
    else:
        _package(path, {str(k): MESSAGES[name][0] for k in range(n)})
    conn, payload = _import(path)
    (said,) = coverage.summaries(conn)
    # not the reader's own notice, which the headline counts apart
    drawn = [coverage.render(x, str, str) for x in said.attention if x.code != "format_unverified"]
    assert drawn == lines(payload)
    assert sum(x.startswith("In ") and fill(TWICE[name], n) in x for x in drawn) == 1
    for note in (x for x in drawn if x.startswith(("Messages that name", "Calls that name"))):
        assert sum(note.startswith(start) for start in _IMPORT_NOTES.values()) == 1


def test_a_second_column_not_read_has_the_imports_line_and_a_compared_one_has_none(tmp_path):
    """Start Time beside Timestamp is another time and is not read: the report says so. A second
    Date/Time is compared, and a second column of a contact's name is left to the screen."""
    book = Workbook()
    chats, contacts = book.active, book.create_sheet("Contacts")
    chats.title = "Chats"
    chats.append([*XL_HEAD, "Date/Time", "Start Time"])
    chats.append([*XL_ROW, XL_ROW[4], "2026-03-01 02:31:00(UTC+0)"])
    contacts.append(["Name", "Name", "Phone Number"])
    contacts.append(["Sam", "Samuel", "+1 919 555 7001"])
    book.save(tmp_path / "x.xlsx")
    conn = _db()
    CellebriteExcelImporter(source_id="x1").import_source(tmp_path / "x.xlsx", conn)
    (said,) = coverage.summaries(conn)
    drawn = [coverage.render(x, str, str) for x in said.attention if x.code != "format_unverified"]
    assert drawn == lines(_payload(conn))
    assert [x for x in drawn if "column" in x] == [
        "In Chats, column Start Time was not read: another column, Timestamp, holds the same field."
    ]
    assert sum(x.code == "duplicate_column" for x in said.info) == 2


def test_the_second_columns_the_report_lists_are_the_imports():
    assert set(SECOND["fields"]) == coverage._KEY_DUPLICATE_FIELDS


@pytest.mark.parametrize(
    ("said", "n"),
    [
        ("1 message the affidavit quotes holds two different texts", "1"),
        ("2 messages ¶6 and ¶7 quote hold two different texts", "2"),
        ("1 tagged message holds two different texts", "1"),
    ],
)
def test_the_tracer_reads_the_count_of_messages_of_two_texts(said, n):
    from eval.fidelity.check_totals import READ

    m = READ.search(said)
    assert m is not None and m[0] == said and n in m[0]


def _bad_counts(db: Path, page: str) -> list[str]:
    rep = tc.Report()
    tc.page_counts(db, ZONES, {"report.html": page}, rep)
    return [str(f) for f in rep.findings if "a date before 1990" in str(f)]


def test_a_file_not_cleared_and_a_date_not_used_are_read_where_they_are_said(tmp_path):
    db = tmp_path / "case01.db"
    conn = run_pipeline.build_case("case01", db)
    for table, stamp in (("messages", "1970-01-01T00:00:00Z"), ("calls", "2150-01-01T00:00:00Z")):
        conn.execute(
            f"UPDATE {table} SET ts_utc = ? WHERE rowid = (SELECT MAX(rowid) FROM {table}"  # noqa: S608
            " WHERE source_id = 'item1')",
            (stamp,),
        )
    pipeline.run_audit(conn, fake_components(accept=False), claim_ids=["C05"])
    app = App(str(db), expert="Test Expert", port=8765)
    with conn:  # with the case open: opening it wipes
        gone = {"source_id": "gone", "sha256": "0" * 64, "reason": "Wrong file."}
        append(conn, datetime(2026, 12, 30, tzinfo=UTC), "expert:D", "case.remove_file", gone)
    conn.close()
    r = tc.page_reader(db, ZONES)
    for name, path, line, false in (
        ("home.html", "/", "could not finish clearing", "has finished clearing"),
        (
            "report.html",
            "/report/read",
            "1 message and 1 call have a date",
            "2 messages have a date",
        ),
    ):
        page = app.handle(Request("GET", path, {}, dict(HOST))).text
        assert line in page
        faults = _faults(r, name, page)
        assert not [f for f in faults if line in f[1] + f[2]]
        assert _faults(r, name, page.replace(line, false)) - faults
        if name == "report.html":  # and its numbers are counted a second time, from the rows
            assert not _bad_counts(db, page)
            assert _bad_counts(db, page.replace(line, false))
        whole = re.search(rf"<(li|div)\b(?:(?!<li|<div).)*{line}.*?</\1>", page, re.S)
        assert [f for f in _faults(r, name, page.replace(whole[0], "")) if line in f[2]]
