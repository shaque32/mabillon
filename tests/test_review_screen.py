"""The expert review screen, the rules-only re-run and the report, on synthetic case01.

The case is audited with real structure (the case01 assumption spec, real retrieval and checks)
and a worst-case model: a labeler that calls every record support and an AI reviewer that
accepts everything. Under rules 0.2.0 that must leave every claim unproven until an expert
accepts evidence on the screen and re-runs the verdicts.
"""

from __future__ import annotations

import ast
import html
import http.client
import json
import re
import shutil
import socket
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlencode

import pytest

from cli.main import main as cli_main
from core import pipeline
from core.audit import zone_hold
from core.contracts import (
    EvidenceStatus,
    GoldClaim,
    ReviewDecision,
    ReviewerKind,
    Stance,
    SupportedBasis,
    Verdict,
    review_id,
)
from core.db import connect
from core.report.html import AWAITING_EXPERT, SUPPORTED_EXPERT, render_report, write_report
from core.review import actions, audit_log
from core.review.actions import ReviewError
from core.review.redecide import redecide
from core.review.status import claim_state, queue
from eval import run_pipeline
from eval.run_eval import load_jsonl
from tests.deciding import drawn_now
from ui.app import App, Request
from ui.server import make_server

RUN_TIME = datetime(2026, 10, 7, tzinfo=UTC)
EXPERT = "expert:Test Expert"
ROOT = Path(__file__).resolve().parents[1]
GOLD = load_jsonl(ROOT / "eval/gold/case01/gold.jsonl", GoldClaim)


def _spec() -> Path:
    signed = ROOT / "eval/gold/case01/assumptions.jsonl"
    return signed if signed.exists() else ROOT / "eval/probe_draft/case01_assumptions.jsonl"


def _filler(path: Path):  # noqa: ANN202
    from core.audit.assumptions import Proposal

    by_claim: dict[str, list] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            by_claim.setdefault(row["claim_id"], []).append(
                Proposal(row["template_id"], row["params"], row.get("is_core", True))
            )
    return lambda claim, allowed: by_claim.get(claim.id, [])


class EverythingSupports:
    """Worst-case labeler: every retrieved record supports, quoting the whole record."""

    def label(self, assumption, candidate):  # noqa: ANN001, ANN201
        from core.contracts import StanceLabel

        return StanceLabel(
            assumption_id=assumption.id,
            record_id=candidate.record_id,
            stance=Stance.SUPPORTS,
            quote=candidate.text,
            rationale="test: always supports",
            model_run_id="mr:test-stance",
        )


class AcceptsEverything:
    model_run_id = "mr:test-review"

    def review(self, assumption, item, context):  # noqa: ANN001, ANN201
        return ReviewDecision(
            id=review_id(item.id, 1),
            evidence_id=item.id,
            seq=1,
            reviewer_kind=ReviewerKind.AI,
            reviewer="ai:test-accepts-everything",
            status=EvidenceStatus.AI_ACCEPTED,
            reason="Test reviewer accepts everything.",
            model_run_id="mr:test-review",
            decided_at_utc=RUN_TIME,
        )


@pytest.fixture(scope="module")
def audited_case(tmp_path_factory) -> Path:
    from core.contracts import ModelRun

    path = tmp_path_factory.mktemp("screen") / "case01.db"
    conn = run_pipeline.build_case("case01", path, zone_hold.KEPT)
    comps = pipeline.real_components(
        conn,
        replace={"labeler": EverythingSupports(), "reviewer": AcceptsEverything()},
        filler=_filler(_spec()),
    )
    comps.model_runs = (
        *comps.model_runs,
        *(
            ModelRun(
                id=f"mr:test-{p}",
                purpose=p,
                model_name=f"test-{p}",
                model_sha256="0" * 64,
                prompt_version="none",
                params={},
                seed=0,
                started_at_utc=RUN_TIME,
            )
            for p in ("stance", "review")
        ),
    )
    pipeline.run_audit(conn, comps, clock=lambda: RUN_TIME)
    conn.close()
    return path


@pytest.fixture
def db(audited_case, tmp_path) -> Path:
    copy = tmp_path / "case.db"
    shutil.copy(audited_case, copy)
    return copy


@pytest.fixture
def conn(db) -> sqlite3.Connection:
    c = connect(db)
    yield c
    c.close()


PORT = 8765
HOST = {"host": f"127.0.0.1:{PORT}"}


def get(app: App, path: str, **query: str):  # noqa: ANN201
    return app.handle(Request("GET", path, dict(query), dict(HOST)))


def post(app: App, path: str, headers: dict | None = None, **form: str):  # noqa: ANN201
    form = {"token": app.token} | drawn_now(app, path, form)
    return app.handle(Request("POST", path, {}, {**HOST, **(headers or {})}, form))


def key_items(conn: sqlite3.Connection, claim_id: str) -> list[str]:
    gold = next(g for g in GOLD if g.claim_id == claim_id)
    st = claim_state(conn, claim_id)
    return [
        e.id
        for e in st.evidence
        if e.record_id in gold.key_evidence and e.stance == Stance.SUPPORTS
    ]


# ---------------------------------------------------------------- the rules decide, not the AI


def test_ai_acceptance_alone_never_makes_a_claim_supported(conn):
    states = queue(conn)
    assert states and all(s.decision.verdict != Verdict.SUPPORTED for s in states)
    awaiting = [s for s in states if s.label == AWAITING_EXPERT]
    assert awaiting, "AI-accepted support must show as awaiting expert review"
    assert all(s.ai_accepted > 0 for s in awaiting)
    result = redecide(conn, EXPERT)  # re-running the rules changes nothing without an expert
    assert all(d.verdict != Verdict.SUPPORTED for d in result.decisions)


def test_screen_never_shows_ai_reviewed_as_confirmed(db, conn):
    app = App(db, expert="Test Expert", port=PORT)
    page = get(app, "/claim", id="C05").text
    assert AWAITING_EXPERT in page and SUPPORTED_EXPERT not in page
    assert "ai_reviewed: AI-reviewed, not confirmed" in page
    assert "badge b-conf" not in page and "accepted by an expert</span>" not in page
    for path in ("/", "/claims"):
        assert SUPPORTED_EXPERT not in get(app, path).text

    (first, *rest) = key_items(conn, "C05")
    r = post(app, "/evidence/decide", id=first, status="accepted", reason="Seen in the sheet.")
    assert r.status == 303
    page = get(app, "/claim", id="C05").text
    assert page.count("badge b-conf") == 1  # only the item the expert accepted
    assert "ai_reviewed: AI-reviewed, not confirmed" in page
    # still not supported until the verdicts are re-run, and the screen says so
    assert AWAITING_EXPERT in page and "Verdicts are out of date" in page


def test_expert_flow_on_the_screen_reaches_expert_confirmed_supported(db, conn):
    app = App(db, port=PORT)
    # no reviewer name yet: nothing is recorded
    eid = key_items(conn, "C05")[0]
    post(app, "/evidence/decide", id=eid, status="accepted", reason="ok")
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM evidence_reviews WHERE reviewer_kind='expert'"
        ).fetchone()[0]
        == 0
    )
    assert "enter your name" in get(app, "/").text.lower()

    post(app, "/expert", name="Test Expert")
    for eid in key_items(conn, "C05"):
        post(app, "/evidence/decide", id=eid, status="accepted", reason="Matches the export.")
    assert claim_state(conn, "C05").decision.verdict == Verdict.UNPROVEN  # rules have not run
    r = post(app, "/redecide", next="/claims")
    assert r.status == 303 and r.header("Location") == "/claims"
    # the page after the re-run marks the claim whose verdict it changed, and says so in words;
    # the mark is for that page only (ui/theme.py, li.changed)
    claims = get(app, "/claims").text
    assert claims.count("<li class=changed>") >= 1 and "Verdict changed on C05" in claims
    assert "class=changed" not in get(app, "/claims").text
    st = claim_state(conn, "C05")
    assert st.decision.verdict == Verdict.SUPPORTED
    assert st.decision.supported_basis == SupportedBasis.CONFIRMED
    assert st.label == SUPPORTED_EXPERT
    assert SUPPORTED_EXPERT in get(app, "/claim", id="C05").text

    post(app, "/verdict", claim="C05", action="confirm", note="")
    assert claim_state(conn, "C05").decision.confirmed_by == EXPERT
    post(app, "/verdict", claim="C06", action="override", verdict="contradicted", note="")
    assert "Not recorded" in get(app, "/").text  # an override needs a note
    post(app, "/verdict", claim="C06", action="override", verdict="contradicted", note="Reads x.")
    assert claim_state(conn, "C06").label == "Contradicted (expert override)"

    actions_logged = [
        r[0] for r in conn.execute("SELECT action FROM audit_log WHERE actor = ?", (EXPERT,))
    ]
    assert actions_logged.count("evidence.decide") == len(key_items(conn, "C05"))
    assert "verdict.confirm" in actions_logged and "verdict.override" in actions_logged
    assert audit_log.verify_chain(conn)


def test_a_rerun_marks_only_claims_it_decided_again(db, conn, monkeypatch):
    """A claim the re-run leaves out (its text edited since the audit) goes to not audited: no
    verdict changed, so its row is not marked. Reading the statuses for the mark is best
    effort: if it fails, the re-run still stands and says so."""
    app = App(db, expert="Test Expert", port=PORT)
    post(app, "/claim/edit", claim="C02", status="edited", text="New wording.")
    post(app, "/redecide", next="/claims")
    page = get(app, "/claims").text
    assert "Needs a full audit: C02" in page
    assert "Verdict changed on" not in page and "class=changed" not in page

    import ui.app as ui_app

    def broken(conn):  # noqa: ANN001, ANN202
        raise RuntimeError("status read failed")

    monkeypatch.setattr(ui_app, "claim_states_now", broken)
    post(app, "/redecide", next="/claims")
    monkeypatch.undo()
    page = get(app, "/claims").text
    assert "Verdicts re-run with the rules" in page and "Not recorded" not in page


def test_claims_and_stipulations_from_the_screen(db, conn):
    app = App(db, expert="Test Expert", port=PORT)
    para = conn.execute("SELECT paragraph_id FROM claims WHERE id = 'C01'").fetchone()[0]
    r = post(app, "/claim/add", id="C21", paragraph=para, type="event", text='Sent "ok".')
    # the paragraph stays open for the next claim, with the new one in its list and a way to it
    assert r.header("Location") == f"/claim/new?paragraph={quote(para, safe='')}"
    page = get(app, "/claim/new", paragraph=para).text
    assert "<a href='/claim?id=C21'>C21</a>" in page and "Added C21 from page " in page
    assert "Not audited" in get(app, "/claim", id="C21").text
    post(app, "/claim/edit", claim="C02", status="edited", text="New wording.")
    post(app, "/claim/edit", claim="C03", status="removed")
    result = redecide(conn, EXPERT)
    assert "C21" in result.skipped and "C02" in result.skipped and "C03" not in result.skipped
    assert {d.claim_id for d in result.decisions}.isdisjoint({"C02", "C03", "C21"})

    stip = conn.execute("SELECT id FROM stipulations ORDER BY id").fetchone()[0]
    post(app, "/stipulation/withdraw", id=stip)
    assert (
        conn.execute("SELECT status FROM stipulations WHERE id = ?", (stip,)).fetchone()[0]
        == "rejected"
    )
    # the new claim, the reworded one and the withdrawn user need a full audit, so that is the
    # case page's next step; Claims says what changed and offers no re-run, which could not help
    case = get(app, "/").text
    assert "2 claims have no verdict yet" in case and "Waiting: " not in case
    claims = get(app, "/claims").text
    assert "Who used a phone changed after the last audit." in claims
    assert "Verdicts are out of date" in claims and "/redecide" not in claims
    with pytest.raises(ReviewError, match="who used a phone changed after the audit"):
        redecide(conn, EXPERT)
    dev = conn.execute("SELECT subject_id FROM stipulations WHERE id = ?", (stip,)).fetchone()[0]
    post(app, "/stipulate", device=dev, person="Daniel Petrov")
    assert (
        conn.execute("SELECT status FROM stipulations WHERE id = ?", (stip,)).fetchone()[0]
        == "confirmed"
    )
    assert audit_log.verify_chain(conn)


def test_the_document_names_for_a_phone_from_the_screen(db, conn):
    from core.review.device_names import logged_names

    app = App(db, expert="Test Expert", port=PORT)
    from core.review.status import case_changed_after

    assert not case_changed_after(conn, pipeline.view_run(conn))
    post(app, "/device/names", device="dev:item1", names="TARGET PHONE, Item 1 ,")
    assert logged_names(conn) == {"dev:item1": ["TARGET PHONE", "Item 1"]}
    # The names change which phone the audit's assumptions mean: only a full audit is current.
    assert case_changed_after(conn, pipeline.view_run(conn))
    with pytest.raises(ReviewError, match="a phone's names changed after the audit"):
        redecide(conn, EXPERT)
    assert "value='TARGET PHONE, Item 1'" in get(app, "/setup", open="owners").text
    post(app, "/device/names", device="dev:item2", names="target phone")  # names item1 already
    assert "dev:item2" not in logged_names(conn)
    post(app, "/device/names", device="dev:item1", names="")
    assert logged_names(conn) == {}
    assert audit_log.verify_chain(conn)


def test_redecide_keeps_the_trail_and_the_test_run_flag(conn):
    first = pipeline.last_run(conn)
    a = redecide(conn, EXPERT)
    b = redecide(conn, EXPERT)
    run = pipeline.last_run(conn)
    assert run["run_id"] == b.run_id and run["mode"] == "rules_only"
    assert run["from_run"] == a.run_id and run["evidence_from_run"] == first["run_id"]
    assert run["fake"] == first["fake"]
    assert run["manifest"] == first["manifest"]
    assert pipeline.predictions(conn)  # the eval reads a re-decided run like any other
    with pytest.raises(ReviewError):
        redecide(conn, "someone")


def test_redecide_stops_on_a_broken_invariant_and_stores_nothing(conn, monkeypatch):
    from core.audit import rules
    from core.audit.invariants import InvariantViolation

    real = rules.decide_verdict

    def lying(*args, **kw):  # noqa: ANN002, ANN003, ANN202
        d = real(*args, **kw)
        return d.model_copy(update={"rule_version": ""})

    monkeypatch.setattr(rules, "decide_verdict", lying)
    before = conn.execute("SELECT COUNT(*) FROM verdicts").fetchone()[0]
    with pytest.raises(InvariantViolation):
        redecide(conn, EXPERT)
    assert conn.execute("SELECT COUNT(*) FROM verdicts").fetchone()[0] == before
    assert (
        conn.execute("SELECT status FROM pipeline_runs ORDER BY started_at_utc DESC").fetchone()[0]
        == "failed"
    )


# ---------------------------------------------------------------- local only, offline


def test_requests_from_other_sites_are_refused(db, conn):
    app = App(db, expert="Test Expert", port=PORT)
    eid = key_items(conn, "C05")[0]
    form = {"id": eid, "status": "accepted", "reason": "x"}
    assert post(app, "/evidence/decide", token="wrong", **form).status == 403
    evil = {"origin": "http://evil.example"}
    assert post(app, "/evidence/decide", headers=evil, **form).status == 403
    cross = {"sec-fetch-site": "cross-site"}
    assert post(app, "/evidence/decide", headers=cross, **form).status == 403
    rebound = Request("GET", "/", {}, {"host": "evil.example:8765"})
    assert app.handle(rebound).status == 400
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM evidence_reviews WHERE reviewer_kind='expert'"
        ).fetchone()[0]
        == 0
    )
    ok = {"origin": f"http://127.0.0.1:{PORT}", "sec-fetch-site": "same-origin"}
    assert post(app, "/evidence/decide", headers=ok, **form).status == 303
    assert post(app, "/evidence/decide", next="//evil.example", **form).header("Location") == "/"


PAGES = [("/", {}), ("/claims", {}), ("/claim", {"id": "C05"}), ("/claim/new", {}),
         ("/log", {}), ("/report", {}), ("/report/read", {}), ("/selection", {}),
         ("/selection/context", {"id": "msg:item1:Chats!948"})]  # fmt: skip


def test_pages_load_nothing_from_outside_and_run_no_script(db, conn):
    app = App(db, expert="Test Expert", port=PORT)
    eid = key_items(conn, "C05")[0]
    para = conn.execute("SELECT paragraph_id FROM claims WHERE id = 'C05'").fetchone()[0]
    for path, query in [*PAGES, ("/claim/new", {"paragraph": para}), ("/evidence", {"id": eid})]:
        r = get(app, path, **query)
        assert r.status == 200, path
        csp = r.header("Content-Security-Policy")
        assert "default-src 'none'" in csp and "script" not in csp
        assert r.header("Cache-Control") == "no-store"
        page = r.text.lower()
        assert "<script" not in page and " src=" not in page and "@import" not in page
        assert not re.search(r"(href|action)\s*=\s*['\"]?\s*(https?:)?//", page), path
        # The only url() allowed: the screen's own vendored fonts, by relative path.
        fonts = re.findall(r"url\(([^)]*)\)", page)
        assert all(re.fullmatch(r"'/static/fonts/[a-z0-9-]+\.woff2'", u) for u in fonts), path
        assert "font-src 'self'" in csp


def test_fonts_are_served_from_this_computer_only(db):
    from ui import theme

    app = App(db, port=PORT)
    assert theme.FONT_FILES  # vendored, not fetched
    for name in theme.FONT_FILES:
        assert name in theme.FONT_CSS
        r = get(app, f"/static/fonts/{name}")
        assert r.status == 200 and r.header("Content-Type") == "font/woff2"
        assert r.body == (theme.FONT_DIR / name).read_bytes()
    for bad in ("../app.py", "LICENSES.txt", "%2e%2e/app.py", "x.woff2", ""):
        assert get(app, f"/static/fonts/{bad}").status == 404, bad
    no_host = Request("GET", "/static/fonts/" + next(iter(theme.FONT_FILES)), {}, {})
    assert app.handle(no_host).status == 400


def test_the_whole_flow_makes_no_network_call(db, conn, monkeypatch):
    calls: list[object] = []

    def refuse(*args, **kw):  # noqa: ANN002, ANN003, ANN202
        calls.append(args)
        raise OSError("network call attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    app = App(db, port=PORT)
    post(app, "/expert", name="Test Expert")
    for eid in key_items(conn, "C05"):
        post(app, "/evidence/decide", id=eid, status="accepted", reason="ok")
        get(app, "/evidence", id=eid)
    post(app, "/redecide")
    for path, query in PAGES:
        get(app, path, **query)
    get(app, "/report", download="1")
    assert calls == []


SERVER_FILES = ["ui", "core/review", "core/report", "core/selection", "core/restore"]
NETWORK_MODULES = {"socket", "urllib.request", "http.client", "requests", "httpx", "ssl",
                   "ftplib", "smtplib", "webbrowser"}  # fmt: skip


def test_screen_code_imports_no_network_client():
    for folder in SERVER_FILES:
        for py in (ROOT / folder).rglob("*.py"):
            tree = ast.parse(py.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                bad = [n for n in names if n in NETWORK_MODULES]
                assert not bad, f"{py}: imports {bad}"


def test_server_binds_loopback_only_and_answers(db):
    server = make_server(db, port=0, expert="Test Expert")
    try:
        host, port = server.server_address[:2]
        assert host == "127.0.0.1"
        key = server.key  # type: ignore[attr-defined]
        cookie = {"Cookie": f"{key.cookie_name}={key.value}"}
        t = threading.Thread(target=server.handle_request)
        t.start()
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/claims", headers=cookie)
        r = c.getresponse()
        body = r.read().decode()
        t.join(10)
        assert r.status == 200 and "Claims queue" in body
        t = threading.Thread(target=server.handle_request)
        t.start()
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request(
            "POST",
            "/redecide",
            urlencode({"token": "forged"}),
            {"Content-Type": "application/x-www-form-urlencoded", **cookie},
        )
        assert c.getresponse().status == 403
        t.join(10)
    finally:
        server.server_close()


# ---------------------------------------------------------------- report


def test_report_has_awaiting_versions_coverage_log_and_print_layout(conn, tmp_path):
    html = render_report(conn)
    assert AWAITING_EXPERT in html and "waiting for the expert to agree.</strong>" in html
    for sha in [r[0] for r in conn.execute("SELECT sha256 FROM sources")]:
        assert sha in html
    assert "<h2>Versions</h2>" in html and "Verdict rules" in html and "test-stance" in html
    assert "<h2>Searches and coverage</h2>" in html and "absence" in html
    assert "Hash chain verified" in html and "Pipeline runs: completed 1" in html
    assert "@media print" in html and "thead { display: table-header-group; }" in html
    write_report(conn, tmp_path / "r.html")  # passes the forbidden-word check


def test_report_on_screen_has_a_way_back_and_the_saved_copy_does_not(db):
    # Mabillon's own window has no Back button: the report on screen links back to the case.
    app = App(db, expert="Test Expert", port=PORT)
    on_screen = get(app, "/report/read").body.decode()
    assert on_screen.count("Back to the case</a>") == 2  # at the top and again at the end
    assert "@media print{.screen-said{display:none}}" in on_screen
    saved = get(app, "/report", download="1").body.decode()
    assert "Back to the case" not in saved and "screen-said" not in saved
    # in the window, saving comes back here: the report says where it went, or why it did not
    for flash in (("Saved r.html in /x <D>.", False), ("Not saved in /x: disk full", True)):
        app.flash = flash
        body = get(app, "/report/read").body.decode()
        assert html.escape(flash[0]) in body and "<D>" not in body
        assert ("role='alert'" in body) is flash[1]
        assert app.flash is None


def test_report_after_expert_review_says_expert_confirmed(conn):
    for eid in key_items(conn, "C05"):
        actions.decide_evidence(conn, eid, EvidenceStatus.ACCEPTED, EXPERT, "Matches.")
    assert "expert evidence decisions were made after this run" in render_report(conn)
    redecide(conn, EXPERT)
    html = render_report(conn)
    assert f'"verdict v-sup">{SUPPORTED_EXPERT}' in html
    assert "re-decided the verdicts with the rules only" in html


def test_cli_redecide(db, capsys):
    assert cli_main(["redecide", "--db", str(db), "--by", EXPERT]) == 0
    assert "rules only" in capsys.readouterr().out
    assert cli_main(["redecide", "--db", str(db), "--by", "nobody"]) == 2


def test_a_form_brings_the_expert_back_to_what_they_acted_on(db, conn):
    """Each form's next carries an anchor, so the page does not jump back to the top."""
    app = App(db, expert="Test Expert", port=PORT)
    eid = key_items(conn, "C05")[0]
    page = get(app, "/claim", id="C05").text
    anchored = f"/claim?id=C05#{quote(eid, safe='')}"
    assert f'name="next" value="{anchored}"' in page and f"id='{eid}'" in page
    assert 'value="/claim?id=C05#verdict"' in page and "id='verdict'" in page
    assert 'value="/claim?id=C05#edit"' in page and "id='edit'" in page
    r = post(app, "/evidence/decide", id=eid, status="accepted", reason="ok", next=anchored)
    assert r.status == 303 and r.header("Location") == anchored
    page = get(app, "/claim", id="C05").text
    assert 'class="flash toast" role="status"' in page  # seen wherever the page opens
    assert 'value="/claim?id=C05#verdict"' in page  # the re-run banner comes back to the verdict
    assert 'value="/#audit"' in get(app, "/").text and "id='audit'" in get(app, "/").text


def test_the_claim_page_steps_through_the_claims_and_has_no_side_ledger(db, conn):
    """The list of every claim is the Claims page. The claim page's top row goes back to it,
    steps to the claim before and after in the document's order, says the claim's place, and
    links the next claim that waits on the expert, by the Claims page's own order."""
    from core.review.status import claim_states
    from ui.pages import needs_you

    app = App(db, expert="Test Expert", port=PORT)
    ids = [s.claim.id for s in claim_states(conn)]
    at = ids.index("C10")
    page = get(app, "/claim", id="C10").text
    assert "<aside class='side'>" not in page and "class='ledger'" not in page
    assert "id='lg-C" not in page
    nav = page.split("<nav class='crumbs' aria-label='Claims, one at a time'>", 1)[1]
    nav = nav.split("</nav>", 1)[0]
    assert "<a class='back' href='/claims'>" in nav and "All claims</a>" in nav
    assert f"<span class='pos' aria-current='page'>C10 of {len(ids)}</span>" in nav
    assert f"<a rel='prev' class='arr' href='/claim?id={ids[at - 1]}' aria-label='Previous" in nav
    assert f"<a rel='next' class='arr' href='/claim?id={ids[at + 1]}' aria-label='Next claim" in nav
    # the next claim needing the expert: the queue's order, starting after this claim
    waiting = [s.claim.id for s in queue(conn) if needs_you(s)]
    assert "C10" in waiting and len(waiting) > 1
    nxt = waiting[(waiting.index("C10") + 1) % len(waiting)]
    assert f"<a class='nextup' href='/claim?id={nxt}'>Next needing you: {nxt}<" in nav
    # the first claim has no claim before it, the last none after
    first = get(app, "/claim", id=ids[0]).text.split("<nav class='crumbs'", 1)[1]
    assert "aria-label='Previous claim, " not in first.split("</nav>", 1)[0]
    last = get(app, "/claim", id=ids[-1]).text.split("<nav class='crumbs'", 1)[1]
    assert "aria-label='Next claim, " not in last.split("</nav>", 1)[0]
    # the run banner sits above the two columns, never inside one
    assert "class='banner'" not in page.split("<div class='pg-claim'>", 1)[1]


def _viewer_card(page: str, item_id: str) -> str:
    card = page.split(f"<article class='v-item' id='{html.escape(item_id, quote=True)}'", 1)[1]
    return card.split("</article>", 1)[0]


def test_the_viewer_holds_every_open_item_and_the_item_parameter_picks_one(db, conn):
    """One open item shows at a time, by radio inputs and the stylesheet alone: every item and
    its decision form is in the page. A form that leaves an item open comes back to that item
    through the item parameter; an id that is not an open item of the claim picks the first."""
    app = App(db, expert="Test Expert", port=PORT)
    st = claim_state(conn, "C05")
    waiting = [x for x in st.evidence if x.status == EvidenceStatus.AI_ACCEPTED]
    assert len(waiting) > 1
    page = get(app, "/claim", id="C05").text
    shown = [html.unescape(x) for x in re.findall(r"<article class='v-item' id='([^']*)'", page)]
    assert sorted(shown) == sorted(x.id for x in waiting)
    n = len(shown)
    assert page.count("<input type='radio' class='vpick ") == n
    assert re.findall(r"name='vpick' id='pick-(\d+)' checked", page) == ["1"]
    assert "<script" not in page and " popover" not in page
    for i, item_id in enumerate(shown, 1):
        card = _viewer_card(page, item_id)
        assert f"<span class='pos'>{i} of {n}</span>" in card
        # the same decision form as before: action, field names and values
        assert 'action="/evidence/decide"' in card
        assert f"<input type='hidden' name='id' value='{html.escape(item_id, quote=True)}'>" in card
        assert "name='reason' required maxlength='500'" in card
        assert "<button type='submit' name='status' value='accepted'>Accept</button>" in card
        assert "<button type='submit' name='status' value='dismissed'>Dismiss</button>" in card
        assert card.count("<span class='lbl'>Judged for</span> <b>") == 1
        assert f"<label class='nextitem' for='pick-{i % n + 1}'>Next item" in card
    second = get(app, "/claim", id="C05", item=shown[1]).text
    assert re.findall(r"name='vpick' id='pick-(\d+)' checked", second) == ["2"]
    other = get(app, "/claim", id="C05", item="ev:not-an-item").text
    assert re.findall(r"name='vpick' id='pick-(\d+)' checked", other) == ["1"]
    # deciding an item is the same post as ever, and the item leaves the viewer for its row
    post(app, "/evidence/decide", id=shown[0], status="accepted", reason="Read it.")
    after = get(app, "/claim", id="C05").text
    gone = html.escape(shown[0], quote=True)
    assert f"<article class='v-item' id='{gone}'" not in after
    assert f"<li id='{gone}'>" in after.split("<section class='decided' id='decided'>", 1)[1]


def test_an_ai_or_counsel_acceptance_never_takes_the_confirmed_look(db, conn):
    """What the AI reviewer or counsel accepted waits in the viewer under its own chip and
    tier; the confirmed badge and the solid tick belong to an expert's acceptance alone."""
    app = App(db, expert="Test Expert", port=PORT)
    st = claim_state(conn, "C05")
    item = next(x for x in st.evidence if x.status == EvidenceStatus.AI_ACCEPTED)
    main = get(app, "/claim", id="C05").text.split("<div class='pg-claim'>", 1)[1]
    assert "<span class='badge b-ai'>AI-accepted, awaiting your decision</span>" in main
    assert "<span class='badge b-ai'>ai_reviewed: AI-reviewed, not confirmed</span>" in main
    assert "confirmed: accepted by an expert" not in main and "b-conf" not in main
    assert "data-tier='confirmed'" not in main and "b-decided" not in main
    assert "Accepted by an expert" not in main
    # counsel accepts one: it reads as counsel's, still waits on the expert, and is not confirmed
    seq = conn.execute(
        "SELECT MAX(seq) + 1 FROM evidence_reviews WHERE evidence_id = ?", (item.id,)
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO evidence_reviews (id, evidence_id, seq, reviewer_kind, reviewer, status,"
        " reason, decided_at_utc) VALUES (?, ?, ?, 'counsel', 'counsel:Test Counsel',"
        " 'counsel_accepted', 'Fits.', ?)",
        (f"rv:{item.id}#{seq}", item.id, seq, RUN_TIME.isoformat()),
    )
    conn.commit()
    main = get(app, "/claim", id="C05").text.split("<div class='pg-claim'>", 1)[1]
    card = _viewer_card(main, item.id)
    assert (
        "<span class='badge b-counsel'>Accepted by counsel, awaiting your decision</span>" in card
    )
    assert "Accepted by counsel Test Counsel, not an expert" in card
    assert "b-conf" not in card and "confirmed: accepted" not in card and "b-decided" not in card
    assert "name='status' value='accepted'>Accept</button>" in card  # the expert still decides
    assert "data-tier='confirmed'" not in main and "confirmed: accepted by an expert" not in main


def test_only_what_an_expert_accepted_gets_the_tick_in_what_has_to_be_true(db, conn):
    """A part the records or the AI reviewer cover carries a plain list mark and its tier in
    words; the tick is for a part whose evidence an expert accepted (the confirmed tier)."""
    from ui.icons import icon

    app = App(db, expert="Test Expert", port=PORT)
    tick, plain = icon("check-ring"), icon("list")

    def parts(page: str) -> list[str]:
        truths = page.split("<section class='truths'>", 1)[1].split("</section>", 1)[0]
        return re.split(r"<li class='(?=(?:ok|con|no|na)[ '])", truths)[1:]

    before = parts(get(app, "/claim", id="C05").text)
    assert before and not any("data-tier='confirmed'" in p for p in before)
    for p in before:
        assert f"<span class='st'>{tick}</span>" not in p
        if p.startswith("ok"):
            assert f"<span class='st'>{plain}</span>" in p
    for item_id in key_items(conn, "C05"):
        post(app, "/evidence/decide", id=item_id, status="accepted", reason="Read it.")
    post(app, "/redecide")
    after = parts(get(app, "/claim", id="C05").text)
    confirmed = [p for p in after if "data-tier='confirmed'" in p]
    assert confirmed
    for p in after:
        # the tick, on the confirmed tier and nowhere else
        assert (f"<span class='st'>{tick}</span>" in p) == (p in confirmed)
