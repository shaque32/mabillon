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

from core import pipeline
from core.db import connect
from eval import run_pipeline
from eval.fidelity import plant_words as pw
from eval.fidelity import trace_citations as tc
from eval.fidelity.case_facts import Fact, Facts
from eval.fidelity.case_timeline import CaseTimeline
from eval.fidelity.claim_state import R0, R1, links
from eval.fidelity.listed_names import ListedNames
from eval.fidelity.page_tree import fold, parse, pattern, text_of
from eval.fidelity.read_leads import _dated
from eval.fidelity.read_report import _limits, _made
from eval.fidelity.read_words import PageReader
from eval.pipeline_fakes import fake_components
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

    pages = {f"{x}.html": get("/" if x == "home" else f"/{x}") for x in tc.SCREENS}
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
    ):
        page = pages[name]
        got = pw.planted(kind, page, pw.visible(page), words, rng)
        if got is not None:
            tried += 1
            # a part the reader cannot read here (a stand-in's) is a fault until it is left out
            assert _faults(reader, name, page) != _faults(reader, name, got[0]), f"{name}: {got[1]}"
    if kind != "link to another record":
        assert tried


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
        ("home.html", "<dl class='record'>"),
        ("home.html", "<ul class='setuplist'>"),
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
    said = links(facts, list(facts.recs), 5).replace(R0, "").replace(R1, "")
    assert said == ("msg:item1:1@; msg:item1:2@; msg:item1:3(1); msg:item1:4(2); and call:item1:1")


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
    f = Fact("msg:p:t/1", "message", "p", "t/1", utc, "2024-01-15T19:13:02Z", raw, "hello")
    assert f.seconds_note == note
