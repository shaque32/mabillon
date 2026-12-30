"""Paired selection audit: a curated report against a larger source of the same phone.

Two synthetic pairs (eval/synthetic/paired.py): case01's own curated item1 report against a
UFDR of item1 that holds planted records, and a small new pair on item2's device. All data is
synthetic. Where a test needs a situation the pairs do not have (an untimed record, a report
record listed twice, a pair that does not line up), it edits its own copy of the case.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from urllib.parse import unquote

import pytest

from core.audit.invariants import check_report_text
from core.db import apply_schema, connect
from core.ingest.cellebrite_excel import CellebriteExcelImporter
from core.ingest.ufdr import UfdrImporter
from core.report.html import render_report
from core.report.paired import SHOW_THREADS, anchor, claim_line, paired_html, tag
from core.review.status import claim_states
from core.selection.audit import selection_audit
from core.selection.paired import Pair, Rec, match, near_claim, paired_check, pairs
from eval import run_pipeline
from eval.synthetic import paired as planted
from eval.synthetic.case01_story import eastern_offset_min
from tests.test_quote_pages import two_lengths
from ui import larger
from ui.app import App, Request
from ui.talk import Files

HOST = {"host": "127.0.0.1:8765"}
NOW = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> dict[str, Path]:
    return planted.write(tmp_path_factory.mktemp("paired"))


@pytest.fixture(scope="module")
def built(files, tmp_path_factory) -> Path:
    """case01 as the eval builds it, plus the UFDR of item1 with the planted records."""
    path = tmp_path_factory.mktemp("case01p") / "case.db"
    conn = run_pipeline.build_case("case01", path)
    UfdrImporter(source_id="item1full", now=NOW).import_source(files["item1-full.ufdr"], conn)
    conn.close()
    return path


@pytest.fixture
def db(built, tmp_path) -> Path:
    copy = tmp_path / "case.db"
    shutil.copy(built, copy)
    return copy


@pytest.fixture
def conn(db) -> sqlite3.Connection:
    c = connect(db)
    yield c
    c.close()


@pytest.fixture
def small(files, tmp_path) -> sqlite3.Connection:
    """The small pair alone: its curated report and its UFDR."""
    c = connect(tmp_path / "small.db")
    apply_schema(c)
    CellebriteExcelImporter(source_id="pair02", now=NOW).import_source(files["pair02.xlsx"], c)
    UfdrImporter(source_id="pair02full", now=NOW).import_source(files["pair02-full.ufdr"], c)
    yield c
    c.close()


def _the_pair(conn: sqlite3.Connection) -> Pair:
    ps, _, _ = pairs(conn)
    assert len(ps) == 1
    return ps[0]


def _full_id(p: Pair, body: str, at: datetime, kind: str = "message") -> str:
    found = [
        r.id
        for r in p.full_records.values()
        if r.kind == kind and r.ts == at and (kind != "message" or r.text == body)
    ]
    assert len(found) == 1, (body, at, found)
    return found[0]


def _report_id(p: Pair, body: str, at: datetime) -> str:
    found = [m.record.id for m in p.matches if m.record.text == body and m.record.ts == at]
    assert len(found) == 1, (body, at)
    return found[0]


# ---------------------------------------------------------------- the synthetic pairs


def test_the_curated_report_is_case01_item1_unchanged(files) -> None:
    case = json.loads(Path("eval/synthetic/case01/case.json").read_text(encoding="utf-8"))
    sha = next(s["sha256"] for s in case["sources"] if s["source_id"] == "item1")
    assert hashlib.sha256(files["item1.xlsx"].read_bytes()).hexdigest() == sha


def test_the_pairs_are_deterministic(files, tmp_path) -> None:
    again = planted.write(tmp_path / "again")
    for name, path in files.items():
        assert path.read_bytes() == again[name].read_bytes(), name


# ---------------------------------------------------------------- every report record


def test_every_report_record_is_matched_ambiguous_or_unmatched(conn) -> None:
    p = _the_pair(conn)
    assert (p.report.id, p.full.id) == ("item1", "item1full")
    assert "Telegram 7001001" in p.basis
    sql = "SELECT COUNT(*) FROM {} WHERE source_id = 'item1'"
    n = {
        k: conn.execute(sql.format(t)).fetchone()[0]
        for k, t in (("message", "messages"), ("call", "calls"), ("contact", "contacts"))
    }
    for kind, total in n.items():
        assert p.total(kind) == total
        assert sum(p.count(kind, s) for s in ("matched", "ambiguous", "unmatched")) == total
    assert {m.record.id for m in p.matches} >= {f"msg:item1:Chats!{i}" for i in (948, 949, 950)}
    odd = {m.record.id: m.state for m in p.matches if m.state != "matched"}
    assert odd == {"msg:item1:Chats!949": "unmatched", "msg:item1:Chats!950": "ambiguous"}
    assert p.listed


def test_planted_records_are_found_as_planted(conn) -> None:
    p = _the_pair(conn)
    for pl in planted.PLANTED:
        fid = _full_id(p, pl.msg.body, pl.msg.at)
        assert p.full_state[fid] == pl.state, (pl.msg.key, pl.why)
    for call, _ in planted.PLANTED_CALLS:
        assert p.full_state[_full_id(p, "", call.at, "call")] == "not_in_report"
    # the report's "fine" could be either "fine": both may be in the report
    pp05 = next(pl for pl in planted.PLANTED if pl.msg.key == "pp05")
    amb = next(m for m in p.matches if m.state == "ambiguous")
    assert _full_id(p, "fine", pp05.msg.at) in amb.candidates and len(amb.candidates) == 2
    # the edited message: the report's copy is not found, the larger source's may be it
    edited = _full_id(p, planted.EDITED[1], datetime(2026, 3, 13, 0, 9, 2, tzinfo=UTC))
    assert p.full_state[edited] == "may_be" and p.may_be_why[edited] == "near_unmatched"
    left = {r.id for r in p.left_out("message")}
    assert left == {
        _full_id(p, pl.msg.body, pl.msg.at) for pl in planted.PLANTED if pl.state == "not_in_report"
    }
    # contacts carry no time, so the planted contact is never counted left out
    kevin = next(
        r.id for r in p.full_records.values() if r.kind == "contact" and r.text == "Kevin S"
    )
    assert p.full_state[kevin] == "not_compared" and p.may_be_why[kevin] == "no_time"
    assert p.left_out("contact") == []
    whole = [t for t in p.missing_threads() if t[4]]
    assert [t[1] for t in whole] == ["Kevin S"]  # the only conversation not in the report at all


def test_omissions_near_each_claim_match_the_planted_key_in_order(conn) -> None:
    p = _the_pair(conn)
    chk = paired_check(conn, claim_states(conn), selection_audit(conn))
    expected: dict[str, list[str]] = {}
    for pl in planted.PLANTED:
        for cid in pl.near:
            expected.setdefault(cid, []).append(_full_id(p, pl.msg.body, pl.msg.at))
    for call, near in planted.PLANTED_CALLS:
        for cid in near:
            expected.setdefault(cid, []).append(_full_id(p, "", call.at, "call"))
    got = {c.claim_id: [n.record.id for n in c.ordered()] for c in chk.claims if c.total}
    assert {k: set(v) for k, v in got.items()} == {k: set(v) for k, v in expected.items()}
    by = {c.claim_id: c for c in chk.claims}
    c05 = by["C05"]
    # the claim's own conversation first, by time distance; then the other thread; calls last
    assert [g.title for g in c05.groups] == ["@northstar", "Ilya", None]
    assert [n.record.text for n in c05.ordered()][:3] == [
        "or sunday works too",
        "call me when ur close",
        "cant tonight, tmrw?",
    ]
    assert [round(n.distance_s) for n in c05.ordered()] == [183, 804, 507, 1104]
    c20 = by["C20"]
    assert [(g.title, g.has_anchor, g.whole) for g in c20.groups] == [
        ("Alex", True, False),
        ("Kevin S", False, True),
    ]
    # claims whose records are on the pair but have nothing near them say so, with no list
    for cid in ("C10", "C11", "C12", "C16"):
        assert by[cid].anchors and not by[cid].total, cid
    assert ("C01", "C01") in chk.no_records


def test_small_pair_lists_by_thread_then_time_distance(small) -> None:
    p = _the_pair(small)
    assert p.basis and p.listed
    by_key = {pl.msg.key: pl for pl in planted.PAIR02_EXTRA}
    q02 = next(m for m in planted.PAIR02_REPORT if m.key == "q02")
    amb = [m for m in p.matches if m.state == "ambiguous"]
    assert [m.record.id for m in amb] == [_report_id(p, "yeah", q02.at)]
    assert p.full_state[_full_id(p, "yeah", by_key["q03"].msg.at)] == "may_be"
    assert sum(1 for m in p.matches if m.state == "unmatched") == 0
    anchor = next(m for m in planted.PAIR02_REPORT if m.key == planted.PAIR02_ANCHOR)
    rid = _report_id(p, anchor.body, anchor.at)
    cn = near_claim(p, "X", "X", [rid], {m.record.id: m for m in p.matches})
    assert cn is not None
    keys = {_full_id(p, pl.msg.body, pl.msg.at): k for k, pl in by_key.items()}
    keys |= {_full_id(p, "", c.at, "call"): c.key for c in planted.PAIR02_EXTRA_CALLS}
    assert tuple(keys[n.record.id] for n in cn.ordered()) == planted.PAIR02_ORDER
    q07 = _full_id(p, "done", by_key["q07"].msg.at)
    assert p.full_state[q07] == "not_in_report"  # counted, but more than an hour away


# ---------------------------------------------------------------- failing closed


def test_two_report_records_that_could_be_one_record_are_both_ambiguous(small) -> None:
    p = _the_pair(small)
    anchor = next(m for m in planted.PAIR02_REPORT if m.key == "q04")
    rid = _report_id(p, anchor.body, anchor.at)
    cols = [r[1] for r in small.execute("PRAGMA table_info(messages)")]
    row = dict(zip(cols, small.execute("SELECT * FROM messages WHERE id = ?", (rid,)).fetchone(),
                   strict=True))  # fmt: skip
    row.update(id=rid + "-copy", locator=row["locator"] + "-copy")
    with small:
        small.execute(
            f"INSERT INTO messages ({','.join(row)}) VALUES ({','.join('?' * len(row))})",  # noqa: S608
            list(row.values()),
        )
    p = _the_pair(small)
    states = {m.record.id: m.state for m in p.matches}
    assert states[rid] == states[rid + "-copy"] == "ambiguous"
    assert p.full_state[_full_id(p, anchor.body, anchor.at)] == "may_be"


def test_an_untimed_report_record_not_found_holds_back_its_app_and_direction(small) -> None:
    p = _the_pair(small)
    q09 = next(m for m in planted.PAIR02_REPORT if m.key == "q09")
    rid = _report_id(p, "ok", q09.at)
    with small:
        small.execute("UPDATE messages SET body = 'okay', ts_utc = NULL WHERE id = ?", (rid,))
    p = _the_pair(small)
    fid = _full_id(p, "ok", q09.at)
    assert p.full_state[fid] == "may_be" and p.may_be_why[fid] == "near_unmatched"
    assert fid not in {r.id for r in p.left_out("message")}


def test_a_pair_that_does_not_line_up_lists_nothing(conn) -> None:
    with conn:  # one report message in ten no longer found in the larger source
        conn.execute(
            "UPDATE messages SET body = body || ' (x)' WHERE source_id = 'item1'"
            " AND CAST(substr(locator, 7) AS INTEGER) % 10 = 0"
        )
    p = _the_pair(conn)
    assert not p.listed and "may not be the same phone" in (p.not_listed_why or "")
    assert p.left_out("message") == [] and p.missing_threads() == []
    chk = paired_check(conn, claim_states(conn), selection_audit(conn))
    assert all(c.total == 0 for c in chk.claims)
    html = paired_html(chk)
    assert "nothing is listed for this pair" in html and "data-rec=" not in html


def test_no_shared_account_means_no_pair(small) -> None:
    with small:
        small.execute("UPDATE accounts SET device_id = NULL WHERE source_id = 'pair02full'")
    ps, unpaired, larger = pairs(small)
    assert ps == [] and [s.id for s in unpaired] == ["pair02"] and len(larger) == 1
    html = paired_html(paired_check(small, [], selection_audit(small)))
    assert "is not compared" in html


def test_a_case_with_only_curated_reports_says_what_is_missing(tmp_path) -> None:
    c = run_pipeline.build_case("case01", tmp_path / "plain.db")
    try:
        chk = paired_check(c, claim_states(c), selection_audit(c))
        assert chk.pairs == () and len(chk.unpaired) == 2
        assert "no larger source" in paired_html(chk)
    finally:
        c.close()


# ---------------------------------------------------------------- never a verdict


def test_the_check_reads_only_and_never_changes_a_verdict(db, conn) -> None:
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    conn.execute("PRAGMA query_only = ON")
    states = claim_states(conn)
    verdicts = [(s.claim.id, s.decision) for s in states]
    paired_check(conn, states, selection_audit(conn))
    render_report(conn)
    assert [(s.claim.id, s.decision) for s in claim_states(conn)] == verdicts
    conn.execute("PRAGMA query_only = OFF")
    conn.close()
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


# ---------------------------------------------------------------- screen and report agree

_ATTRS = re.compile(r"data-(pair|claim|rec|odd)='([^']*)'")
_NEAR = re.compile(r"<details id='paired-1-(\w+)'><summary>(.*?)</summary>(.*?)</details>", re.S)


def _printed(report: str) -> tuple[dict[str, set[str]], list[str]]:
    """What the report's part on the larger source lists: the records near each claim, and the
    report's own records that were not found once. Each by its tag."""
    start = report.index("<h3 id='paired-audit'>")
    end = report.index("<h3 id='full-extraction-request'>", start)
    near: dict[str, set[str]] = {}
    odd, claim = [], ""
    for kind, value in _ATTRS.findall(report[start:end]):
        if kind == "claim":
            near[claim := value] = set()
        elif kind == "rec":
            near[claim].add(value)
        elif kind == "odd":
            odd.append(value)
    return near, odd


def _screen(db: Path) -> str:
    page = App(db, expert="Test Expert", port=8765).handle(
        Request("GET", "/selection", {}, dict(HOST))
    )
    assert page.status == 200
    return page.text


def test_screen_and_report_list_the_same_records(db, conn) -> None:
    report = render_report(conn)
    check_report_text(report)
    near, odd = _printed(report)
    page = _screen(db)
    check_report_text(page)
    assert "<h2 id='paired-audit'>Left out of" in page  # where the report's own links lead
    # the same records under each claim: a message by the link beside it, a call by its words
    listed = 0
    for claim, title, body in _NEAR.findall(page):
        linked = {tag(unquote(i)) for i in re.findall(r"/selection/context\?id=([^']+)'", body)}
        calls = body.count("Phone call to ")
        assert linked <= near[claim] and len(linked) + calls == len(near[claim]), claim
        assert title == f"Near {claim}: {len(near[claim])} records"
        listed += len(near[claim])
    assert listed == sum(map(len, near.values())) == 10  # C05 and C06: 4 each; C20: 2
    # every claim the report names has its anchor here, the ones with nothing near them too
    assert list(near) == ["C05", "C06", "C10", "C11", "C12", "C13", "C16", "C20"]
    assert all(f"id='{anchor(claim)}'" in page for claim in near)
    # and the report's records that were not found once are in the last fold, word for word
    p = _the_pair(conn)
    assert odd == [tag(m.record.id) for m in p.matches if m.state != "matched"]
    fold = page.split("<summary>For the record</summary>", 1)[1]
    assert '“<span class="q">friday hard. saturday</span>”: not found.</li>' in fold
    assert '“<span class="q">fine</span>”: found 2 times, or another record' in fold


def test_the_screen_counts_what_only_the_larger_source_holds(db, conn) -> None:
    p, page = _the_pair(conn), _screen(db)
    msgs, calls = (len(p.left_out(kind)) for kind in ("message", "call"))
    assert (msgs, calls, len(p.missing_threads())) == (6, 1, 5)
    assert (
        '<span class="q">item1-full.ufdr</span> is a larger file of the same phone. It holds '
        '6 messages in 5 conversations and 1 call that <span class="q">item1.xlsx</span> does '
        'not. One of the conversations is not in <span class="q">item1.xlsx</span> at all.'
    ) in page
    assert "Nothing near <a id='paired-1-C10' href='/claim?id=C10'>C10</a>" in page
    # its limits in view: what near means, what was not compared, what was never tried
    view = page.split("<div class='pl-end'>", 1)[0]
    assert "Near a claim means within an hour of a record it quotes or rests on." in view
    assert 'no larger file of the phone in <span class="q">item2.xlsx</span>, so that' in view
    assert "not yet checked on real Cellebrite or AXIOM exports: synthetic data only." in view
    # how they were compared, with every count of the check, in the last fold
    fold = page.split("<summary>For the record</summary>", 1)[1]
    for kind, label in (("message", "Messages"), ("call", "Calls"), ("contact", "Contacts")):
        cells = [p.total(kind), *(p.count(kind, s) for s in ("matched", "ambiguous", "unmatched"))]
        cells.append(p.full_count(kind, "not_in_report"))
        row = "".join(f"<td>{n:,}</td>" for n in cells)
        assert f"<tr><td>{label}</td>{row}</tr>" in fold, kind
    may = list(p.full_state.values()).count("may_be")
    assert f"Not counted as left out: {may} records may be in the report in another form" in fold
    # each record near a claim with what its file holds for it, a call among them
    assert "Chat[7]/Messages[12]" in fold and "2026-03-13T00:06:30.000+00:00" in fold
    assert "<p>1 call among them, from the call log:</p>" in fold and "Call[10]" in fold


def test_a_call_that_writes_two_lengths_is_called_that_on_the_screen(db, conn) -> None:
    """Near a claim, and in the list of the report's records not found just once."""

    def screen() -> str:
        return " ".join(unescape(re.sub(r"<[^>]+>", " ", _screen(db))).split())

    planted_call = _full_id(_the_pair(conn), "", planted.PLANTED_CALLS[0][0].at, "call")
    said = "Phone call to Ilya , {}"
    assert said.format("45 s") in screen()
    with conn:
        two_lengths(conn, planted_call)
    assert said.format("two different lengths") in screen()
    with conn:
        conn.execute("UPDATE calls SET ts_utc = NULL, duration_s = NULL WHERE source_id = 'item1'")
    given = "call, length not given:"
    twice = "call, two different lengths:"
    odd = screen().split("or found more than once:", 1)[1]
    assert given in odd and twice not in odd
    with conn:
        untimed = conn.execute("SELECT id FROM calls WHERE ts_utc IS NULL").fetchall()
        two_lengths(conn, *(call for (call,) in untimed))
    odd = screen().split("or found more than once:", 1)[1]
    assert twice in odd and given not in odd


def test_records_near_a_claim_stand_in_time_order_each_with_how_far_it_is(db) -> None:
    near = {claim: body for claim, _, body in _NEAR.findall(_screen(db))}
    said = unescape(re.sub(r"<[^>]+>", " ", near["C05"]))
    words = ("or sunday works too", "call me when ur close", "cant tonight, tmrw?", "to  Ilya")
    assert sorted(words, key=said.index) == list(words)  # its own conversation first, calls last
    for far in ("3 min after", "13 min after", "8 min before", "18 min after"):
        assert far in said
    assert "the claim's own conversation" in said
    assert "at all" in unescape(near["C20"])  # with Kevin S, not in the report


def test_a_pair_that_lists_nothing_says_why_on_the_screen(db, conn) -> None:
    with conn:
        conn.execute("UPDATE sources SET extracted_at_utc = NULL WHERE id = 'item1'")
    page = _screen(db)
    assert "The report's extraction time is not known" in unescape(page)
    assert "does not.</p>" not in page.split("id='paired-audit'", 1)[1].split("<h2", 1)[0]
    # nothing is listed, and nothing reads as if the larger file held nothing near a claim
    assert not _NEAR.findall(page) and "Nothing near" not in page
    assert "Claims that use records of these two files: <a id='paired-1-C05'" in page
    fold = page.split("<summary>For the record</summary>", 1)[1]
    assert "<td>not listed</td>" in fold and "Not counted as left out" not in fold


def test_more_records_than_the_report_lists_are_counted_not_listed(db, monkeypatch) -> None:
    monkeypatch.setattr(larger, "SHOW", 3)
    near = {claim: body for claim, _, body in _NEAR.findall(_screen(db))}
    assert near["C05"].count("<tr><td class='t'>") == 3  # the nearest, as the report picks them
    assert "Phone call to" not in near["C05"]
    assert "<p>1 more is not listed.</p>" in near["C05"] and "not listed" not in near["C20"]


def test_a_quote_in_both_files_is_drawn_once_from_the_larger_one(db, conn) -> None:
    unit = next(u for u in selection_audit(conn).units if u.label == "¶15")
    page = App(db, expert="Test Expert", port=8765).handle(
        Request(
            "GET",
            "/selection/context",
            {"id": "msg:item1:Chats!670", "from": f"sel-{unit.id}"},
            dict(HOST),
        )
    )
    assert page.status == 200
    view, fold = page.text.split("<summary>For the record</summary>", 1)
    # the message the report leaves out stands among them, and the count takes it in
    assert "6 messages sent around this quote are not quoted in the document." in view
    assert view.count("<section class='pl-card'") == 1 and "which entrance" in view
    plain = " ".join(unescape(re.sub(r"<[^>]+>", "", view)).split())
    assert "SMS with Alex, on Apple iPhone 13 in item1-full.ufdr, New York time" in plain
    # the report's copy of the quoted message keeps its own row and printed time
    said = " ".join(unescape(re.sub(r"<[^>]+>", " ", fold)).split())
    assert "The same message is also in item1.xlsx :" in said and "4:42:09 PM(UTC+0)" in said
    assert (
        "A message in two files is read as one when its words are the same and its times are at "
        "most 2 minutes apart, unless the app or the people differ." in said
    )


def test_the_screen_of_a_pair_no_claim_rests_on_and_no_document_quotes(small, tmp_path) -> None:
    page = _screen(tmp_path / "small.db")
    assert "The case holds no government document yet." in page
    assert "<h2 id='paired-audit'>Left out of" in page
    assert "<p>No claim uses a record of these two files.</p>" in page
    assert "Near a claim means" not in page


def test_the_screen_says_why_no_report_was_compared(db, conn) -> None:
    states, audit = claim_states(conn), selection_audit(conn)
    files = Files(conn)
    chk = paired_check(conn, states, audit)
    none = replace(chk, pairs=(), claims=(), unpaired=(chk.pairs[0].report, *chk.unpaired))
    assert larger.section(files, none) == ""  # nothing in view: there is nothing to compare
    assert "No larger file in the case lists an account of the phone in" in larger.record(
        files, none
    )
    assert "holds no larger file, a UFDR or a full extraction, to compare" in larger.record(
        files, replace(none, larger=())
    )
    assert "No phone file in the case is marked as a curated report" in larger.record(
        files, replace(none, unpaired=())
    )


def test_claim_page_says_what_the_larger_source_holds_near_it(db, conn) -> None:
    chk = paired_check(conn, claim_states(conn), selection_audit(conn))
    assert "holds 4 records within an hour" in claim_line(chk, "C05", "/x")
    assert "holds nothing within an hour" in claim_line(chk, "C10", "/x")
    assert claim_line(chk, "C01", "/x") == ""
    page = App(db, expert="Test Expert", port=8765).handle(
        Request("GET", "/claim", {"id": "C05"}, dict(HOST))
    )
    assert page.status == 200
    assert "Curated report check:" in page.text and "/selection#paired-1-C05" in page.text


def test_times_show_on_the_phone_clock(conn) -> None:
    html = paired_html(paired_check(conn, claim_states(conn), selection_audit(conn)))
    pp01 = next(pl for pl in planted.PLANTED if pl.msg.key == "pp01")
    assert eastern_offset_min(pp01.msg.at) == -240
    assert "2026-03-12 20:06:30 EDT" in html


# ---------------------------------------------------------------- review findings (#78)


def test_records_after_the_reports_extraction_are_never_counted_left_out(conn) -> None:
    with conn:  # the report was made before ¶15's day; the larger source later
        conn.execute(
            "UPDATE sources SET extracted_at_utc = '2026-03-20T00:00:00Z' WHERE id = 'item1'"
        )
    p = _the_pair(conn)
    late = {pl.msg.key: pl for pl in planted.PLANTED}
    for key in ("pp06", "pp07"):  # 2026-03-25
        fid = _full_id(p, late[key].msg.body, late[key].msg.at)
        assert p.full_state[fid] == "not_compared" and p.may_be_why[fid] == "after_report"
    pp01 = _full_id(p, late["pp01"].msg.body, late["pp01"].msg.at)
    assert p.full_state[pp01] == "not_in_report"  # 2026-03-12, before it
    chk = paired_check(conn, claim_states(conn), selection_audit(conn))
    by = {c.claim_id: c for c in chk.claims}
    assert by["C20"].total == 0 and by["C05"].total == 4
    assert "dated after the report's extraction" in paired_html(chk)


def test_a_report_with_no_extraction_time_lists_nothing(conn) -> None:
    with conn:
        conn.execute("UPDATE sources SET extracted_at_utc = NULL WHERE id = 'item1'")
    p = _the_pair(conn)
    assert not p.listed and "extraction time is not known" in (p.not_listed_why or "")
    assert p.left_out("message") == []


def test_a_shared_account_on_another_device_model_is_not_a_pair(conn) -> None:
    with conn:  # the same accounts signed in on another phone
        conn.execute("UPDATE devices SET model = 'Apple iPad Air' WHERE source_id = 'item1full'")
    ps, unpaired, _ = pairs(conn)
    assert ps == [] and "item1" in [s.id for s in unpaired]
    assert "states the same device model" in paired_html(
        paired_check(conn, claim_states(conn), selection_audit(conn))
    )


def test_claim_line_names_a_pair_that_lists_nothing_beside_one_that_does(conn) -> None:
    chk = paired_check(conn, claim_states(conn), selection_audit(conn))
    c10 = next(c for c in chk.claims if c.claim_id == "C10")
    other = replace(
        c10.pair, listed=False, not_listed_why="x", full=replace(c10.pair.full, file_name="b.ufdr")
    )
    line = claim_line(replace(chk, claims=(c10, replace(c10, pair=other))), "C10", "/x")
    assert "holds nothing within an hour" in line
    assert 'nothing is listed for <span class="q">b.ufdr</span>' in line


def test_claim_ids_are_escaped_in_the_list_anchor(conn) -> None:
    chk = paired_check(conn, claim_states(conn), selection_audit(conn))
    c05 = next(c for c in chk.claims if c.claim_id == "C05")
    odd = replace(c05, claim_id="C'5\" onclick=x", claim_name="C'5")
    html = paired_html(replace(chk, claims=(odd,)))
    assert "id='paired-1-C&#x27;5&quot; onclick=x'" in html and "onclick=x'" not in html.replace(
        "&quot; onclick=x'", ""
    )


def test_a_removed_claim_page_has_no_link_to_a_missing_list(db, conn) -> None:
    with conn:
        conn.execute("UPDATE claims SET status = 'removed' WHERE id = 'C05'")
    page = App(db, expert="Test Expert", port=8765).handle(
        Request("GET", "/claim", {"id": "C05"}, dict(HOST))
    )
    assert page.status == 200 and "Curated report check:" not in page.text


# ---------------------------------------------------------------- Codex review of db8c30e


def _contact(rid: str, name: str, ident: str) -> Rec:
    return Rec(rid, "contact", "s", rid, "", "unknown", None, None, name, ident)


def test_a_reformatted_contact_is_never_counted_left_out() -> None:
    report = [_contact("r1", "Kevin S", "+1 212 555 0162")]
    full = [_contact("f1", "Kevin S", "+12125550162"), _contact("f2", "Ann", "+12125550100")]
    matches, state, why = match(report, full)
    assert [m.state for m in matches] == ["unmatched"]
    assert state == {"f1": "may_be", "f2": "may_be"} and why["f1"] == "near_unmatched"


def test_contacts_are_counted_when_every_report_contact_is_found() -> None:
    report = [_contact("r1", "Kevin S", "+12125550162")]
    full = [_contact("f1", "Kevin S", "+12125550162"), _contact("f2", "Ann", "+12125550100")]
    _, state, _ = match(report, full)
    assert state == {"f1": "in_report", "f2": "not_in_report"}


def test_a_message_not_compared_does_not_make_a_conversation_partly_reported(small) -> None:
    p = _the_pair(small)
    tid = next(r.thread_id for r in p.full_records.values() if r.text == "running late")
    later = next(r.id for r in p.full_records.values() if r.thread_id == tid and r.text == "ok")
    state = dict(p.full_state)
    for rid, r in p.full_records.items():
        if r.thread_id == tid:
            state[rid] = "not_in_report"
    state[later] = "not_compared"
    assert tid in replace(p, full_state=state).whole_threads


def test_the_conversation_list_is_capped(small) -> None:
    p = _the_pair(small)
    base = next(r for r in p.full_records.values() if r.text == "running late")
    extra = {
        f"x{i}": replace(base, id=f"x{i}", thread_id=f"tx{i}", thread_title=f"T{i}")
        for i in range(SHOW_THREADS + 7)
    }
    big = replace(
        p,
        full_records={**p.full_records, **extra},
        full_state={**p.full_state, **dict.fromkeys(extra, "not_in_report")},
    )
    chk = paired_check(small, claim_states(small), selection_audit(small))
    html = paired_html(replace(chk, pairs=(big,), claims=()))
    assert (
        html.count("<td>Not in the report at all</td>")
        + html.count("<td>Partly in the report</td>")
        == SHOW_THREADS
    )
    assert "more conversations not shown" in html


def test_source_text_in_ids_and_locators_is_not_read_as_baker_words(conn) -> None:
    chk = paired_check(conn, claim_states(conn), selection_audit(conn))
    p = chk.pairs[0]
    m = next(m for m in p.matches if m.state != "matched")
    odd = replace(m, record=replace(m.record, id="msg:item1:Deleted Messages!1",
                                    locator="Deleted Messages!1"))  # fmt: skip
    rest = tuple(x for x in p.matches if x is not m)
    html = paired_html(replace(chk, pairs=(replace(p, matches=(odd, *rest)),)))
    assert "Deleted Messages!1" in html
    check_report_text(html)


def test_each_pair_has_its_own_claim_anchor_and_the_claim_line_links_to_the_records(conn) -> None:
    chk = paired_check(conn, claim_states(conn), selection_audit(conn))
    c05 = next(c for c in chk.claims if c.claim_id == "C05")
    first = replace(c05.pair, full=replace(c05.pair.full, id="other", file_name="b.ufdr"))
    empty = replace(c05, pair=first, groups=())
    two = replace(chk, pairs=(first, c05.pair), claims=(empty, c05))
    html = paired_html(two)
    assert f"id='{anchor('C05')}'" in html and f"id='{anchor('C05', 1)}'" in html
    assert anchor("C05") != anchor("C05", 1)
    assert f"/selection#{anchor('C05', 1)}" in claim_line(two, "C05", "/selection")


# ---------------------------------------------------------------- Codex review of 3643945


def test_claim_anchors_never_collide_across_claims_and_pairs() -> None:
    assert anchor("foo-2", 0) != anchor("foo", 1)
    ids = {anchor(c, i) for c in ("foo", "foo-2", "2-foo", "1-foo") for i in range(3)}
    assert len(ids) == 12


def test_source_app_names_are_cited_not_read_as_baker_words(small) -> None:
    chk = paired_check(small, claim_states(small), selection_audit(small))
    p = chk.pairs[0]
    recs = {k: replace(r, app="Deleted Chats") for k, r in p.full_records.items()}
    html = paired_html(replace(chk, pairs=(replace(p, full_records=recs),), claims=()))
    assert "Deleted Chats" in html
    check_report_text(html)
