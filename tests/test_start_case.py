"""Starting a case in the browser: new case, file import, claims, owners, background audit.

Synthetic case01 end to end on the screen, with stand-ins for the local model: a claim
extractor on core.llm.runtime.FakeModel, and the audit with the signed assumption sheet, real
retrieval, checks and rules, and a labeler that calls every record support. Under rules 0.2.0
that must leave every claim unproven until an expert accepts evidence.
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import html
import io
import json
import os
import re
import stat
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args, get_type_hints
from urllib.parse import parse_qsl, urlsplit

import pytest

from core import pipeline
from core.audit import zone_hold
from core.audit._local_model import open_job_run
from core.casework import cases, jobs
from core.casework.model_check import check_model
from core.claims import extract, propose
from core.claims.days import PURPOSE, DayFinder
from core.claims.left_out import Alone, Told
from core.claims.limits import Limit
from core.claims.places import Place
from core.contracts import (
    GoldClaim,
    ModelRun,
    Stance,
    StanceLabel,
    SupportedBasis,
    Verdict,
)
from core.db import connect
from core.llm.runtime import FakeModel
from core.report.html import render_report
from core.review import audit_log, status
from core.review.status import LABELING_INCOMPLETE, claim_state
from eval import run_pipeline
from eval.run_eval import load_jsonl
from ui import setup_claims, upload
from ui.app import App, Request
from ui.setup_claims import _claim_marks

ROOT = Path(__file__).resolve().parents[1]
GOLD = load_jsonl(ROOT / "eval/gold/case01/gold.jsonl", GoldClaim)

PORT = 8765
HOST = {"host": f"127.0.0.1:{PORT}"}
NOW = datetime(2026, 10, 12, tzinfo=UTC)


def _spec() -> Path:
    signed = ROOT / "eval/gold/case01/assumptions.jsonl"
    return signed if signed.exists() else ROOT / "eval/probe_draft/case01_assumptions.jsonl"


# ---------------------------------------------------------------- stand-ins for the model


class Supports:
    """Labels every candidate support, quoting the whole record. `gate` lets a test hold the
    labeler inside a claim (the audit is then mid-claim, doing model work)."""

    def __init__(self, gate: threading.Event | None = None, hold_on: str | None = None):
        self.gate, self.hold_on = gate, hold_on
        self.waiting = threading.Event()

    def label(self, assumption, candidate):  # noqa: ANN001, ANN201
        if self.gate is not None and assumption.claim_id == self.hold_on:
            self.waiting.set()
            assert self.gate.wait(30)
        return StanceLabel(
            assumption_id=assumption.id,
            record_id=candidate.record_id,
            stance=Stance.SUPPORTS,
            quote=candidate.text,
            rationale="test: always supports",
            model_run_id="mr:test-stance",
        )


def components_for(labeler: Supports):  # noqa: ANN201
    def build(conn, ai_review):  # noqa: ANN001, ANN202
        comps = pipeline.real_components(
            conn,
            replace={"labeler": labeler},
            filler=run_pipeline.spec_filler(_spec(), conn),
        )
        comps.model_runs = (
            *comps.model_runs,
            ModelRun(
                id="mr:test-stance",
                purpose="stance",
                model_name="test-stance",
                model_sha256="0" * 64,
                prompt_version="none",
                params={},
                seed=0,
                started_at_utc=NOW,
            ),
        )
        return comps

    return build


def proposes(prompt: str) -> str:
    if "Marc Garage" in prompt:
        return json.dumps(
            {
                "claims": [
                    {
                        "text": 'Item 1 contains a contact named "Marc Garage".',
                        "claim_type": "identity",
                        "span": "Marc Garage",
                    }
                ]
            }
        )
    return json.dumps({"claims": []})


def extractor_for(conn):  # noqa: ANN001, ANN201
    return extract.create(conn, model=FakeModel(name="fake-claims", respond=proposes))


# ---------------------------------------------------------------- helpers


def get(app: App, path: str, **query: str):  # noqa: ANN201
    return app.handle(Request("GET", path, dict(query), dict(HOST)))


def post(app: App, path: str, **form: str):  # noqa: ANN201
    form.setdefault("token", app.token)
    return app.handle(Request("POST", path, {}, dict(HOST), form))


def multipart(fields: dict[str, str], name: str, data: bytes) -> tuple[bytes, str]:
    b = "baker-test-boundary-7d1"
    parts = [
        f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, v in fields.items()
    ]
    parts.append(
        f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n".encode()
        + data
        + b"\r\n"
    )
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={b}"


def send_file(app: App, path: Path, kind: str, token: str | None = None, name: str = ""):  # noqa: ANN201
    body, ctype = multipart(
        {"token": token or app.token, "kind": kind}, name or path.name, path.read_bytes()
    )
    req = Request("POST", "/case/import", {}, {**HOST, "content-type": ctype})
    return app.handle_upload(req, io.BytesIO(body), len(body))


def flash(app: App) -> str:
    return get(app, "/setup").text


def words(markup: str) -> str:
    """Markup as it is read: no tags, entities as their characters, one space between words."""
    inline = re.sub(r"</?(?:span|bdi|b|strong|small|a)\b[^>]*>", "", markup)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", inline)).split())


def answered(app: App) -> tuple[str, str]:
    """What the last form answered, in the line at the top of the page, and where its link leads
    ("" without one)."""
    said = re.search(r'<div class="flash toast[^"]*" role="status">(.*?)</div>', flash(app), re.S)
    if said is None:
        return "", ""
    way = re.search(r'<a href="([^"]*)"', said[1])
    return words(said[1]), html.unescape(way[1]) if way else ""


def message(app: App) -> str:
    return answered(app)[0]


def item(page: str, id: str) -> str:
    """One item of a list on the page, by its id, with any list inside it."""
    rest = page.split(f"<li id='{id}'", 1)[1]
    depth = 1
    for tag in re.finditer(r"<(/?)li\b", rest):
        depth += -1 if tag[1] else 1
        if not depth:
            return rest[: tag.start()]
    raise AssertionError(f"{id} does not end")


def beside(app: App, conn, claim: str) -> str:  # noqa: ANN001
    """The claim's own item on Set up, on the page of the paragraph it came from."""
    path, _, anchor = setup_claims.beside(conn, claim).partition("#")
    assert anchor == f"claim-{claim}"
    query = dict(parse_qsl(urlsplit(path).query))
    return item(get(app, "/setup", **query).text, anchor)


def is_left_alone(app: App, conn, claim: str, *because: str) -> None:  # noqa: ANN001
    """Set up says beside this proposed claim what to check in it and gives it a button of its
    own. Neither button that accepts several takes it: not its paragraph's, and not the one for
    every claim, whose answer names it and leads to it."""
    its = beside(app, conn, claim)
    assert f">Accept {claim} as written" in its
    for reason in because:
        assert reason in words(its)
    page = get(app, "/setup", open="claims", para=_home(conn, claim)).text
    for form in re.findall(r'action="/claims/accept".*?</form>', page, re.S):
        assert claim not in form
    assert (
        "1 waits for you one by one, beside its paragraph: Mabillon found something to check in it."
    ) in words(page)
    before = _proposed(conn)
    assert claim in before
    # listed twice, as a form sent again does: still one claim
    post(app, "/claims/accept_all", claims=",".join([*before, claim]), next="/setup")
    n = len(before) - 1
    assert answered(app) == (
        f"Accepted {n} claim{'s' if n != 1 else ''} as written. 1 left for you to decide one by "
        f"one: {claim}. Its paragraph shows why. Go to it",
        setup_claims.beside(conn, claim),
    )
    assert _proposed(conn) == [claim]


def _home(conn, claim: str) -> str:  # noqa: ANN001
    return conn.execute("SELECT paragraph_id FROM claims WHERE id = ?", (claim,)).fetchone()[0]


def _proposed(conn) -> list[str]:  # noqa: ANN001
    return [r[0] for r in conn.execute("SELECT id FROM claims WHERE status = 'proposed'")]


def wait(job: jobs.Job, timeout: float = 60) -> None:
    end = time.monotonic() + timeout
    while job.running and time.monotonic() < end:
        time.sleep(0.02)
    assert not job.running, f"{job.kind} still running: {job.message}"


@pytest.fixture(scope="module")
def inputs(tmp_path_factory) -> dict[str, Path]:
    meta = run_pipeline.ensure_reports("case01")
    folder = tmp_path_factory.mktemp("originals")
    out = {s["source_id"]: run_pipeline.synthetic_dir("case01") / s["file"] for s in
           meta["sources"]}  # fmt: skip
    out["affidavit"] = run_pipeline.render_affidavit_pdf("case01", folder / "affidavit.pdf")
    return out


@pytest.fixture
def app(tmp_path) -> App:
    return App(
        home=tmp_path / "cases",
        port=PORT,
        components_for=components_for(Supports()),
        extractor_for=extractor_for,
        model_check=None,
    )


def _make_case(app: App, inputs: dict[str, Path]) -> cases.Case:
    post(app, "/expert", name="Test Expert")
    post(app, "/case/new", name="United States v. Petrov (synthetic)")
    assert app.case is not None
    post(app, "/cloud/case", mode="local", next="/setup")  # where the AI runs: the local model
    assert send_file(app, inputs["affidavit"], "govdoc").status == 303
    for sid in ("item1", "item2"):
        assert send_file(app, inputs[sid], "report").status == 303
    return app.case


def answer_zones(app: App, answer: str = zone_hold.KEPT) -> None:
    """Answer the question about a phone's time zone for each phone it is asked of."""
    conn = connect(app.case.db)
    asked = zone_hold.asked(conn)
    conn.close()
    for did, _label, _zone in asked:
        assert post(app, "/device/zone-answer", device=did, answer=answer).status == 303


def _add_gold_claims(app: App, conn) -> None:  # noqa: ANN001
    from core.claims.propose import load_paragraphs

    paras = load_paragraphs(conn)
    for gc in GOLD:
        para = run_pipeline.paragraph_for(paras, gc)
        r = post(app, "/claim/add", id=gc.claim_id, paragraph=para.id, type=gc.claim_type,
                 text=gc.text)  # fmt: skip
        assert r.status == 303


def _stipulate(app: App) -> None:
    meta = json.loads((run_pipeline.synthetic_dir("case01") / "case.json").read_text())
    for d in meta["devices"]:
        post(app, "/stipulate", device=f"dev:{d['source_id']}", person=d["owner"], next="/setup")


# ---------------------------------------------------------------- new case and import


def test_no_case_open_sends_the_expert_to_the_case_list(app):
    r = get(app, "/")
    assert r.status == 303 and r.header("Location") == "/cases"
    assert "Start your first case" in get(app, "/cases").text
    post(app, "/case/new", name="X")  # no name yet: nothing is made
    assert app.case is None and not list((app.home or Path()).glob("*/case.db"))


def test_import_copies_hashes_and_makes_each_file_read_only(app, inputs):
    case = _make_case(app, inputs)
    conn = connect(case.db)
    rows = {
        r[0]: r for r in conn.execute("SELECT id, kind, fidelity, file_name, sha256 FROM sources")
    }
    for sid in ("item1", "item2"):
        assert rows[sid][4] == hashlib.sha256(inputs[sid].read_bytes()).hexdigest()
        assert rows[sid][2] == "curated_report"
    gov = [r for r in rows.values() if r[1] == "govdoc"]
    assert (
        len(gov) == 1 and gov[0][4] == hashlib.sha256(inputs["affidavit"].read_bytes()).hexdigest()
    )
    copies = sorted(p.name for p in case.inputs.iterdir())
    assert copies == sorted([inputs["item1"].name, inputs["item2"].name, "affidavit.pdf"])
    for p in case.inputs.iterdir():
        assert stat.S_IMODE(p.stat().st_mode) & 0o222 == 0, f"{p.name} is writable"
        assert p.read_bytes() == inputs[p.stem if p.suffix == ".xlsx" else "affidavit"].read_bytes()
    page = get(app, "/setup", open="files").text
    for sid in ("item1", "item2"):
        assert rows[sid][4] in page
    assert "Curated report (examiner-selected; cannot show absence)" in words(page)
    # and beside every other step, what a curated report cannot do
    assert "Curated reports: they cannot show that something is absent." in flash(app)
    imports = conn.execute("SELECT payload_json FROM audit_log WHERE action = 'case.import'")
    logged = [json.loads(p)["sha256"] for (p,) in imports]
    assert sorted(logged) == sorted(r[4] for r in rows.values())
    assert audit_log.verify_chain(conn)


def test_refused_uploads_store_nothing_and_leave_no_file(app, inputs):
    case = _make_case(app, inputs)
    before = sorted(case.inputs.iterdir())
    r = send_file(app, inputs["item1"], "report")
    # it comes back to Set up with the files open, and the reason at the form that sent it
    assert r.status == 303 and r.header("Location") == "/setup?open=files#files"

    page = get(app, "/setup", open="files").text
    assert "Not added: this file is already in the case, as item1.xlsx" in words(page)
    at_field = words(page.split("id='why-report'>", 1)[1].split("</div>", 1)[0])
    assert at_field == "item1.xlsx was not added to the case. This file is already in the case."
    assert "aria-invalid='true' aria-describedby='why-report'" in page
    # under another name, the reason says which file of the case it is
    assert send_file(app, inputs["item1"], "report", name="again.xlsx").status == 303
    page = get(app, "/setup", open="files").text
    at_field = words(page.split("id='why-report'>", 1)[1].split("</div>", 1)[0])
    assert at_field.endswith("This file is already in the case, as item1.xlsx.")
    assert send_file(app, inputs["item1"], "govdoc", name="item1.xlsx").status == 303
    assert "imported from a PDF" in flash(app)
    assert send_file(app, inputs["item1"], "report", token="forged").status == 403
    assert send_file(app, inputs["affidavit"], "report", name="notes.txt").status == 303
    assert "Not added" in flash(app)
    assert "class='su-why'" not in get(app, "/setup", open="files").text  # said once
    assert sorted(case.inputs.iterdir()) == before
    conn = connect(case.db)
    assert conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 3


def test_upload_parser_streams_and_checks_the_token_before_writing(tmp_path, monkeypatch):
    monkeypatch.setattr(upload, "CHUNK", 7)  # boundaries split across reads
    data = os.urandom(5000) + b"\r\n--baker-test-boundar" + os.urandom(300)
    body, ctype = multipart({"token": "t", "kind": "report"}, "a.xlsx", data)
    target = tmp_path / "up"
    up = upload.parse(io.BytesIO(body), len(body), ctype, lambda: target, lambda f: None)
    assert target.read_bytes() == data and up.sha256 == hashlib.sha256(data).hexdigest()
    assert up.fields == {"token": "t", "kind": "report"} and up.file_name == "a.xlsx"

    def refuse(fields: dict[str, str]) -> None:
        raise PermissionError(fields.get("token"))

    with pytest.raises(PermissionError):
        upload.parse(io.BytesIO(body), len(body), ctype, lambda: tmp_path / "never", refuse)
    assert not (tmp_path / "never").exists()
    with pytest.raises(upload.UploadError):
        upload.parse(io.BytesIO(body[:-40]), len(body) - 40, ctype, lambda: tmp_path / "x",
                     lambda f: None)  # fmt: skip
    assert cases.safe_file_name("../../etc/pass wd.XLSX") == "pass wd.xlsx"
    assert cases.safe_file_name(r"C:\Users\x\report<1>.pdf") == "report_1_.pdf"


# ---------------------------------------------------------------- claims and owners


def test_proposed_claims_must_be_decided_and_owners_confirmed_before_the_audit(app, inputs):
    case = _make_case(app, inputs)
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    assert app.jobs.current.state == "done", app.jobs.current.message  # type: ignore[union-attr]
    conn = connect(case.db)
    proposed = [r[0] for r in conn.execute("SELECT id FROM claims WHERE status = 'proposed'")]
    assert proposed  # the paragraphs naming Marc Garage
    ready = {r.text: r.ok for r in cases.readiness(case, conn)}
    assert any("still need your decision" in t and not ok for t, ok in ready.items())
    # A proposed claim is named by its printed paragraph and number, not its long internal id.
    pid = conn.execute("SELECT paragraph_id FROM claims WHERE id = ?", (proposed[0],)).fetchone()[0]
    label = conn.execute("SELECT label FROM govdoc_paragraphs WHERE id = ?", (pid,)).fetchone()[0]
    name = f"¶{label}.{proposed[0].rsplit(':', 1)[1]}"
    assert status.claim_name(conn, proposed[0], pid) == name
    assert status.claim_name(conn, "C05", pid) == "C05"
    for path in ("/setup", "/claims"):
        assert f">{name}</a>" in get(app, path).text
    # Set up opens on the first paragraph with a claim to decide: under its words, the claim
    # with Reword and Remove, and one button that accepts it. Its place in the audit's order is
    # in the list of every claim.
    setup = get(app, "/setup").text
    claim = item(setup, f"claim-{proposed[0]}")
    assert "<details><summary>Reword" in claim and ">Save the wording</button>" in claim
    assert "name='status' value='removed'" in claim and ">Remove" in claim
    accept = setup.split('action="/claims/accept"', 1)[1].split("</form>", 1)[0]
    assert f"name='claims' value='{proposed[0]}'" in accept and ">Accept this claim" in accept
    order = item(setup, f"row-{proposed[0]}")
    for label in (f"Move {name} up", f"Move {name} down"):
        assert f"<span class='vh'>{label}</span></button>" in order
    claim_page = get(app, "/claim", id=proposed[0]).text
    # the top row names it; the id stays findable, and its wording reads as not yet accepted
    assert f"<span class='pos' aria-current='page'>{name}" in claim_page
    assert f"<span class='mono'>{proposed[0]}</span>" in claim_page
    assert "<span>wording proposed (model-proposed)</span>" in claim_page
    post(app, "/audit/start", next="/run")
    assert "not ready" in get(app, "/").text
    assert app.jobs.current.kind == "propose"  # type: ignore[union-attr]

    for cid in proposed:
        post(app, "/claim/edit", claim=cid, status="removed", next="/setup")
    _add_gold_claims(app, conn)
    assert "<section class='pg-setup' id='owners'>" in get(app, "/setup").text  # asks for them
    page = get(app, "/setup", open="run").text
    assert "the phone in item1.xlsx, the phone in item2.xlsx have no stipulated user" in (
        html.unescape(page)
    )
    # Each removed claim has a Put back button, which accepts it again through /claim/edit: in
    # the list of every claim, and under its own paragraph.
    listed = get(app, "/setup", open="claims", claims="1").text
    for cid in proposed:
        para = conn.execute("SELECT paragraph_id FROM claims WHERE id = ?", (cid,)).fetchone()[0]
        for place in (
            item(listed, f"row-{cid}"),
            item(get(app, "/setup", open="claims", para=para).text, f"claim-{cid}"),
        ):
            assert 'action="/claim/edit"' in place and ">Put back" in place
            assert f"name='claim' value='{cid}'" in place
            assert "name='status' value='accepted'" in place
    post(app, "/audit/start", next="/run")
    assert "not ready" in get(app, "/").text  # owners not confirmed, not acknowledged
    _stipulate(app)
    assert all(r.ok for r in cases.readiness(case, conn))

    post(app, "/claims/move", claim="C05", delta="-1", next="/setup")
    post(app, "/claims/move", claim="C05", delta="-1", next="/setup")
    order = cases.claim_order(case, conn)
    assert order.index("C05") == 2 and not set(proposed) & set(order)
    assert json.loads(case.settings_path.read_text())["claim_order"][2] == "C05"
    moves = [
        (actor, json.loads(p))
        for actor, p in conn.execute(
            "SELECT actor, payload_json FROM audit_log WHERE action = 'claim.move' ORDER BY seq"
        )
    ]
    assert [m["claim_id"] for _, m in moves] == ["C05", "C05"]
    assert [m["to"] for _, m in moves] == [m["from"] - 1 for _, m in moves]
    assert moves[-1][1]["to"] == 3 and {a for a, _ in moves} == {"expert:Test Expert"}


# ---------------------------------------------------------------- the background audit


def test_audit_runs_in_the_background_in_the_experts_order(app, inputs):
    case = _make_case(app, inputs)
    conn = connect(case.db)
    _add_gold_claims(app, conn)
    # A claim the signed sheet has no assumptions for: nothing can be checked for it.
    para = conn.execute("SELECT paragraph_id FROM claims WHERE id = 'C05'").fetchone()[0]
    post(app, "/claim/add", id="C21", paragraph=para, type="event",
         text="PETROV met REYES at the garage.")  # fmt: skip
    _stipulate(app)
    for _ in range(len(GOLD) + 1):  # past the top stays at the top
        post(app, "/claims/move", claim="C09", delta="-1", next="/setup")
    order = cases.claim_order(case, conn)
    assert order[0] == "C09"
    r = post(app, "/audit/start", next="/run")
    assert r.header("Location") == "/run"
    job = app.jobs.current
    assert job is not None and job.kind == "audit"
    wait(job)
    assert job.state == "done", job.message

    run = pipeline.last_run(conn)
    assert run is not None and run["config"]["claim_order"] == order
    rows = list(conn.execute(
        "SELECT claim_id, state, candidates_total, candidates_labeled FROM run_claims"
        " WHERE pipeline_run_id = ? ORDER BY position", (run["run_id"],)))  # fmt: skip
    assert [r[0] for r in rows] == order
    assert all(r[1] == "done" and r[2] == r[3] for r in rows)
    finished = [p["claim_id"] for p in pipeline.finished_claims(conn, run["run_id"])]
    assert finished == order  # one log entry per claim, in the order they ran

    states = {cid: claim_state(conn, cid) for cid in order}
    # nobody reviewed anything: supported only where code checks carry it (rules 0.5.0, 3c')
    assert all(
        st.decision.verdict != Verdict.SUPPORTED
        or st.decision.supported_basis is SupportedBasis.CHECKED
        for st in states.values()
    )
    page = get(app, "/run").text
    assert "The audit is finished" in page and LABELING_INCOMPLETE not in page
    queue_page = get(app, "/claims").text
    assert "Support found: do you agree?" in queue_page
    # Untested is said, with why, not shown as a plain unproven.
    c21 = states["C21"]
    assert c21.untested and c21.label == status.NOT_TESTED
    assert c21.not_tested.startswith(pipeline.NOT_TESTED)
    assert status.NOT_TESTED in queue_page and "Not tested: no check Mabillon could" in queue_page
    claim_page = get(app, "/claim", id="C21").text
    assert pipeline.NOT_TESTED in claim_page
    # ...next to what the case holds, so a claim about the case's own material can be checked.
    held = status.case_holdings(conn)
    assert len(held) == 2 and any("Apple iPhone 13" in h for h in held), held
    report = render_report(conn)
    assert (
        html.escape(status.HOLDINGS) in report
    )  # the screen heads the list "Sources in this case"
    assert "<p>Sources in this case</p>" in claim_page
    for page_html in (claim_page, report):
        assert all(html.escape(h) in page_html for h in held)
    assert "Sources in this case" not in get(app, "/claim", id="C05").text
    assert pipeline.last_run(conn)["not_tested"].keys() == {"C21"}
    assert all(not st.untested for cid, st in states.items() if cid != "C21")
    assert audit_log.verify_chain(conn)


def test_finished_claims_are_reviewable_while_the_audit_runs_then_stop_and_resume(tmp_path, inputs):
    gate = threading.Event()
    labeler = Supports(gate, hold_on="C06")
    app = App(home=tmp_path / "cases", port=PORT, components_for=components_for(labeler),
              extractor_for=extractor_for, model_check=None)  # fmt: skip
    case = _make_case(app, inputs)
    conn = connect(case.db)
    _add_gold_claims(app, conn)
    _stipulate(app)
    case.save_settings(claim_order=["C05", "C06", "C07"])
    post(app, "/audit/start", next="/run")
    job = app.jobs.current
    assert job is not None
    assert labeler.waiting.wait(60), job.message  # C05 is done; C06 is mid-labeling
    try:
        run = pipeline.view_run(conn)
        assert run is not None and run.get("partial") and set(run["manifest"]) == {"C05"}
        st = claim_state(conn, "C05")
        assert st is not None and not st.incomplete and st.decision is not None
        assert claim_state(conn, "C06").label == LABELING_INCOMPLETE  # type: ignore[union-attr]
        report = render_report(conn)
        assert "Labeling incomplete: this audit has not finished" in report
        assert report.count(LABELING_INCOMPLETE) >= 3

        # The model is working on C06, yet the expert's decisions save at once.
        eid = next(e.id for e in st.evidence if e.stance == Stance.SUPPORTS)
        started = time.monotonic()
        post(app, "/evidence/decide", id=eid, status="accepted", reason="Matches.", next="/")
        assert time.monotonic() - started < 5
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM evidence_reviews WHERE reviewer_kind = 'expert'"
            ).fetchone()[0]
            == 1
        )
        post(app, "/verdict", claim="C05", action="confirm", note="")
        assert claim_state(conn, "C05").decision.confirmed_by == "expert:Test Expert"  # type: ignore[union-attr]

        # Nothing that would change the run's inputs is taken while it runs.
        post(app, "/redecide", next="/")
        assert "wait until the audit finishes" in get(app, "/").text
        post(app, "/claim/edit", claim="C07", status="removed", next="/setup")
        assert "wait until the audit finishes" in get(app, "/").text
        assert send_file(app, inputs["affidavit"], "govdoc", name="again.pdf").status == 303
        assert "wait until the audit finishes" in flash(app)
        assert "The audit is running" in get(app, "/claims").text

        post(app, "/audit/stop", next="/run")
    finally:
        gate.set()
    wait(job)
    assert job.state == "stopped", job.message
    stopped = pipeline.latest_attempt(conn)
    assert stopped is not None and stopped["status"] == "stopped"
    assert stopped["note"].startswith("stopped by expert:Test Expert after ")
    assert set(stopped["manifest"]) == {"C05", "C06"}  # C06 finished before the stop applied
    assert pipeline.last_run(conn) is None  # never scored
    assert "Resume" in get(app, "/setup").text
    assert LABELING_INCOMPLETE in get(app, "/claims").text

    labeler.gate = None
    post(app, "/audit/start", next="/run")
    wait(app.jobs.current)  # type: ignore[arg-type]
    assert app.jobs.current.state == "done", app.jobs.current.message  # type: ignore[union-attr]
    done = pipeline.last_run(conn)
    assert done is not None and set(done["manifest"]) == {g.claim_id for g in GOLD}
    assert done["config"]["claim_order"][:3] == ["C05", "C06", "C07"]
    assert LABELING_INCOMPLETE not in get(app, "/claims").text
    assert audit_log.verify_chain(conn)


def test_a_run_left_running_by_a_closed_app_is_marked_stopped_on_open(tmp_path, inputs):
    app = App(home=tmp_path / "cases", port=PORT, model_check=None)
    case = _make_case(app, inputs)
    conn = connect(case.db)
    conn.execute(
        "INSERT INTO pipeline_runs (id, started_at_utc, status, baker_version, contracts_version,"
        " rule_version, config_json) VALUES ('run:x', '2026-10-12T00:00:00Z', 'running', '0',"
        " '0', '0', '{}')"
    )
    conn.commit()
    App(case.db, port=PORT, model_check=None)
    assert conn.execute("SELECT status FROM pipeline_runs WHERE id = 'run:x'").fetchone()[0] == (
        "stopped"
    )


def test_audit_does_not_start_when_the_model_check_fails(tmp_path, inputs):
    def no_model(progress=None):  # noqa: ANN001, ANN202
        return check_model(config=tmp_path / "missing.json", cache=None)

    app = App(home=tmp_path / "cases", port=PORT, components_for=components_for(Supports()),
              model_check=no_model)  # fmt: skip
    case = _make_case(app, inputs)
    conn = connect(case.db)
    _add_gold_claims(app, conn)
    _stipulate(app)
    post(app, "/audit/start", next="/run")
    wait(app.jobs.current)  # type: ignore[arg-type]
    job = app.jobs.current
    assert job is not None and job.state == "failed" and "No usable model" in job.message
    assert conn.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0] == 0
    assert "No usable model" in get(app, "/run").text


def test_a_missing_model_says_what_to_do_on_this_computer(tmp_path, inputs):
    from core.casework.model_check import next_step

    assert "Install Mabillon.command" in next_step("darwin")
    assert "Download the AI model" in next_step("win32")

    def no_model(progress=None):  # noqa: ANN001, ANN202
        return check_model(config=tmp_path / "missing.json", cache=None)

    app = App(home=tmp_path / "cases", port=PORT, components_for=components_for(Supports()),
              model_check=no_model)  # fmt: skip
    case = _make_case(app, inputs)
    conn = connect(case.db)
    _add_gold_claims(app, conn)
    _stipulate(app)
    setup = html.unescape(get(app, "/setup").text)
    assert "Not checked yet" in setup and "failed its check" not in setup
    post(app, "/model/check")
    wait(app.jobs.current)  # type: ignore[arg-type]
    first = html.unescape(get(app, "/setup").text)
    # The failure opens the model's own step, in view: what failed, and how to fix it.
    assert "This page updates itself" not in first
    assert "Step 2 of 5: the model on this computer failed its check" in words(first)
    shown = words(re.sub(r"<details\b.*?</details>", "", first, flags=re.S))
    assert "The model failed its check, " in shown and "To fix it" in shown
    assert "Checked 20" not in first
    # Shown once as a message; later visits keep the step's lines but not the alert.
    again = html.unescape(get(app, "/setup").text)
    assert 'class="flash toast err"' in first and "flash toast" not in again
    assert "The model failed its check, " in again and "To fix it" in again
    post(app, "/audit/start", next="/run")
    # the page says at once that nothing is read yet, or already why it did not start
    started = html.unescape(get(app, "/run").text)
    assert "Getting ready to read the first claim" in started or "No usable model" in started
    wait(app.jobs.current)  # type: ignore[arg-type]
    assert "No usable model" in html.unescape(get(app, "/run").text)
    assert conn.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0] == 0


# ---------------------------------------------------------------- model check


def _config(tmp_path: Path, data: bytes, sha: str | None = None) -> Path:
    model = tmp_path / "model.gguf"
    model.write_bytes(data)
    cfg = tmp_path / "model.json"
    cfg.write_text(json.dumps({"name": "test-14b", "path": str(model),
                               "sha256": sha or hashlib.sha256(data).hexdigest()}))  # fmt: skip
    return cfg


def test_model_check_finds_hashes_and_sizes_the_model(tmp_path):
    cfg = _config(tmp_path, b"weights" * 1000)
    cache = tmp_path / "cache.json"
    seen: list[tuple[int, int]] = []
    ok = check_model(cfg, cache, progress=lambda d, t: seen.append((d, t)),
                     memory=lambda: 32 * 1024**3, runtime_installed=lambda: True)  # fmt: skip
    assert ok.ok and seen and seen[-1][0] == seen[-1][1]
    seen.clear()
    again = check_model(cfg, cache, progress=lambda d, t: seen.append((d, t)),
                        memory=lambda: 32 * 1024**3, runtime_installed=lambda: True)  # fmt: skip
    assert again.ok and not seen  # remembered for the unchanged file

    small = check_model(cfg, cache, memory=lambda: 2 * 1024**3, runtime_installed=lambda: True)
    assert not small.ok and "Not enough memory" in small.summary
    no_rt = check_model(cfg, cache, memory=lambda: 32 * 1024**3, runtime_installed=lambda: False)
    assert not no_rt.ok and "llama-cpp-python" in no_rt.summary

    (tmp_path / "other").mkdir()
    bad = _config(tmp_path / "other", b"w", "0" * 64)
    wrong = check_model(bad, None, memory=lambda: 32 * 1024**3, runtime_installed=lambda: True)
    assert not wrong.ok and "SHA-256" in wrong.summary
    missing = check_model(tmp_path / "nope.json", None)
    assert not missing.ok and "No usable model" in missing.summary


def test_estimates_say_where_the_speed_comes_from(tmp_path):
    spc, source = jobs.seconds_per_call(tmp_path / "none.json")
    assert spc == jobs.DEFAULT_SECONDS_PER_CALL and "not this computer" in source
    (tmp_path / "s.json").write_text(json.dumps({"seconds_per_call": 12.5, "calls": 40}))
    assert jobs.seconds_per_call(tmp_path / "s.json")[0] == 12.5
    assert jobs.duration(jobs.estimate_seconds(20, 43.0)) == "about 5 h 58 min"


# ---------------------------------------------------------------- local only


def test_new_code_imports_no_network_client():
    bad_names = {"socket", "urllib.request", "http.client", "requests", "httpx", "ssl",
                 "ftplib", "smtplib", "webbrowser"}  # fmt: skip
    for py in [*(ROOT / "core/casework").rglob("*.py"), ROOT / "ui/upload.py"]:
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            assert not set(names) & bad_names, f"{py}: imports {names}"


def test_setup_and_progress_pages_run_no_script(app, inputs):
    _make_case(app, inputs)
    for path in ("/cases", "/setup", "/run", "/"):
        r = get(app, path)
        assert r.status == 200, path
        page = r.text.lower()
        assert "<script" not in page and " src=" not in page
    assert (
        "<form method='post' action='/case/import' enctype='multipart/form-data'"
        in get(app, "/setup", open="files").text
    )


def test_own_forms_carry_a_real_origin(app):
    """Under Referrer-Policy no-referrer a browser sends "Origin: null" on this screen's own
    forms and the Origin check refuses them all (seen in Chromium). same-origin keeps it."""
    r = get(app, "/cases")
    assert r.header("Referrer-Policy") == "same-origin"
    post(app, "/expert", name="Test Expert")
    null = Request("POST", "/case/new", {}, {**HOST, "origin": "null"},
                   {"token": app.token, "name": "x"})  # fmt: skip
    assert app.handle(null).status == 403


# ---------------------------------------------------------------- orientation and handoff


def test_before_the_audit_each_page_names_the_next_step(app, inputs):
    case = _make_case(app, inputs)
    conn = connect(case.db)
    setup = html.unescape(get(app, "/setup", open="files").text)
    # Records differ from the rows imported: the reason is with the file.
    assert "4 account rows kept as accounts" in setup
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    proposed = [r[0] for r in conn.execute("SELECT id FROM claims WHERE status = 'proposed'")]
    claims = html.unescape(get(app, "/claims").text)
    assert f"{len(proposed)} proposed claim" in claims and "Nothing waits on you" not in claims
    assert "Decide on Set up and run" in claims
    setup = html.unescape(get(app, "/setup").text)
    assert f"Accept all {len(proposed)} proposed claim" in setup
    r = post(app, "/claims/accept_all", claims=",".join(proposed[:-1]), next="/setup")
    assert r.status == 303
    left = [r[0] for r in conn.execute("SELECT id FROM claims WHERE status = 'proposed'")]
    assert left == proposed[-1:]  # only the claims the page listed
    accepted = conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action = 'claim.status'"
    ).fetchone()[0]
    assert accepted == len(proposed) - 1  # each acceptance logged under the expert's name
    post(app, "/stipulate", device="dev:item1", person="Dmitri Petrov", next="/setup")
    # the answer says what the name does; before an audit there are no verdicts to re-run
    assert message(app) == "Saved. No claim uses the name Dmitri Petrov."
    # The Cases list says the stage and the next step.
    post(app, "/case/new", name="Second case")
    cases_page = html.unescape(get(app, "/cases").text)
    said = re.sub(r"<[^>]+>", "", cases_page)
    assert "Set-up not finished. Next: import the government's document." in said
    assert "Set-up not finished. Next: check 1 proposed claim." in said


def test_accept_all_leaves_a_claim_that_names_no_record_for_one_by_one(app, inputs):
    """core/claims/guard.py: a proposed communication or timing claim with no quote, clock time,
    number, account or file name of its own is left out of Accept all; accepted one by one, it
    is stored exactly as proposed."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    pid, run = conn.execute(
        "SELECT paragraph_id, model_run_id FROM claims WHERE status = 'proposed' LIMIT 1"
    ).fetchone()
    vague = "PETROV's text to REYES was sent on March 7, 2026."
    with conn:
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
            " VALUES ('claim:held', ?, ?, 'timing', 'proposed', ?)",
            (pid, vague, run),
        )
    n = len(_proposed(conn)) - 1
    setup = words(get(app, "/setup").text)
    assert f"Accept all {n} proposed claim{'s' if n != 1 else ''} as written" in setup
    is_left_alone(
        app,
        conn,
        "claim:held",
        "It does not say which message, call or other record it means. Find it in the paragraph",
    )
    post(app, "/claim/edit", claim="claim:held", status="accepted", next="/setup")
    row = conn.execute("SELECT status, text, claim_type FROM claims WHERE id = 'claim:held'")
    assert row.fetchone() == ("accepted", vague, "timing")


def test_accept_all_leaves_a_quote_cut_before_its_not_for_one_by_one(app, inputs):
    """ "I did" from "I did not take it" is the document's words and says the opposite of the
    message (Claude duet review of #379): the claim waits for the examiner."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    pid, run = conn.execute(
        "SELECT paragraph_id, model_run_id FROM claims WHERE status = 'proposed' LIMIT 1"
    ).fetchone()
    with conn:
        conn.execute(
            "UPDATE govdoc_paragraphs SET text = text || ? WHERE id = ?",
            (' PETROV wrote "I did not take it" to REYES.', pid),
        )
        for cid, quote in (("claim:cut", "I did"), ("claim:whole", "I did not take it")):
            conn.execute(
                "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
                " VALUES (?, ?, ?, 'communication', 'proposed', ?)",
                (cid, pid, f'PETROV wrote "{quote}" to REYES.', run),
            )
    is_left_alone(
        app,
        conn,
        "claim:cut",
        "The words it leaves out can change what the message says.",
    )


def test_accept_all_leaves_a_claim_whose_quote_end_code_moved(app, inputs):
    case = _make_case(app, inputs)
    conn = connect(case.db)
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    pid, run = conn.execute(
        "SELECT paragraph_id, model_run_id FROM claims WHERE status = 'proposed' LIMIT 1"
    ).fetchone()
    said = 'PETROV wrote "bring it" to REYES.'
    moved = {"paragraph_id": pid, "text": said, "model_text": said, "quotes": ["bring it"]}
    with conn:
        conn.execute(
            "UPDATE govdoc_paragraphs SET text = text || ? WHERE id = ?", (f" {said}", pid)
        )
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
            " VALUES ('claim:moved', ?, ?, 'communication', 'proposed', ?)",
            (pid, said, run),
        )
        audit_log.append(
            conn,
            datetime.now(UTC),
            propose.PROPOSER,
            propose.PROPOSE_ACTION,
            {"quote_ends": [moved]},
        )
    is_left_alone(app, conn, "claim:moved", "so Mabillon took it out of the quote")


def test_each_claim_stands_under_its_paragraph_as_printed(app, inputs):
    """Claim extraction check X6: a claim right for its own words can be narrower than its
    paragraph, so Set up shows a claim under the whole paragraph as printed, in view, the same
    text and place as the claim page: while it waits, held or not, and after it is decided."""
    from core.review.status import _where

    case = _make_case(app, inputs)
    conn = connect(case.db)
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    cid, pid, run = conn.execute(
        "SELECT id, paragraph_id, model_run_id FROM claims WHERE status = 'proposed' LIMIT 1"
    ).fetchone()
    with conn:
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
            " VALUES ('claim:held', ?, ?, 'timing', 'proposed', ?)",
            (pid, "PETROV's text to REYES was sent on March 7, 2026.", run),
        )
    where, text = _where(conn, pid)

    def shows(page: str, *claims: str) -> None:
        para = page.split("<div class='su-para'>", 1)[1].split("</div>", 1)[0]
        head, body = para.split("</h2>", 1)
        assert words(head) == f"{where[0].upper()}{where[1:]}, as printed"
        assert words(body) == " ".join(text.split())
        under = page.split("<div class='su-para'>", 1)[1].split("</ol>", 1)[0]
        for claim in claims:
            assert f"<li id='claim-{claim}'" in under
        before = page.split("<div class='su-para'>", 1)[0]
        assert before.count("<details") == before.count("</details>")  # in no fold

    shows(get(app, "/setup").text, cid, "claim:held")
    post(app, "/claim/edit", claim=cid, status="accepted", next="/setup")
    shows(get(app, "/setup", open="claims", para=pid).text, cid, "claim:held")


def _propose_one_more(conn, text: str, cid: str = "claim:named") -> None:  # noqa: ANN001
    """A second proposed claim on the paragraph the model gave one for."""
    pid, run = conn.execute(
        "SELECT paragraph_id, model_run_id FROM claims WHERE status = 'proposed' LIMIT 1"
    ).fetchone()
    with conn:
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
            " VALUES (?, ?, ?, 'identity', 'proposed', ?)",
            (cid, pid, text, run),
        )


def test_a_claim_with_a_name_its_paragraph_never_writes_is_marked_and_waits(app, inputs):
    """The name check no longer drops a claim (re-test of 2026-12-24): the claim is marked with
    the name on Set up, and Accept all leaves it for the examiner."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    n = len(_proposed(conn))
    _propose_one_more(conn, 'Item 1 contains a Wickr contact named "Marc Garage".')
    setup = words(get(app, "/setup").text)
    assert setup.count("not in this paragraph as written.") == 1
    assert f"Accept all {n} proposed claim{'s' if n != 1 else ''} as written" in setup
    is_left_alone(
        app, conn, "claim:named", "\u201cWickr\u201d is not in this paragraph as written."
    )
    post(app, "/claim/edit", claim="claim:named", status="accepted", next="/setup")
    decided = words(beside(app, conn, "claim:named"))
    assert "is not in this paragraph" not in decided  # the examiner decided


def test_a_claim_with_no_date_says_where_the_document_has_one(app, inputs):
    """The model reads one paragraph at a time and never works out a date (claims prompt v1.2
    draft): the claim keeps the document's words, and Set up says where to look
    (core/claims/pointers.py) until the examiner has reworded the claim."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    _propose_one_more(conn, "PETROV wrote at 9:05 p.m.", "claim:when")
    _propose_one_more(conn, "PETROV wrote what paragraph 8 describes.", "claim:cites")

    when = words(beside(app, conn, "claim:when"))
    # the paragraph writes three days: all are shown, and none is chosen
    assert (
        "No date in this claim. Its paragraph writes \u201cFebruary 20\u201d, \u201cMarch 28, "
        "2026\u201d and \u201cMarch 10, 2026\u201d: check the day, then reword."
    ) in when
    cites = beside(app, conn, "claim:cites")
    fold = re.search(r"<details class='su-more'>.*?</details>", cites, re.S).group(0)
    assert words(fold).startswith("\u201cparagraph 8\u201d points to page 2, paragraph 8 ")
    assert 'PETROV texted REYES "its done".' in words(fold)
    other = next(
        r[0]
        for r in conn.execute(
            "SELECT id FROM claims WHERE id NOT IN (?, ?)", ("claim:when", "claim:cites")
        )
    )
    said = beside(app, conn, other)
    assert "No date in this claim" not in words(said) and "class='su-more'" not in said

    # accepting does not hide it; giving the date does
    post(app, "/claim/edit", claim="claim:when", status="accepted", next="/setup")
    assert "No date in this claim." in words(beside(app, conn, "claim:when"))
    post(app, "/claim/edit", claim="claim:when", status="edited",
         text="PETROV wrote at 9:05 p.m. on March 12, 2026.", next="/setup")  # fmt: skip
    assert "No date in this claim." not in words(beside(app, conn, "claim:when"))


def test_a_claim_that_takes_its_date_from_an_earlier_paragraph_shows_it_and_waits(
    app, inputs, monkeypatch
):
    """With a prompt that takes it (claims prompt v1.2 draft), one earlier sentence goes to the
    model beside the paragraph (core/claims/places.py). A claim that takes its date from there
    says so, with the sentence, and Accept all leaves it to the examiner."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    first = "On March 5, 2026 at 3:10 p.m., PETROV texted REYES."
    then = "At 3:40 p.m., REYES called PETROV. REYES then drove off."
    with conn:
        for label, text in (("9", first), ("10", then)):
            conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE label = ?", (text, label))
    dated = "At 3:40 p.m. on March 5, 2026, REYES called PETROV."
    prompts: list[str] = []

    def answer(prompt: str) -> str:
        prompts.append(prompt)
        ok = prompt.startswith(then)
        claim = {"text": dated, "claim_type": "communication", "span": "REYES called PETROV"}
        return json.dumps({"claims": [claim] if ok else []})

    monkeypatch.setattr(extract, "load_prompt", lambda _name: "{paragraph}\nPLACE: {place}")

    def extractor(c):
        ex = extract.create(c, model=FakeModel(name="f", respond=answer))
        at = [p.text for p in propose.load_paragraphs(c) if p.text.strip()].index(first) + 1
        day = {"paragraph": at + 1, "from": at, "date": "March 5, 2026", "tie": "At 3:40 p.m."}
        said = FakeModel(name="d", respond=lambda _: json.dumps({"days": [day]}))
        run = open_job_run(c, PURPOSE, "{document}", model=said)
        ex.day_finder = DayFinder(run.port, "{document}", run.recorder)
        ex.day_finder.model_runs = (run.run,)
        return ex

    app.extractor_for = extractor
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    assert f"{then}\nPLACE: The day: {first}" in prompts
    cid = conn.execute("SELECT id FROM claims").fetchone()[0]
    its = beside(app, conn, cid)
    assert f"Date taken from paragraph 9: {first}" in words(its)
    quoted = re.search(r"<blockquote>(.*?)</blockquote>", its, re.S).group(1)
    assert words(quoted) == first
    assert "not in this paragraph" not in words(its) and "No date in this claim" not in words(its)
    post(app, "/claims/accept_all", claims=cid, next="/setup")
    name = setup_claims.read(conn).name(cid)
    assert answered(app) == (
        f"No claim was accepted. 1 left for you to decide one by one: {name}. Its paragraph shows "
        "why. Go to it",
        setup_claims.beside(conn, cid),
    )
    assert conn.execute("SELECT status FROM claims").fetchone()[0] == "proposed"
    post(app, "/claim/edit", claim=cid, status="accepted", next="/setup")
    assert "Date taken from" not in words(beside(app, conn, cid))


def test_a_claim_that_drops_its_paragraphs_limit_is_marked_and_waits(app, inputs):
    """Claim extraction re-test of 2026-12-24: a claim lost a limit, and one said the opposite
    of its sentence. Set up names the missing words, and Accept all leaves it to the examiner."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    before = _proposed(conn)
    with conn:
        conn.execute(
            "UPDATE govdoc_paragraphs SET text = text || ' None of the 12 calls on March 5, 2026"
            " was answered.' WHERE id = (SELECT paragraph_id FROM claims WHERE id = ?)",
            (before[0],),
        )
    _propose_one_more(conn, "The 12 calls on March 5, 2026 were answered.")
    n = len(before)
    setup = words(get(app, "/setup").text)
    assert f"Accept all {n} proposed claim{'s' if n != 1 else ''} as written" in setup
    is_left_alone(
        app,
        conn,
        "claim:named",
        "Its paragraph says \u201cNone of\u201d, and this claim does not.",
    )


def test_a_claim_with_a_fact_of_another_record_is_marked_and_waits(app, inputs):
    """A 62-minute call claimed as 45 minutes, because a later call lasted 45."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    before = _proposed(conn)
    with conn:
        conn.execute(
            "UPDATE govdoc_paragraphs SET text = text || ' At 9:05 p.m. VOSS called MORA for 62"
            " minutes. At 9:40 a.m. KELLER called MORA for 45 minutes.'"
            " WHERE id = (SELECT paragraph_id FROM claims WHERE id = ?)",
            (before[0],),
        )
    _propose_one_more(conn, "At 9:05 p.m. VOSS called MORA for 45 minutes.")
    is_left_alone(
        app,
        conn,
        "claim:named",
        "This claim says \u201c45 minutes\u201d, which its paragraph may say of another record. "
        "Check that it belongs to this one.",
    )


def test_a_claim_with_several_marks_lists_them_and_a_vague_one_says_so():
    """One mark is a line. Several are a list under one lead, so none reads as part of another."""

    def plain(why: Alone) -> str:
        shown = re.sub(r"</?span[^>]*>|</?bdi[^>]*>|<svg.*?</svg>", "", _claim_marks(why))
        return html.unescape(shown)

    vague = "It does not say which message, call or other record it means."
    assert plain(Alone(unclear=True)).startswith(f"<div class='su-you'><div>{vague}")
    several = plain(
        Alone(
            unclear=True,
            points=("that night",),
            limits=(Limit("lost", "about"), Limit("added", "only")),
            names=("Wickr",),
        )
    )
    assert "Check 4 things against the paragraph:<ul>" in several
    assert re.findall(r"<li>(.*?)</li>", several) == [
        "Its paragraph says \u201cabout\u201d, and this claim does not.",
        "This claim says \u201conly\u201d, and its paragraph does not.",
        "\u201cthat night\u201d points to something this claim does not say.",
        "\u201cWickr\u201d is not in this paragraph as written.",
    ]
    assert vague not in several  # the words it points with say it
    cut = plain(Alone(limits=(Limit("quote", "i did not take it"),)))
    assert cut == (
        "<div class='su-you'><div>This claim quotes part of \u201ci did not take it\u201d. The "
        "words it leaves out can change what the message says.</div></div>"
    )


def test_every_reason_a_claim_waits_for_is_said_on_set_up():
    """A reason that is added to core/claims/left_out.py or limits.py must get words here too: a
    claim that waits for a reason nobody reads would look like a fault."""
    ways = {
        **{f.name: Alone(**{f.name: ("VOSS",)}) for f in dataclasses.fields(Alone)},
        "unclear": Alone(unclear=True),
        "limits": Alone(limits=(Limit("lost", "VOSS"),)),
        "places": Alone(places=(Place("date", "para:1", "paragraph 1", ((0, 4),), "VOSS"),)),
        "told": Alone(told=(Told("para:1", "paragraph 1", "VOSS", "person", "VOSS"),)),
        "marks": Alone(marks=("VOSS is a name that its paragraph does not write",)),
    }
    kinds = get_args(get_type_hints(Limit)["kind"])
    # one that the paragraph may say of another record is Alone's own field
    ways |= {x: Alone(limits=(Limit(x, "VOSS"),)) for x in kinds if x != "elsewhere"}
    for name, why in ways.items():
        shown = html.unescape(re.sub(r"<[^>]*>", "", _claim_marks(why)))
        assert ("VOSS" in shown) is (name != "unclear") and len(shown) > 30, name


def test_set_up_asks_for_a_quote_whose_closing_mark_code_moved():
    shown = html.unescape(re.sub(r"<[^>]*>", "", _claim_marks(Alone(quote_ends=("i did",)))))
    assert shown == (
        "The AI ended the quote \u201ci did\u201d with a full stop or comma that is not there in"
        " the paragraph, so Mabillon took it out of the quote. Check that the quote is the whole"
        " message."
    )


def test_set_up_says_what_a_vague_claim_points_to_and_why_a_type_changed(app, inputs):
    """core/claims/guard.py and safe_type.py, in the examiner's words, under the claim."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    text = 'Item 1 has a contact saved as "Marc Garage" from an hour before the raid.'

    def types(prompt: str) -> str:
        if "Marc Garage" not in prompt:
            return json.dumps({"claims": []})
        good = json.loads(proposes(prompt))["claims"]
        return json.dumps({"claims": [{**good[0], "text": text, "claim_type": "timing"}]})

    app.extractor_for = lambda c: extract.create(c, model=FakeModel(name="f", respond=types))
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    _propose_one_more(conn, "Item 1 holds the contact described in paragraph 4.")

    (retyped,) = conn.execute("SELECT id FROM claims WHERE claim_type = 'event'").fetchone()
    its = beside(app, conn, retyped)
    assert (
        "Listed as event, not timing as the AI had it It says \u201cbefore the raid\u201d, which "
        "the phone's records alone cannot settle. As event, it needs a person to accept its "
        "evidence before it can be supported."
    ) in words(its)
    assert "List it as timing again" in words(its)
    points = "\u201cdescribed in paragraph 4\u201d points to something this claim does not say."
    assert points in words(beside(app, conn, "claim:named"))


def test_the_examiner_sets_a_changed_type_back_in_one_step(app, inputs):
    """One button in the claim's row, one post, one log entry under their name; only the model's
    own type, only for a claim code retyped, and never while an audit runs."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    text = 'Item 1 has a contact saved as "Marc Garage" from an hour before the raid.'

    def types(prompt: str) -> str:
        if "Marc Garage" not in prompt:
            return json.dumps({"claims": []})
        good = json.loads(proposes(prompt))["claims"]
        plain = {**good[0], "text": 'Item 1 contains a contact named "Marc Garage".'}
        return json.dumps({"claims": [{**good[0], "text": text, "claim_type": "timing"}, plain]})

    app.extractor_for = lambda c: extract.create(c, model=FakeModel(name="f", respond=types))
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    stored = "SELECT text, claim_type, status, paragraph_id, model_run_id FROM claims WHERE id = ?"
    cid, other = (
        conn.execute("SELECT id FROM claims WHERE claim_type = ?", (t,)).fetchone()[0]
        for t in ("event", "identity")
    )
    before = tuple(conn.execute(stored, (cid,)).fetchone())

    def row() -> str:
        return beside(app, conn, cid)

    assert re.search("action=.?/claim/type", row()) and "List it as timing again" in row()

    post(app, "/claim/type", claim=other, next="/setup")
    assert "nothing to set back" in flash(app)
    running = jobs.Job("audit", case.db)
    app.jobs.current = running
    post(app, "/claim/type", claim=cid, next="/setup")
    assert tuple(conn.execute(stored, (cid,)).fetchone()) == before
    app.jobs.current = None

    post(app, "/claim/type", claim=cid, type="count", next="/setup")  # no other type can be asked
    assert "is listed as timing again" in flash(app)
    after = tuple(conn.execute(stored, (cid,)).fetchone())
    assert after == (before[0], "timing", *before[2:])
    (actor, payload), *more = conn.execute(
        "SELECT actor, payload_json FROM audit_log WHERE action = 'claim.type'"
    ).fetchall()
    assert not more and actor == app.actor and actor.startswith("expert:")
    assert json.loads(payload) == {
        "claim_id": cid, "claim_type": "timing", "was": "event", "words": "before the raid"
    }  # fmt: skip
    assert "List it as" not in row()
    assert (
        "Listed as timing, the type the AI gave it. Test Expert set it back from event."
        in words(row())
    )
    post(app, "/claim/type", claim=cid, next="/setup")
    assert "already timing" in flash(app)


def test_set_up_names_what_the_proposal_left_out(app, inputs):
    """One total and "the audit log says why" let true claims go missing in silence."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    assert "id='left-out'" not in get(app, "/setup").text  # nothing proposed yet

    def wrong(prompt: str) -> str:
        if "Marc Garage" not in prompt:
            return json.dumps({"claims": []})
        good = json.loads(proposes(prompt))["claims"]
        bad = {**good[0], "text": 'Item 1 contains 977 contacts named "Marc Garage".'}
        # a repeat of a kept claim loses nothing: neither the message nor the list counts it
        return json.dumps({"claims": [*good, good[0], bad]})

    app.extractor_for = lambda c: extract.create(c, model=FakeModel(name="f", respond=wrong))
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    n = conn.execute("SELECT COUNT(*) FROM claims WHERE status = 'proposed'").fetchone()[0]
    were = "was" if n == 1 else "were"
    assert (
        f" {n} more {were} left out by the claim checks: step 3 names each paragraph."
        in app.jobs.current.message  # type: ignore[union-attr]
    )
    setup = html.unescape(get(app, "/setup").text)
    box = re.search(r"<details id='left-out'>.*?</details>", setup, re.S).group(0)
    assert f"Not covered: {n} proposed claim{'s' if n != 1 else ''} left out, " in box
    assert "1 left out because it gives a number the paragraph does not write." in box
    assert "977" not in box  # the proposal's own words failed their check
    assert "Sentences with no proposed claim" in box and "<blockquote>" in box


def test_set_up_lists_claims_that_point_back_without_a_name(app, inputs):
    _make_case(app, inputs)

    def points(prompt: str) -> str:
        if "Marc Garage" not in prompt:
            return json.dumps({"claims": []})
        claim = json.loads(proposes(prompt))["claims"][0]
        claim["text"] = "Item 1 holds the number of Marc <Garage>."
        return json.dumps({"claims": [claim]})

    app.extractor_for = lambda c: extract.create(c, model=FakeModel(name="f", respond=points))
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    setup = get(app, "/setup").text
    box = re.search(r"<details id='left-out'>.*?</details>", setup, re.S).group(0)
    assert re.search(r"\d paragraphs? pointing back", box)
    assert "Claims that point back without a name" in box
    assert re.search(r"\u201c(<[^>]*>)?the number of Marc(<[^>]*>)?\u201d", box)


def test_set_up_names_the_part_of_a_sentence_no_claim_says_and_escapes_it(app, inputs):
    """A sentence that gave one claim was never listed, whatever else it said."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    pid = conn.execute(
        "SELECT id FROM govdoc_paragraphs WHERE text LIKE '%Marc Garage%' LIMIT 1"
    ).fetchone()[0]
    rest = "none of them longer than <b>five</b> minutes & 7 seconds"
    conn.execute(
        "UPDATE govdoc_paragraphs SET text = ? WHERE id = ?",
        (f"Item 1 holds a contact named Marc Garage, {rest}.", pid),
    )
    conn.commit()

    def one(prompt: str) -> str:
        if "Marc Garage" not in prompt:
            return json.dumps({"claims": []})
        text = "Item 1 holds a contact named Marc Garage."
        return json.dumps(
            {"claims": [{"text": text, "claim_type": "identity", "span": "Item 1 holds a contact"}]}
        )

    app.extractor_for = lambda c: extract.create(c, model=FakeModel(name="f", respond=one))
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    page = get(app, "/setup").text
    raw = re.search(r"<details id='left-out'>.*?</details>", page, re.S).group(0)
    assert "<b>" not in raw
    box = html.unescape(re.sub(r"</?(?:span|bdi)[^>]*>", "", raw))
    assert "1 sentence claimed in part" in box
    assert f"Not in a proposed claim: \u201c{rest}.\u201d" in box


def test_an_audited_case_opens_on_the_case_page_and_hands_off_cleanly(app, inputs):
    case = _make_case(app, inputs)
    conn = connect(case.db)
    _add_gold_claims(app, conn)
    _stipulate(app)
    post(app, "/audit/start", next="/run")
    wait(app.jobs.current)  # type: ignore[arg-type]
    assert app.jobs.current.state == "done", app.jobs.current.message  # type: ignore[union-attr]
    # Opening it again lands on the Case page, and the list says what waits.
    r = post(app, "/case/open", case=case.folder.name)
    assert r.header("Location") == "/"
    listed = html.unescape(get(app, "/cases").text)
    assert re.search(r"Audited [A-Z][a-z]{2} \d{1,2}, 20\d\d", listed)
    assert re.search(r"\d+ claims? needs? you", listed)
    setup = words(get(app, "/setup").text)
    assert "Run the full audit again" in setup and "This case is audited." in setup
    assert "This case was audited on" in words(get(app, "/setup", open="run").text)
    # The verdict sign-off is named, with its time, on the claim page and in the report.
    post(app, "/verdict", claim="C05", action="confirm", note="", next="/claim?id=C05")
    page = html.unescape(get(app, "/claim", id="C05").text)
    assert "Verdict confirmed by Test Expert, 20" in page
    assert "spreadsheet row" in page and "not the report's # column" in page
    report = get(app, "/report/read")
    text = html.unescape(report.text)
    assert "Verdict confirmed by Test Expert, 20" in text
    assert "prepared by" in text and "United States v. Petrov (synthetic)" in text
    assert "Save this report (HTML)" in text and "Back to the case" in text
    saved = get(app, "/report", download="1")
    disposition = saved.header("Content-Disposition") or ""
    assert "mabillon-report-united-states-v-petrov-synthetic-" in disposition
    assert "Save this report" not in saved.text  # the saved copy has no screen links


def test_set_up_names_the_half_sentences_the_model_was_not_sent(app, inputs):
    """A half sentence held back from the model is named on the page, not only counted in the
    job's message, and nothing in it is markup."""
    case = _make_case(app, inputs)
    conn = connect(case.db)
    pid, text = conn.execute(
        "SELECT id, text FROM govdoc_paragraphs WHERE text LIKE '%Marc Garage%' LIMIT 1"
    ).fetchone()
    half = "On March 14, 2026, the phone was sent a photograph <b>of the"
    conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = ?", (f"{text} {half}", pid))
    conn.commit()
    app.extractor_for = lambda c: extract.create(
        c, model=FakeModel(name="f", respond=lambda _: json.dumps({"claims": []}))
    )
    post(app, "/claims/propose", next="/setup")
    wait(app.jobs.current)  # type: ignore[arg-type]
    assert "1 half sentence was not sent to the AI" in app.jobs.current.message
    page = get(app, "/setup").text
    raw = re.search(r"<details id='left-out'>.*?</details>", page, re.S).group(0)
    assert "<b>" not in raw
    box = html.unescape(re.sub(r"</?(?:span|bdi)[^>]*>", "", raw))
    assert "1 half sentence not sent to the AI" in box
    assert "<h3>Half sentences not sent to the AI</h3>" in box
    part = box.split("Half sentences not sent to the AI</h3>")[1].split("<h3>")[0]
    assert half in part and "add the claim yourself" in part
