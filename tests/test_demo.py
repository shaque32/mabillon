"""The demo case (eval/demo.py, `baker demo`): synthetic case01, built in seconds through the
product's own code, scripted labels said plainly on every page, verdicts that match the signed
answer key once the person giving the demo does the one step left open, and a reset that never
touches anything but a demo case."""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
from collections import Counter
from pathlib import Path

import pytest

from core import pipeline
from core.audit import challenge
from core.casework import cases
from core.contracts import EvidenceStatus, Stance, Verdict
from core.db import connect
from core.report.html import render_report
from core.review import actions, audit_log
from core.review.redecide import redecide
from eval import demo
from ui.app import App, Request

PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}
EXPERT = "expert:Test Expert"


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    return root


@pytest.fixture
def root(built, tmp_path) -> Path:
    """A private copy of the built demo, so each test may change it."""
    out = tmp_path / "demo"
    shutil.copytree(built, out)
    return out


def _case(root: Path) -> cases.Case:
    (case,) = cases.list_cases(demo.cases_dir(root))
    return case


def _verdicts(conn: sqlite3.Connection) -> dict[str, str]:
    run = pipeline.last_run(conn)
    return dict(
        conn.execute(
            "SELECT claim_id, verdict FROM verdicts WHERE pipeline_run_id = ?", (run["run_id"],)
        )
    )


def _claim_ids() -> list[str]:
    extra = [*demo.load_demo_claims(), *demo.load_agent_claims()]
    return [*demo.load_gold(), *(d["claim_id"] for d in extra)]


def test_demo_matches_the_answer_key_except_the_claim_left_for_the_demo(root):
    gold = {g.claim_id: g.gold_verdict.value for g in demo.load_gold().values()}
    conn = connect(_case(root).db)
    got = _verdicts(conn)
    extra = {d["claim_id"] for d in [*demo.load_demo_claims(), *demo.load_agent_claims()]}
    assert set(got) == set(gold) | extra and not extra & set(gold)
    # The agent's demo claims: D02's accepted proposal ends supported, D03's waits untested.
    assert (got["D02"], got["D03"]) == ("supported", "unproven")
    for claim_id in extra:
        del got[claim_id]
    for claim_id in demo.LEFT_OPEN:  # rules 0.8.0: it waits for you to accept its record
        assert got[claim_id] == "unproven"
        reasons = conn.execute(
            "SELECT reasons_json FROM verdicts WHERE claim_id = ? AND pipeline_run_id = ?",
            (claim_id, pipeline.last_run(conn)["run_id"]),
        ).fetchone()[0]
        assert "Rule 3c''" in reasons, claim_id  # PETROV is named only through the stipulation
    assert {c: v for c, v in got.items() if c not in demo.LEFT_OPEN} == {
        c: v for c, v in gold.items() if c not in demo.LEFT_OPEN
    }


def test_the_live_step_makes_c05_expert_confirmed_only_after_the_expert_accepts(root):
    conn = connect(_case(root).db)
    run = pipeline.last_run(conn)
    before = conn.execute(
        "SELECT verdict, supported_basis FROM verdicts WHERE claim_id = 'C05'"
        " AND pipeline_run_id = ?",
        (run["run_id"],),
    ).fetchone()
    assert tuple(before) == ("unproven", None)  # rule 3c'': checks pass, the expert decides
    items = [
        e
        for e in pipeline.load_evidence(conn, run["manifest"]["C05"]["evidence"])
        if e.stance is Stance.SUPPORTS
    ]
    assert items and all(e.status is EvidenceStatus.OPEN for e in items)
    for e in items:
        actions.decide_evidence(conn, e.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it myself.")
    redecide(conn, EXPERT)
    assert _verdicts(conn)["C05"] == "supported"
    basis = conn.execute(
        "SELECT supported_basis FROM verdicts WHERE claim_id = 'C05' AND pipeline_run_id = ?",
        (pipeline.last_run(conn)["run_id"],),
    ).fetchone()[0]
    assert basis == "confirmed"


def test_the_live_step_shows_the_challenge_steps_find_on_c16(root):
    """The challenge step runs in the demo as in the product: on C16 it finds a message saying
    someone else used the account, marked as its find on the screen and in the report, and left
    open for the person giving the demo. Accepting the doubt leaves C16 unproven."""
    case = _case(root)
    conn = connect(case.db)
    run = pipeline.last_run(conn)
    audit = conn.execute(
        "SELECT config_json FROM pipeline_runs WHERE id = ?", (run["evidence_from_run"],)
    ).fetchone()[0]
    assert json.loads(audit)["challenge"] == challenge.VERSION
    found = challenge.found_items(conn, run)  # the audit's finds, read through the re-run
    items = pipeline.load_evidence(conn, run["manifest"]["C16"]["evidence"])
    doubt = [e for e in items if e.stance is Stance.COMPLICATES]
    assert {e.record_id for e in doubt} == demo.CHALLENGE_DOUBT["C16"]
    assert all(e.status is EvidenceStatus.OPEN for e in doubt)
    assert found and found <= {e.id for e in doubt}
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    page = app.handle(Request("GET", "/claim", {"id": "C16"}, dict(HOST))).body.decode()
    assert page.count(challenge.FOUND_MARK) == len(found)
    report = render_report(conn)
    assert "Found by the challenge step" in report and f"ran ({challenge.VERSION})" in report
    assert _verdicts(conn)["C16"] == "unproven"
    for e in doubt:
        actions.decide_evidence(conn, e.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it myself.")
    redecide(conn, EXPERT)
    assert _verdicts(conn)["C16"] == "unproven"


def test_the_agents_proposal_on_d02_was_accepted_and_reaches_supported(root):
    """D02's first answer writes the phone as an account; code refuses it. The agent's answer,
    told why, passes code's checks; the scripted examiner accepted it, code's contact check
    passed and the expert accepted the record. The screen and the report say the assumption was
    proposed by the agent and accepted by an examiner."""
    from core.audit import testability

    case = _case(root)
    conn = connect(case.db)
    run = pipeline.last_run(conn)
    audit = json.loads(
        conn.execute(
            "SELECT config_json FROM pipeline_runs WHERE id = ?", (run["evidence_from_run"],)
        ).fetchone()[0]
    )
    assert audit["testability"] == testability.VERSION
    repairs = [
        json.loads(p)
        for (p,) in conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq",
            (testability.REPAIR_ACTION,),
        )
    ]
    assert {r["claim_id"] for r in repairs} == {"D02", "D03"}  # the step ran on these only
    assert all(r["check"] == testability.CLAIM_CHECK and r["sheet"] is None for r in repairs)
    d02 = next(r for r in repairs if r["claim_id"] == "D02")
    assert any("matches no account" in why for why in d02["refused_before"])
    assert d02["outcome"] == "proposed" and d02["assumption_ids"] == sorted(
        run["manifest"]["D02"]["assumptions"]
    )
    assert testability.used_repairs(conn, run) == dict.fromkeys(
        d02["assumption_ids"], testability.Used(demo.AGENT_EXAMINER)
    )
    assert _verdicts(conn)["D02"] == "supported"
    mark = "Proposed by agent, accepted by examiner (Demo examiner (scripted from the demo claims))"
    assert mark in render_report(conn)
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    page = app.handle(Request("GET", "/claim", {"id": "D02"}, dict(HOST))).body.decode()
    assert html.escape(mark, quote=True) in page
    assert "<section class='agent'" not in page  # used, so no card


def test_the_presenter_accepts_d03s_proposal_on_its_card_and_the_next_audit_tests_it(root):
    """D03's first answer names a call with no party; code refuses it. The agent's proposal
    waits on D03's page. The presenter accepts it there with a reason, which changes nothing
    until the next audit; that audit tests D03 with it."""
    from core.audit import testability
    from core.review.status import claim_state

    case = _case(root)
    conn = connect(case.db)
    assert _verdicts(conn)["D03"] == "unproven" and claim_state(conn, "D03").untested
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    app.expert = "Test Expert"
    page = app.handle(Request("GET", "/claim", {"id": "D03"}, dict(HOST))).body.decode()
    card = page.split("<section class='agent' id='agent'>", 1)[1].split("</section>", 1)[0]
    assert testability.PROPOSED_MARK in card and "Waiting for you" in card
    assert "A call between" in card and card.count("value='accept'") == 1
    (x,) = [p for c, p in testability.proposals(conn, pipeline.last_run(conn)).items()
            if c == "D03"]  # fmt: skip
    form = {
        "token": app.token,
        "claim": "D03",
        "run": x.run_id,
        "attempt": str(x.attempt),
        "decision": "accept",
        "reason": "The number is the one the claim writes.",
        "next": "/claim?id=D03",
    }
    app.handle(Request("POST", "/testability/decide", {}, dict(HOST), form))
    page = app.handle(Request("GET", "/claim", {"id": "D03"}, dict(HOST))).body.decode()
    assert "Accepted by Test Expert" in page
    assert _verdicts(conn)["D03"] == "unproven"  # nothing changes until the next audit
    pipeline.run_audit(conn, demo._components(conn, demo.load_gold()))
    st = claim_state(conn, "D03")
    # the accepted rows, and the event code adds because no caller row reads "placed a call
    # to" (filler 23, X6 R009)
    ids = [a.id for a in st.assumptions]
    assert not st.untested and set(x.assumption_ids) <= set(ids), (ids, x.assumption_ids)
    assert all(i in x.assumption_ids or i.startswith("asm:D03:event:") for i in ids), ids
    assert "Proposed by agent, accepted by examiner (Test Expert)" in render_report(conn)


def test_scripted_parts_are_named_on_the_screen_and_in_the_report(root):
    case = _case(root)
    conn = connect(case.db)
    run = pipeline.last_run(conn)
    assert run["fake"] and pipeline.scripted_demo(run)
    agent = "The testability agent's answers were scripted from the demo's own claims"
    report = render_report(conn)
    head = "most expert decisions are scripted, not made by a person"
    assert head in report and agent in report
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    page = app.handle(Request("GET", "/claims", {}, dict(HOST))).body.decode()
    assert head in page and agent in page
    # every page of the case says so, not only the review pages (first-time-user review)
    for path in (
        "/",
        "/identities",
        "/exhibits",
        "/selection",
        "/timeline",
        "/gaps",
        "/log",
        "/activity",
        "/setup",
        "/run",
        "/claim/new",
        "/request-letter",
    ):
        body = app.handle(Request("GET", path, {}, dict(HOST))).body.decode()
        assert body.count(head) == 1, path
    reviewers = {r for (r,) in conn.execute("SELECT DISTINCT reviewer FROM evidence_reviews")}
    assert reviewers == {demo.SCRIPTED_EXPERT, demo.AGENT_EXAMINER}
    purposes = dict(conn.execute("SELECT id, model_name FROM model_runs"))
    for mr in (demo.DEMO_RUN, demo.DEMO_FILLER_RUN, demo.DEMO_AGENT_RUN):
        assert mr.id in purposes and "scripted" in purposes[mr.id]
    labels = {r for (r,) in conn.execute("SELECT DISTINCT model_run_id FROM evidence_items")}
    assert labels == {demo.DEMO_RUN.id}


def test_every_claim_page_and_the_report_render(root):
    case = _case(root)
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    for claim_id in _claim_ids():
        resp = app.handle(Request("GET", "/claim", {"id": claim_id}, dict(HOST)))
        assert resp.status == 200, (claim_id, resp.body[:200])
    assert app.handle(Request("GET", "/report", {}, dict(HOST))).status == 200


def test_screen_writes_sources_in_words_and_draws_a_shared_record_once(root):
    """C05's two assumptions cite the same message: the viewer holds one item for each, every
    one in the page with its own conversation, the part it is judged for in full, its source
    line, tier and decision form, and only the first is on display. Sources and the tier read
    as words on the screen; the exported report keeps its ids."""
    case = _case(root)
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    claim = app.handle(Request("GET", "/claim", {"id": "C05"}, dict(HOST))).body.decode()
    items = re.findall(r"<article class='v-item' id='([^']+)' aria-label='Item (\d) of 2'>", claim)
    assert len(items) == 2 and [n for _, n in items] == ["1", "2"]
    # one radio an item, the first checked: the stylesheet shows that item alone
    assert claim.count("<input type='radio' class='vpick ") == 2
    assert claim.count("name='vpick' id='pick-1' checked") == 1
    assert "id='pick-2' checked" not in claim
    assert claim.count("<ol class='msgs'>") == 2  # each item shows its record in its thread
    assert claim.count("<span class='lbl'>Judged for</span>") == 2
    judged = re.findall(r"<span class='lbl'>Judged for</span> <b>(.*?)</b>", claim)
    assert len(set(judged)) == 2  # the same message, judged for two parts, each named in full
    assert (
        claim.count("Accept if this record supports the part above; Dismiss if it does not.") == 2
    )
    assert claim.count("value='accepted'") >= 2  # each item keeps its own decision
    assert claim.count("<span class='badge b-open'>supports</span>") == 2
    assert claim.count("<span class='badge b-todo'>Not reviewed</span>") == 2
    assert claim.count("<span class='badge b-open'>observed</span>") == 2  # each keeps its tier
    selection = app.handle(Request("GET", "/selection", {}, dict(HOST))).body.decode()
    assert "item1 · Chats, row 948" in selection and "Tier: derived" in selection
    assert "item1 Chats!948</span>" not in selection
    overview = app.handle(Request("GET", "/", {}, dict(HOST))).body.decode()
    assert "(dev:item1)" not in overview and "<dd><span class='mono'>item1</span></dd>" in overview
    assert 'Stipulated: <span class="q">Daniel Petrov used Apple iPhone 13 (A2482).' in overview
    files = app.handle(Request("GET", "/setup", {"open": "files"}, dict(HOST))).body.decode()
    assert "Cellebrite Excel export, logical extraction" in files
    assert '<h2><span class="q">item1.xlsx</span></h2>' in files
    report = render_report(connect(case.db))
    assert "tier derived" in report and "Chats!948" in report


def test_plain_locator_reads_a_sheet_row_and_leaves_other_shapes():
    from core.report.selection import plain_locator

    assert plain_locator("item1", "Chats!948") == "item1 · Chats, row 948"
    assert plain_locator("item3", "chat[2]/message[5]") == "item3 · chat[2]/message[5]"


def test_screen_names_a_sender_once_per_side(root):
    """On the Selection screen a conversation names a sender again only when the account on
    that side changes, without the app the header already gives, and the header carries the
    messages' tier. In the claim page's evidence viewer every message carries its sender, its
    direction in words and its time, and the record under review is marked. The exported
    report keeps every line."""
    case = _case(root)
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    selection = app.handle(Request("GET", "/selection", {}, dict(HOST))).body.decode()
    assert "Tier: derived; each message observed" in selection
    assert " · observed</div>" not in selection
    convo = selection.split("<div class='sel-convo'>", 1)[1].split("</div></div></div>", 1)[0]
    # the first conversation: two messages from 5551234, then this phone's reply
    named = re.findall(r"<div class='who2' title='([a-z]+) · observed'>(.*?)</div>", convo)
    assert named[0] == ("incoming", '<span class="q">5551234</span>')
    assert named[1] == ("outgoing", '<span class="q">7001001</span> (this phone)')
    assert "<div class='bub dim cont'>" in convo  # "new handle. same me", same sender
    claim = app.handle(Request("GET", "/claim", {"id": "C05"}, dict(HOST))).body.decode()
    thread = claim.split("<ol class='msgs'>", 1)[1].split("</ol>", 1)[0]
    assert '<b><span class="q">Telegram</span> thread ' in claim  # the header names the app
    msgs = thread.split("<li class='msg")[1:]
    assert len(msgs) == 3
    for m in msgs:  # sender, direction and time on every message
        assert "<div class='who2' title='" in m and "<span class='way'>" in m
        assert ("Sent</span>" in m) != ("Received</span>" in m)
        assert "<div class='t'><span class='lt' title='" in m
    target = next(m for m in msgs if m.startswith(" out target'>"))
    assert "This record</span>" in target
    # the record is named with the account name its source gives
    assert "7001001</span> (account name <span" in target and "this phone)" in target
    assert "<span class='own'>this phone</span>" in thread  # the phone's own messages say so
    assert " to <span" not in thread  # a one-to-one thread needs no "to"
    report = render_report(connect(case.db))
    assert "Telegram 5551234</span> · incoming · observed" in report


def test_claim_page_keeps_recipients_when_more_than_one_account_answers():
    from core.audit.context import ContextLine
    from ui.record_page import _msgs

    def line(n: int, sender: str, direction: str, to: str = "") -> ContextLine:
        return ContextLine(f"m{n}", f"Chats!{n}", sender, None, direction, "t", "x", False, to)

    group = _msgs(
        [
            line(1, "Telegram 1", "incoming"),
            line(2, "Telegram 2", "incoming"),
            line(3, "Telegram 9 (this phone)", "outgoing", "Telegram 1"),
            line(4, "Telegram 9 (this phone)", "outgoing", "Telegram 2"),
        ]
    )
    assert ' to <span class="q">Telegram 1</span>' in group
    assert ' to <span class="q">Telegram 2</span>' in group  # a new recipient is named again
    pair = _msgs(
        [line(1, "Telegram 1", "incoming"), line(2, "Telegram 9", "outgoing", "Telegram 1")]
    )
    assert " to <span" not in pair
    # an unknown direction draws on the left with incoming messages, so it shares their side
    mixed = _msgs(
        [
            line(1, "Telegram 1", "incoming"),
            line(2, "Telegram 2", "unknown"),
            line(3, "Telegram 1", "incoming"),
        ]
    )
    assert mixed.count("<div class='who2'") == 3
    # an unknown direction keeps its sender line and says so, even after the same sender
    same = _msgs([line(1, "Telegram 1", "incoming"), line(2, "Telegram 1", "unknown")])
    assert same.count("<div class='who2'") == 2 and same.count(" · direction unknown") == 1
    twice = _msgs([line(1, "Telegram 1", "unknown"), line(2, "Telegram 1", "unknown")])
    assert twice.count(" · direction unknown") == 2


def test_sender_words_puts_the_printed_name_first_and_keeps_the_account():
    from core.report.selection import sender_words

    assert sender_words("Telegram 7001001 (this phone)", None, "Telegram") == (
        '<span class="q">7001001</span> (this phone)'
    )
    assert sender_words("SMS +1212", "Dan P", "Telegram") == (
        '<span class="q">Dan P</span> (<span class="q">SMS +1212</span>)'
    )
    assert sender_words("unknown", None, "SMS") == '<span class="q">unknown</span>'


def test_overview_groups_claims_and_says_why_each_unproven_claim_is_unproven(root):
    """The claims overview puts what waits on the expert first, then the findings, and gives each
    unproven claim a plain gap line read from the stored coverage. The report prints the same
    lines; no verdict changes."""
    from core.contracts import AssumptionKind as K
    from core.review.status import AGENT_STEP, GAP_TEXT, GAP_TOPICS, claim_states

    case = _case(root)
    conn = connect(case.db)
    states = {st.claim.id: st for st in claim_states(conn)}
    assert states["C06"].gaps() == [K.MEANING]
    assert states["C18"].gaps() == [K.IDENTITY]
    assert states["D01"].gaps() == [K.COMPLETENESS]
    assert states["C05"].gaps() == []  # waits on the expert; every core assumption is covered
    assert all(not st.gaps() for st in states.values() if st.decision.verdict != Verdict.UNPROVEN)
    before = _verdicts(conn)

    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    page = app.handle(Request("GET", "/claims", {}, dict(HOST))).body.decode()
    sections = re.findall(r"<section class='group' id='([a-z]+)'>", page)
    assert sections == ["you", "con", "unp", "sup"]  # C16's open doubt waits on you
    you = page.split("<section class='group' id='you'>", 1)[1].split("</section>", 1)[0]
    assert "id=C16" in you and "id=C05" in you  # rule 3c'': C05 waits for the expert
    sup = page.split("<section class='group' id='sup'>", 1)[1].split("</section>", 1)[0]
    assert "id=C05" not in sup
    unp = page.split("<section class='group' id='unp'>", 1)[1].split("</section>", 1)[0]
    assert "id=C06" in unp and GAP_TOPICS[K.MEANING] in unp  # the topic; the claim page says it
    # each claim is listed once: one that waits on you is a card under Needs you, and its
    # verdict's heading counts it and says where it is
    assert "id=C16" not in unp and "id=C05" not in unp and "id=D03" not in unp
    assert "<span class='count'>9</span><span class='tail'>D03, C05 and C16 are above</span>" in unp
    assert page.count("id=C06'") == 1  # its row's link
    assert page.count("id=C16'") == 2  # its card's two links: Review, and the card itself
    # The first card: D03, the agent's proposal waiting for the person giving the demo. Its
    # chips are short; the full step is in the card's fold.
    cards = you.split("<li class='ncard' id='need-")[1:]
    assert [c.split("'", 1)[0] for c in cards] == ["D03", "C05", "C16"]
    first = cards[0].split("</li>")[0]
    assert "id=D03" in first and html.escape(AGENT_STEP, quote=True) in first
    assert "Assumptions proposed by agent</span>" in first
    assert "<span class='note'>Nothing is used until you accept</span>" in first
    assert "<span>not tested</span><span>no record was searched</span>" in first
    assert "Verdict not yet confirmed" not in page
    assert re.search(
        r"<a class='button' href='/claim/new'><svg [^>]*>.*?</svg>Add a claim</a>", page
    )
    own = " ".join([*GAP_TEXT.values(), *GAP_TOPICS.values()]).lower()  # Baker's words, not claims'
    assert not any(w in own for w in ("guilty", "innocent", "leader", "deleted"))
    report = render_report(conn)
    assert html.escape(GAP_TEXT[K.COMPLETENESS], quote=True) in report
    assert _verdicts(conn) == before


def test_an_experts_own_reason_with_a_blocked_word_shows_as_written(root):
    """Guilty, innocent, leader and deleted are words Baker never uses. An expert may: their
    reasons and override notes show as typed, and the page and report still render."""
    case = _case(root)
    conn = connect(case.db)
    reason = "Nothing shows these messages were deleted."
    first, second = [
        r[0] for r in conn.execute("SELECT id FROM evidence_items WHERE stance = 'supports'")
    ][:2]
    actions.decide_evidence(conn, first, EvidenceStatus.ACCEPTED, EXPERT, reason)
    actions.decide_evidence(conn, second, EvidenceStatus.DISMISSED, EXPERT, reason)
    redecide(conn, EXPERT)
    actions.override_verdict(conn, "C03", Verdict.UNPROVEN, EXPERT, "Not the leader; " + reason)
    conn.close()
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    pages = [("/claim", {"id": c}) for c in _claim_ids()]
    pages += [("/evidence", {"id": first}), ("/evidence", {"id": second}), ("/report", {})]
    shown = ""
    for path, query in pages:
        resp = app.handle(Request("GET", path, query, dict(HOST)))
        assert resp.status == 200, (path, query, resp.body[:200])
        shown += resp.body.decode()
    assert f'<span class="said">{reason}</span>' in shown
    assert "Not the leader;" in shown


def test_the_demo_absence_claim_stays_unproven_because_a_curated_report_cannot_show_absence(
    root,
):
    """D01 (demo only): no WhatsApp record falls in the window, yet the check is inconclusive and
    the verdict unproven, because the searched reports are curated and cannot show absence."""
    conn = connect(_case(root).db)
    assert _verdicts(conn)["D01"] == "unproven"
    outcome, detail = conn.execute(
        "SELECT c.outcome, c.detail FROM check_results c JOIN assumptions a"
        " ON a.id = c.assumption_id WHERE a.claim_id = 'D01' AND c.check_name = 'absence'"
    ).fetchone()
    assert outcome == "inconclusive"
    assert detail.startswith("Found none.")
    assert "curated report, which cannot show that something is absent" in detail
    assert "Not found does not mean there was no contact" in detail
    reasons = conn.execute(
        "SELECT reasons_json FROM verdicts WHERE claim_id = 'D01' AND pipeline_run_id = ?",
        (pipeline.last_run(conn)["run_id"],),
    ).fetchone()[0]
    assert "is not covered" in reasons


def test_paired_demo_shows_what_the_curated_report_left_out_and_keeps_the_verdicts(root, tmp_path):
    conn = connect(_case(root).db)
    plain = _verdicts(conn)
    conn.close()  # Windows cannot delete an open database
    case, kind = demo.reset(root, paired=True)
    assert kind == "scripted-paired" and case.settings["paired"] is True
    conn = connect(case.db)
    assert _verdicts(conn) == plain
    files = {f for (f,) in conn.execute("SELECT file_name FROM sources WHERE kind != 'govdoc'")}
    conn.close()
    assert files == {"item1.xlsx", "item2.xlsx", "item1-full.ufdr"}
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    page = app.handle(Request("GET", "/selection", {}, dict(HOST))).body.decode()
    assert "Curated report against a larger source of the same phone" in page
    assert "or sunday works too" in page  # planted in the UFDR, left out of the curated report
    claim = app.handle(Request("GET", "/claim", {"id": "C05"}, dict(HOST))).body.decode()
    assert "within an hour of this claim" in claim
    _, kind = demo.reset(root)
    assert kind == "scripted"
    assert not _case(root).settings.get("paired")


def test_inputs_are_read_only_hashed_copies_and_the_log_verifies(root):
    case = _case(root)
    conn = connect(case.db)
    assert audit_log.verify_chain(conn)
    meta = json.loads(demo.CASE_META.read_text(encoding="utf-8"))
    shas = {s for (s,) in conn.execute("SELECT sha256 FROM sources WHERE kind != 'govdoc'")}
    assert shas == {s["sha256"] for s in meta["sources"]}
    files = list(case.inputs.iterdir())
    assert len(files) == 3
    assert all(not (f.stat().st_mode & 0o222) for f in files)


def test_reset_rebuilds_a_clean_demo(root):
    case = _case(root)
    conn = connect(case.db)
    e = conn.execute("SELECT id FROM evidence_items WHERE stance = 'supports' LIMIT 1").fetchone()
    actions.decide_evidence(conn, e[0], EvidenceStatus.ACCEPTED, EXPERT, "Demo click.")
    conn.close()
    demo.reset(root)
    conn = connect(_case(root).db)
    experts = conn.execute(
        "SELECT COUNT(*) FROM evidence_reviews WHERE reviewer = ?", (EXPERT,)
    ).fetchone()[0]
    assert experts == 0


def test_reset_never_deletes_a_case_that_is_not_a_demo(root):
    real = cases.create_case(demo.cases_dir(root), "Somebody's case", EXPERT)
    with pytest.raises(SystemExit, match="not demo cases"):
        demo.reset(root)
    assert real.db.is_file()
    assert len(cases.list_cases(demo.cases_dir(root))) == 2


def test_a_saved_audit_becomes_the_demo_and_scripted_brings_the_script_back(root, tmp_path):
    source = tmp_path / "finished"
    shutil.copytree(_case(root).folder, source)
    demo.save_snapshot(root, source)
    case, kind = demo.reset(root)
    assert kind == "snapshot" and case.settings["demo"] == "snapshot"
    assert case.folder.name == demo.DEMO_FOLDER
    demo.drop_snapshot(root)
    _, kind = demo.reset(root)
    assert kind == "scripted"


def test_only_synthetic_case01_can_become_the_demo(root, tmp_path):
    source = tmp_path / "other"
    shutil.copytree(_case(root).folder, source)
    conn = connect(source / cases.DB_NAME)
    conn.execute("UPDATE sources SET sha256 = ? WHERE id = 'item1'", ("1" * 64,))
    conn.commit()
    conn.close()
    with pytest.raises(SystemExit, match="not one of synthetic case01"):
        demo.save_snapshot(root, source)
    assert not demo.snapshot_dir(root).exists()


def test_cli_demo_build_only(tmp_path, monkeypatch, capsys):
    from cli.main import main

    monkeypatch.setenv(demo.DEMO_ROOT_ENV, str(tmp_path / "demo"))
    assert main(["demo", "--build-only"]) == 0
    out = capsys.readouterr().out
    assert "demo case ready" in out and "scripted labels" in out
    assert len(cases.list_cases(tmp_path / "demo" / "cases")) == 1


def test_cli_demo_paired_build_only(tmp_path, monkeypatch, capsys):
    from cli.main import main

    monkeypatch.setenv(demo.DEMO_ROOT_ENV, str(tmp_path / "demo"))
    assert main(["demo", "--build-only", "--paired"]) == 0
    assert "paired audit" in capsys.readouterr().out
    (case,) = cases.list_cases(tmp_path / "demo" / "cases")
    assert case.settings["paired"] is True


def test_a_claim_supported_on_ai_review_or_with_ai_dismissed_support_waits_on_the_expert(
    root, monkeypatch
):
    """Rules 0.3.0 never store an AI-reviewed supported verdict, but if a later rule version does,
    the overview must not file it under "An expert accepted the evidence" or count it as done.
    Support the AI reviewer dismissed, unseen by an expert, waits on the expert too."""
    import dataclasses

    from core.contracts import SupportedBasis
    from core.review.status import SUPPORTED_AI, claim_states
    from ui import overview_page, pages, standing

    case = _case(root)
    conn = connect(case.db)
    states = claim_states(conn)
    i = next(i for i, st in enumerate(states) if st.claim.id == "C01")
    ai = states[i].decision.model_copy(update={"supported_basis": SupportedBasis.AI_REVIEWED})
    states[i] = dataclasses.replace(states[i], decision=ai)
    j = next(i for i, st in enumerate(states) if st.claim.id == "C02")
    states[j] = dataclasses.replace(states[j], ai_dismissed=1)
    assert states[i].label == SUPPORTED_AI
    assert pages.needs_you(states[i]) and pages.needs_you(states[j])
    monkeypatch.setattr(pages, "queue", lambda conn: sorted(states, key=lambda s: s.priority))

    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    page = app.handle(Request("GET", "/claims", {}, dict(HOST))).body.decode()
    sup = page.split("<section class='group' id='sup'>", 1)[1].split("</section>", 1)[0]
    # both are counted under their verdict, whose heading says they are listed above, and each
    # is a card under Needs you; the AI-reviewed one keeps its whole label and takes no green
    assert re.search(r"C0[12] and C0[12] are above</span>", sup)
    you = page.split("<section class='group' id='you'>", 1)[1].split("</section>", 1)[0]
    for cid in ("C01", "C02"):
        assert f"id={cid}'" not in sup and f"<li class='ncard' id='need-{cid}'>" in you, cid
    c01 = you.split("id='need-C01'>", 1)[1].split("</li>", 1)[0]
    assert "<span class='verdict v-supai'><svg " in c01
    assert f"<span class='w'>{html.escape(SUPPORTED_AI)}</span>" in c01
    assert "1 AI-reviewed, not confirmed: C01" in sup
    bar = page.split("<div class='vbar'", 1)[1].split("</div>", 1)[0]
    assert "<span class='s s-sup v-supai you' title='C01 · Supported (AI-reviewed)" in bar
    assert "5 claims need you</h1>" in page  # C05 (rule 3c''), C16, D03 and these two
    # the Supported count and heading are green only when every supported claim earned it: one
    # AI-reviewed claim leaves Claims without the class the green rules hang on
    assert "<div class='pg-claims'>" in page
    # the case page counts the AI-reviewed one apart, in its own row that takes no green, in words
    # that say no expert accepted it; the expert's own claims keep their mark in theirs
    case_page = overview_page._results(standing.Standing(run={}, states=tuple(states), decided=()))
    rows = [r for r in case_page.split("<li ")[1:] if "<a href='/claims#sup'>" in r]
    assert len(rows) == 2 and rows[0].startswith("class='t-sup sup-confirmed'>")
    assert rows[1].startswith("class='t-sup'>")
    assert f">{html.escape(SUPPORTED_AI)}</a>" in rows[1]
    assert "The AI reviewer accepted the records. No expert has." in rows[1]
    assert "<span class='n'>1</span>" in rows[1]


def _as_checked(st):
    """A claim state with the checked Supported verdict that rules 0.7.0 gave it."""
    import dataclasses

    from core.contracts import SupportedBasis

    decision = st.decision.model_copy(
        update={"verdict": Verdict.SUPPORTED, "supported_basis": SupportedBasis.CHECKED}
    )
    return dataclasses.replace(st, decision=decision)


def test_supported_green_is_opt_in_follows_the_weakest_claim_and_leaves_a_stale_verdict(root):
    """The stylesheet gives a Supported verdict, the Supported count and its heading the support
    green only through classes this markup sets (tests/test_design_system.py holds the CSS to
    them). A verdict gets v-earned when an expert, counsel or the code checks stand behind it
    and nothing changed after the run; the group's class follows its weakest claim; and the
    Selection page's pills, which are the report's own fragment, never carry it."""
    import dataclasses
    from datetime import UTC, datetime

    from core.contracts import SupportedBasis
    from core.review.status import STALE, claim_states
    from ui import pages

    case = _case(root)
    conn = connect(case.db)
    # rules 0.8.0: no demo claim rests on the code checks alone (rule 3c'' holds C05 for the
    # expert), so C05, whose checks all pass, takes the checked verdict 0.7.0 gave it here
    states = [_as_checked(st) if st.claim.id == "C05" else st for st in claim_states(conn)]
    sup = [st for st in states if pages._verdict_group(st) == "sup"]
    assert {st.css for st in sup} == {"v-sup", "v-supchk"}  # both kinds
    for st in states:  # every current supported verdict earned it, and nothing else did
        assert ("v-earned" in pages._vcls(st)) == (st in sup), st.claim.id
    assert pages._support_mark(states) == " sup-earned"  # one rests on the code checks: a ring
    assert pages._support_mark([st for st in states if st.css != "v-supchk"]) == " sup-confirmed"
    assert pages._support_mark([st for st in states if st not in sup]) == ""  # none: no green

    def basis(st, value):
        return dataclasses.replace(
            st, decision=st.decision.model_copy(update={"supported_basis": value})
        )

    c01 = next(st for st in states if st.claim.id == "C01")
    assert c01.css == "v-sup"
    counsel = [
        basis(st, SupportedBasis.COUNSEL_REVIEWED) if st.css == "v-sup" else st for st in states
    ]
    assert pages._support_mark(counsel) == " sup-earned"  # counsel never wears the solid mark
    assert pages._vcls(basis(c01, SupportedBasis.COUNSEL_REVIEWED)) == "v-supcou v-earned"
    assert pages._vcls(basis(c01, SupportedBasis.AI_REVIEWED)) == "v-supai"  # never the AI's
    # each thing a verdict rests on, changed after the run, takes the green away
    for flag in ("decided_after_run", "edited_after_run", "case_changed_after_run"):
        assert pages._vcls(dataclasses.replace(c01, **{flag: True})) == "v-sup", flag

    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)

    def get(path: str, **query: str) -> str:
        return app.handle(Request("GET", path, query, dict(HOST))).body.decode()

    # served from the case as audited: every Supported verdict there is expert-confirmed
    assert "<div class='pg-claims sup-confirmed'>" in get("/claims")
    assert "<li class='t-sup sup-confirmed'>" in get("/")
    assert "<span class='verdict v-sup v-earned'>" in get("/claim", id="C01")
    selection = get("/selection")
    assert "class='verdict v-sup'" in selection and "v-earned'" not in selection
    # the Timeline's green hangs on a row's Matches chip (ui/css/timeline.py). The records
    # around a moment no record is tied to carry the same d-ok words, and never sit in such a
    # row; each row's records come before its status chip
    parts = get("/timeline").split("<div class='st'>")
    bodies, chips = parts[:-1], parts[1:]
    around = [i for i, body in enumerate(bodies) if "(not tied by the document)" in body]
    assert any("class='d-ok'" in bodies[i] for i in around)
    assert all(chips[i].startswith("<span class='chip '>No record tied") for i in around)
    matched = [i for i, chip in enumerate(chips) if chip.startswith("<span class='chip ok'>")]
    assert matched and all(chips[i].startswith("<span class='chip ok'>Matches") for i in matched)
    assert any("class='d-ok'" in bodies[i] for i in matched)
    # an identity decision after the run: no verdict is current, so none is green
    with conn:
        audit_log.append(conn, datetime.now(UTC), EXPERT, "identity.confirm", {})
    stale = claim_states(conn)
    c01 = next(st for st in stale if st.claim.id == "C01")
    assert c01.css == "v-sup" and c01.explain_lines() == [STALE]
    assert pages._vcls(c01) == "v-sup" and pages._support_mark(stale) == ""
    assert "<div class='pg-claims'>" in get("/claims")
    assert "<li class='t-sup'>" in get("/")
    for path, query in (("/claims", {}), ("/claim", {"id": "C01"}), ("/selection", {})):
        assert "v-earned'" not in get(path, **query), path
    # an expert's override is held to the same test: after a later change it is not green
    # either, though it is not listed as waiting on a re-run
    over = dataclasses.replace(c01, decision=c01.decision.model_copy(update={"override_note": "x"}))
    assert over.css == "v-sup" and over.explain_lines() == [] and pages._vcls(over) == "v-sup"
    assert pages._vcls(dataclasses.replace(over, case_changed_after_run=False)) == "v-sup v-earned"


def test_records_found_is_green_only_on_a_covered_assumption_nothing_stands_against(root):
    """The rules cover an assumption on its passing checks or an accepted supporting item,
    whatever stands against it (rule 2), so "Records found" can sit on the very assumption a
    record contradicts. Its green hangs on a class the row carries only when nothing does: no
    failed check, and no contradicting item short of one an expert dismissed."""
    import dataclasses

    from core.contracts import CheckOutcome
    from core.review.status import claim_states
    from ui import pages

    conn = connect(_case(root).db)
    states = claim_states(conn)
    rows = "".join(pages._must_be_true(conn, st) for st in states)
    # the demo as audited: every covered assumption is unopposed, and the class sits nowhere else
    assert "<li class='ok unopposed' data-tier='derived'>" in rows
    assert "<li class='ok' data-tier=" not in rows
    assert rows.count("unopposed") == rows.count("<li class='ok unopposed' data-tier='")

    st = next(x for x in states if x.claim.id == "C05")  # covered by its passing checks alone
    assert st.assumptions and not pages._opposed(st)
    core = next(a for a in st.assumptions if a.is_core)
    cv = next(c for c in st.decision.coverage if c.assumption_id == core.id)
    assert cv.covered and cv.tier.value == "derived"
    item = next(x for other in states for x in other.evidence).model_copy(
        update={"id": "ev:planted", "assumption_id": core.id, "stance": Stance.CONTRADICTS}
    )
    complicating = item.model_copy(update={"stance": Stance.COMPLICATES})

    def row(changed) -> str:
        """The core assumption's row, read from the page as served for this state."""
        order = sorted(changed.assumptions, key=lambda a: not a.is_core)  # as the page lists
        return pages._must_be_true(conn, changed).split("<li ")[1:][order.index(core)]

    assert row(st).startswith("class='ok unopposed' data-tier='derived'>")

    def with_item(status, reviewer=None, item=item):
        return dataclasses.replace(
            st,
            evidence=[*st.evidence, item.model_copy(update={"status": status})],
            last_reviewer={**st.last_reviewer, **({item.id: reviewer} if reviewer else {})},
        )

    # a contradicting record on it, accepted, open, or sorted by the AI reviewer alone, or a
    # complicating one (rule 3d holds the verdict back on it; even the open label rule 3d' lets
    # a code-checked verdict carry): the words stay, the class goes
    for changed in (
        with_item(EvidenceStatus.ACCEPTED, "expert"),
        with_item(EvidenceStatus.OPEN),
        with_item(EvidenceStatus.AI_ACCEPTED, "ai"),
        with_item(EvidenceStatus.DISMISSED, "ai"),
        with_item(EvidenceStatus.ACCEPTED, "expert", complicating),
        with_item(EvidenceStatus.OPEN, None, complicating),
    ):
        assert core.id in pages._opposed(changed)
        assert row(changed).startswith("class='ok' data-tier='derived'>")
        assert "Records found (derived)" in row(changed)
    # only an expert's dismissal clears it
    for dismissed in (item, complicating):
        changed = with_item(EvidenceStatus.DISMISSED, "expert", dismissed)
        assert row(changed).startswith("class='ok unopposed' ")
    # a failed check on it, cited by the verdict or not
    check = next(c for c in st.checks if c.assumption_id == core.id)
    planted = check.model_copy(update={"id": "chk:planted", "outcome": CheckOutcome.FAIL})
    failed = dataclasses.replace(st, checks=[*st.checks, planted])
    assert row(failed).startswith("class='ok' data-tier='derived'>")


def test_gap_lines_follow_the_stored_coverage_until_it_is_stale_and_tiles_have_destinations(root):
    """A part the stored verdict left uncovered is "not established" even while support for it
    waits on the expert; after a later change the line says the verdict is not current instead;
    and each count tile links to a section that exists."""
    import dataclasses

    from core.contracts import AssumptionKind as K
    from core.contracts import EvidenceStatus as S
    from core.review.status import claim_states

    case = _case(root)
    conn = connect(case.db)
    st = next(s for s in claim_states(conn) if s.claim.id == "C06")
    meaning = next(a.id for a in st.assumptions if a.kind == K.MEANING)
    item = next(
        x for x in st.evidence if x.assumption_id == meaning and x.stance == Stance.SUPPORTS
    )
    opened = [
        x.model_copy(update={"status": S.OPEN}) if x.id == item.id else x for x in st.evidence
    ]
    reviewers = {k: v for k, v in st.last_reviewer.items() if k != item.id}
    waiting = dataclasses.replace(st, evidence=opened, last_reviewer=reviewers)
    assert st.gaps() == [K.MEANING] and waiting.gaps() == [K.MEANING]
    from core.review.status import STALE
    from ui import pages

    for flag in ("decided_after_run", "edited_after_run", "case_changed_after_run"):
        stale = dataclasses.replace(st, **{flag: True})
        assert stale.gaps() == [] and stale.explain_lines() == [STALE], flag
        assert pages.needs_you(stale), flag
    c01 = next(s for s in claim_states(conn) if s.claim.id == "C01")  # supported by the rules
    c01_stale = dataclasses.replace(c01, case_changed_after_run=True)
    assert pages.needs_you(c01_stale) and c01_stale.explain_lines() == [STALE]
    assert STALE[0] in pages._claim_row(c01_stale, "you")
    card = pages._need_card(c01_stale)  # where a claim that waits on the expert is listed
    assert f"<span>{STALE[0]}</span>" in card and "Waits on a re-run</span>" in card
    assert "v-earned" not in card  # a verdict that is not current takes no green
    assert pages._group(c01_stale) == "you"
    # every core assumption covered, yet unproven by another rule: one line points to the rule
    from core.review.status import OTHER_RULE

    covered = tuple(cv.model_copy(update={"covered": True}) for cv in st.decision.coverage)
    full = dataclasses.replace(st, decision=st.decision.model_copy(update={"coverage": covered}))
    assert full.gaps() == [] and full.explain_lines() == [OTHER_RULE]
    # a claim that also waits on the expert still says what else leaves it unproven
    from core.review.status import GAP_TEXT, GAP_TOPICS
    from ui import pages

    row = pages._claim_row(dataclasses.replace(st, ai_dismissed=1), "you")
    assert html.escape(GAP_TOPICS[K.MEANING], quote=True) in row

    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    page = app.handle(Request("GET", "/claims", {}, dict(HOST))).body.decode()
    hrefs = re.findall(r"<a class='tile [^']*' href='#([a-z]+)'>", page)
    assert hrefs == ["con", "unp", "sup"]
    assert "<section class='group' id='you'>" in page
    for h in hrefs:
        assert f"id='{h}'>" in page
    # the claim page shows the same lines, including "Not current" after an identity change
    c06 = app.handle(Request("GET", "/claim", {"id": "C06"}, dict(HOST))).body.decode()
    assert html.escape(GAP_TEXT[K.MEANING], quote=True) in c06
    from datetime import UTC, datetime

    from core.review import audit_log

    with conn:
        audit_log.append(conn, datetime.now(UTC), EXPERT, "identity.confirm", {})
    c01_page = app.handle(Request("GET", "/claim", {"id": "C01"}, dict(HOST))).body.decode()
    assert html.escape(STALE[1], quote=True) in c01_page
    # a run without verdict rules decided nothing: not audited, not a gap in the data
    pending = dataclasses.replace(
        st,
        decision=st.decision.model_copy(
            update={"reasons": (*st.decision.reasons, pipeline.RULES_PENDING_REASON)}
        ),
    )
    assert pages._group(pending) == "not"
    assert not pages.needs_you(dataclasses.replace(pending, ai_dismissed=1))
    assert dataclasses.replace(pending, case_changed_after_run=True).explain_lines() == []


def test_an_identity_change_stays_not_current_through_a_rules_only_rerun(root):
    """A rules-only re-run reuses the full audit's checks and searches, so an identity or person
    change after that audit keeps the verdicts not current; a stipulation it reloads does not."""
    from datetime import UTC, datetime, timedelta

    from core.review import audit_log
    from core.review.status import case_changed_after

    conn = connect(_case(root).db)
    now = datetime.now(UTC)
    with conn:
        audit_log.append(conn, now, EXPERT, "stipulation.set", {"test": True})
    assert case_changed_after(conn, pipeline.view_run(conn))
    redecide(conn, EXPERT, clock=lambda: now + timedelta(minutes=1))
    assert not case_changed_after(conn, pipeline.view_run(conn))
    with conn:  # a proposed link confirms nothing but widens what the audit searches
        audit_log.append(conn, now + timedelta(minutes=2), "system", "identity.propose", {})
    redecide(conn, EXPERT, clock=lambda: now + timedelta(minutes=3))
    run = pipeline.view_run(conn)
    assert run["evidence_from_run"] != run["run_id"]
    assert case_changed_after(conn, run)


def test_the_claim_page_leads_with_what_has_to_be_true_and_shows_records_in_conversation(root):
    """The checklist reads the stored coverage, records show among their neighbours with the
    verified quote, and the rules' tables stay on the page, folded."""
    case = _case(root)
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    c06 = app.handle(Request("GET", "/claim", {"id": "C06"}, dict(HOST))).body.decode()
    truths = c06.split("<section class='truths'>", 1)[1].split("</section>", 1)[0]
    assert "What has to be true" in truths and "<li class='no'>" in truths
    assert "Meaning of words" in truths and "Not established" in truths
    # the evidence is in the viewer beside the lines, so no page has an Evidence heading; D01,
    # with no item at all, says so there, after the lines
    assert "<h2 id='evidence'>" not in c06
    d01 = app.handle(Request("GET", "/claim", {"id": "D01"}, dict(HOST))).body.decode()
    assert "<h2 id='evidence'>" not in d01
    viewer = d01.split("<aside class='viewer' aria-label='Evidence'>", 1)[1].split("</aside>")[0]
    assert "No evidence item to decide." in viewer
    assert "<p class='muted'>No relevant evidence items.</p>" in viewer
    assert d01.index("<section class='truths'>") < d01.index("<aside class='viewer'")
    working = c06.split("<details class='fold' id='working'>", 1)[1].split("</details>", 1)[0]
    assert "Covered (computed by the rules)" in working and "What was searched" in working
    c05 = app.handle(Request("GET", "/claim", {"id": "C05"}, dict(HOST))).body.decode()
    assert "<ol class='msgs'>" in c05 and "This record</span>" in c05
    assert "Records found (derived)" in c05
    # the verified quote is the whole highlighted message, so no separate "Quoted:" line repeats it
    target = c05.split("<li class='msg out target'>", 1)[1].split("</li>", 1)[0]
    assert "need 2 more by friday</span></div>" in target and "Quoted:" not in c05
    for page in (c05, c06):  # Baker's own words in the checklist
        truths = page.split("<section class='truths'>", 1)[1].split("</section>", 1)[0]
        text = re.sub(r"<[^>]+>", " ", truths).lower()
        for word in ("guilty", "innocent", "leader", "deleted"):
            assert word not in text, word


def test_the_checklist_leads_the_alternatives_and_cards_share_one_read_per_thread(root):
    from core.audit.context import build_context

    case = _case(root)
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    c16 = app.handle(Request("GET", "/claim", {"id": "C16"}, dict(HOST))).body.decode()
    assert "Other explanations" in c16
    assert c16.index("<section class='truths'>") < c16.index("Other explanations")
    conn = connect(case.db)
    rid = conn.execute("SELECT id FROM messages ORDER BY id LIMIT 1").fetchone()[0]
    threads: dict[str, list[str]] = {}
    assert build_context(conn, rid, 1, threads=threads) == build_context(conn, rid, 1)
    assert len(threads) == 1


def test_tabs_come_in_three_groups_and_the_case_page_leads_with_the_audit(root):
    """The review tabs first, then tools to look closer, then set-up; the case page opens on
    what waits on the expert, with the custody hashes one click away."""
    from ui import pages

    case = _case(root)
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    home = app.handle(Request("GET", "/", {}, dict(HOST))).body.decode()
    nav = home.split("<nav class='tabs' aria-label='Case'>", 1)[1].split("</nav>", 1)[0]
    hrefs = re.findall(r"<a href='([^']*)'", nav)
    tabs = [h for g in pages.TAB_GROUPS for h, _ in g]
    assert hrefs[-len(tabs) :] == tabs
    assert "<a href='/help' class='help'>Help</a>" in home  # Help ends the top bar
    assert nav.count("class='sep'") >= 2 and "class=on aria-current=page>Case</a>" in nav
    # what to do next, the results, the steps, then the record, with the hashes one fold away
    folded = "<summary>Files and their SHA-256 hashes (chain of custody) <small>3</small>"
    order = ("<section class='k-next'", "id='results'", "class='k-steps'", "id='record'", folded)
    at = [home.index(part) for part in order]
    assert at == sorted(at)
    custody = home.split(folded, 1)[1].split("</details>", 1)[0]
    conn = connect(case.db)
    for name, sha in conn.execute("SELECT file_name, sha256 FROM sources"):
        assert name in custody and f"<dt>SHA-256</dt><dd><span class='mono'>{sha}</span>" in custody
    from core.review.status import claim_states

    states = claim_states(conn)
    groups = Counter(pages._verdict_group(st) for st in states)  # every claim under its verdict
    you = sum(1 for st in states if pages.needs_you(st))
    assert f"<p class=k-you>{you} of {len(states)} claims need you</p>" in home  # Claims' own count
    tally = home.split("<ul class='ov-tally'>", 1)[1].split("</ul>", 1)[0]
    for g, name in pages.VERDICT_GROUPS:
        if groups[g]:
            row = tally.split(f"<a href='/claims#{g}'>{name}", 1)[1].split("</li>", 1)[0]
            assert f"<span class='n'>{groups[g]}</span>" in row, g


def test_the_why_lines_lead_with_plain_words_and_keep_the_rules_text(root):
    """Each verdict reason gets a plain first line (core/report/why.py): names for ids, records as
    links, times in the claim's zone. The rules' text stays whole under Technical details with the
    rule version and run, and the report keeps printing it. Display only: no verdict changes."""
    case = _case(root)
    conn = connect(case.db)
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    run = pipeline.last_run(conn)["run_id"]
    report = render_report(conn)
    for claim_id in _claim_ids():
        page = app.handle(Request("GET", "/claim", {"id": claim_id}, dict(HOST))).body.decode()
        reasons = json.loads(
            conn.execute(
                "SELECT reasons_json FROM verdicts WHERE claim_id = ? AND pipeline_run_id = ?",
                (claim_id, run),
            ).fetchone()[0]
        )
        # the plain lines show in the verdict card; a line that only says a part is backed
        # folds; the rules' own text is the page's Technical details fold
        plain = page.split("<div class='why'>", 1)[1].split("</section>", 1)[0]
        tech = page.split("<details class='fold' id='technical'>", 1)[1].split("</details>", 1)[0]
        # every reason, exactly as the rules stored it; words quoted from the claim are marked
        # as cited (core/report/names.Names.cite), which changes no character of the text
        shown = re.sub(r'<span class="q">([^<]*)</span>', r"\1", tech)
        for reason in reasons:
            assert f"<li>{html.escape(reason)}</li>" in shown, (claim_id, reason)
        assert "Rule version 0." in tech and run in tech
        assert tech.count("<li>") == len(reasons)
        text = re.sub(r"<span class=\"q\">.*?</span>", " ", plain)  # cited text is not ours
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
        assert "Rule " not in text and "person:dev:" not in text and "stip:" not in text, claim_id
        for word in ("guilty", "innocent", "leader", "deleted"):
            assert word not in text.lower(), (claim_id, word)

    c10 = app.handle(Request("GET", "/claim", {"id": "C10"}, dict(HOST))).body.decode()
    plain = c10.split("<ul class='why-lines'>", 1)[1].split("</ul>", 1)[0]
    flat = html.unescape(re.sub(r"<[^>]+>", "", plain))
    assert (
        "Both phones record the message at 9:31 PM on March 4, 2026 (New York time), not "
        "“At 2:31 a.m. on March 5, 2026” as the claim states." in flat
    )
    assert "prints it in UTC as “3/5/2026 2:31:00 AM(UTC+0)”" in flat
    assert "href='/selection/context?id=msg%3Aitem1%3AChats%211011'" in plain
    assert "Rule 1a: check time failed on" in report  # the report keeps the full trail

    c19 = app.handle(Request("GET", "/claim", {"id": "C19"}, dict(HOST))).body.decode()
    plain = c19.split("<ul class='why-lines'>", 1)[1].split("</ul>", 1)[0]
    assert plain.count("<li>") == 1 and "5 records contradict this" in plain
    assert "An expert accepted each." in plain


def test_a_phone_named_with_a_blocked_word_keeps_the_claim_page_open(root):
    """An expert may name a phone anything the document calls it. The Why lines print that name
    as the case's text, so the forbidden-word check reads it as cited and the page still opens."""
    case = _case(root)
    conn = connect(case.db)
    actions.name_device(conn, "dev:item1", ["Leader's phone"], EXPERT)
    conn.commit()
    app = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    app.open_case(case)
    resp = app.handle(Request("GET", "/claim", {"id": "C10"}, dict(HOST)))
    assert resp.status == 200
    plain = resp.body.decode().split("<ul class='why-lines'>", 1)[1].split("</ul>", 1)[0]
    assert '<span class="q">Leader&#x27;s phone</span> prints it in UTC' in plain


def test_a_claim_rule_3c_double_prime_holds_with_no_record_to_accept_still_needs_you(root):
    """Rules 0.8.0: C05's checks pass but it names Petrov only through the phone-owner
    stipulation. With its supporting records waiting, it is "Support found"; with none left to
    review it says so and waits on the expert, never "Other verdict rule"."""
    import dataclasses

    from core.review.status import OTHER_RULE, OWNER_ONLY, claim_states
    from ui import pages

    st = next(s for s in claim_states(connect(_case(root).db)) if s.claim.id == "C05")
    assert st.owner_only and st.awaiting_expert and st.explain_lines() == []
    bare = dataclasses.replace(st, open_support=0, ai_accepted=0)
    assert not bare.awaiting_expert
    assert bare.explain_lines() == [OWNER_ONLY] != [OTHER_RULE]
    assert (2, OWNER_ONLY[1]) in bare.needs() and pages.needs_you(bare)
    c01 = next(s for s in claim_states(connect(_case(root).db)) if s.claim.id == "C01")
    assert not c01.owner_only  # an expert-confirmed claim
