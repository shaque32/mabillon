"""A real Mabillon screen with stand-ins for the model, for the scripted first-case walk.

`packaging/first_case_ui.py` walks a first-time examiner's first case in a real browser: a new
encrypted case, three imports, claims proposed and accepted, phone owners, cloud AI set up, the
audit, one claim reviewed and the report. A real audit needs the 9 GB local model or a paid cloud
call, so CI runs that walk against this server instead: the product's own screen (ui/app.py,
ui/server.py, the screen key) on a cases folder of its own, where only the model's answers are
scripted. Synthetic case01 only; nothing here is used by the product.

- Claim proposal: a FakeModel answers the signed claims prompt with the signed case01 claims of
  the paragraph the prompt carries (eval/gold/case01/gold.jsonl), quoting the sentence each one
  comes from as its span, so the product's own checks on the span run.
- Assumptions: the signed case01 sheet (eval/gold/case01/assumptions.jsonl), matched to each
  proposed claim by its text. A claim the examiner edited or typed gets none.
- Evidence labels: the demo's scripted labeler (eval/demo.py ScriptedLabeler), keyed by the same
  text match, with this server's own model run so the report names the stand-in.
- Everything else is real: imports with SHA-256 and read-only copies, encryption and the recovery
  key, the cloud AI setup form and its sealed key, retrieval, checks, the quote check, the
  verdict rules, the hash-chained audit log and the report.

The cloud model is never called: the stand-ins replace it as they replace the local one, so the
cloud key the walk types is a dummy and no request leaves this computer.

    python -m eval.first_case_standin --home /tmp/fc/cases --inputs /tmp/fc/inputs --port 8770

writes the walk's input files (affidavit.pdf, the two phone reports, owners.json), serves the
screen on 127.0.0.1 and saves its screen key where `mabillon serve` does (~/.mabillon/screen).
With --cloud-pause-after N the first audit loses the cloud model after N labels, so the walk
sees the pause and resumes. `--inputs-only` writes the input files and stops: the pack a human
tester gets (docs/validation/first-case-test.md).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from http.server import HTTPServer
from pathlib import Path
from types import SimpleNamespace

from core import pipeline
from core.audit._llm_json import CloudPaused
from core.audit.assumptions import Filler, Proposal, Template
from core.claims import extract
from core.claims.propose import load_paragraphs
from core.contracts import Assumption, Claim, EvidenceCandidate, GoldClaim, ModelRun, StanceLabel
from core.llm import cloud as cloud_llm
from core.llm.runtime import FakeModel
from eval import run_pipeline
from eval.demo import ScriptedLabeler
from eval.pipeline_fakes import FakeReviewer
from eval.run_eval import load_jsonl

CASE = "case01"
GOLD_FILE = Path("eval/gold/case01/gold.jsonl")
SHEET = Path("eval/gold/case01/assumptions.jsonl")

STANDIN_RUN = ModelRun(
    id="mr:first-case-standin-labels",
    purpose="stance",
    model_name="first-case walk stand-in (scripted from the signed case01 answer key, no model)",
    model_sha256="0" * 64,
    prompt_version="none",
    params={"first_case_standin": True},
    seed=0,
    started_at_utc=datetime(2026, 12, 15, tzinfo=UTC),
)


def load_gold() -> list[GoldClaim]:
    return load_jsonl(GOLD_FILE, GoldClaim)


def write_inputs(folder: Path) -> dict[str, Path]:
    """The files the walk uploads, as an examiner would have them: the affidavit as a PDF and
    the two phone reports, plus owners.json (device label -> owner) for the owners step."""
    folder.mkdir(parents=True, exist_ok=True)
    meta = run_pipeline.ensure_reports(CASE)
    out: dict[str, Path] = {}
    for s in meta["sources"]:
        src = run_pipeline.synthetic_dir(CASE) / s["file"]
        out[s["source_id"]] = Path(shutil.copyfile(src, folder / src.name))
    out["affidavit"] = run_pipeline.render_affidavit_pdf(CASE, folder / "affidavit.pdf")
    owners = {d["source_id"]: d["owner"] for d in meta["devices"]}
    (folder / "owners.json").write_text(json.dumps(owners, indent=2), encoding="utf-8")
    return out


def _gold_by_paragraph(conn: sqlite3.Connection, gold: list[GoldClaim]) -> dict[str, list]:
    paras = load_paragraphs(conn)
    by_para: dict[str, list[GoldClaim]] = {}
    for g in gold:
        by_para.setdefault(run_pipeline.paragraph_for(paras, g).id, []).append(g)
    texts = [p.text for p in paras if p.text.strip()]
    # The prompt carries a paragraph's text, not its id, so each text must name one paragraph.
    if len(set(texts)) != len(texts):
        raise ValueError("two paragraphs share their text; the stand-in cannot tell them apart")
    return {p.text: by_para.get(p.id, []) for p in paras if p.text.strip()}


def _span(paragraph: str, claim: str) -> str:
    """The paragraph's own sentence that shares the most words with the claim, verbatim."""
    words = set(claim.split())
    sentences = re.split(r"(?<=\.)\s+(?=[A-Z@])", paragraph)
    return max(sentences, key=lambda sentence: len(words & set(sentence.split())))


def extractor_for(conn: sqlite3.Connection) -> object:
    """The product's claim extractor on a FakeModel that answers with the signed claims."""
    by_text = _gold_by_paragraph(conn, load_gold())

    def respond(prompt: str) -> str:
        hits = [t for t in by_text if t in prompt]
        if not hits:
            return json.dumps({"claims": []})
        text = max(hits, key=len)  # the paragraph the prompt carries, not a shorter one inside it
        claims = [
            {"text": g.text, "claim_type": g.claim_type.value, "span": _span(text, g.text)}
            for g in by_text[text]
        ]
        return json.dumps({"claims": claims})

    return extract.create(conn, model=FakeModel(name="first-case-standin-claims", respond=respond))


def _gold_ids(conn: sqlite3.Connection) -> dict[str, str]:
    """Each claim the stand-in proposed whose text is still a signed claim's text -> that signed
    claim's id. A claim the examiner typed (no model run) gets none, even with the same text."""
    by_text = {g.text: g.claim_id for g in load_gold()}
    rows = conn.execute("SELECT id, text FROM claims WHERE model_run_id IS NOT NULL").fetchall()
    return {cid: by_text[text] for cid, text in rows if text in by_text}


# --cloud-pause-after N: the first audit loses the cloud model after N labels, once per server,
# the way core/audit/_local_model.py pauses a case when Anthropic stops answering.
PAUSE = {"after": 0, "labels": 0, "done": False}


class _Labeler:
    """The demo's scripted labels (eval/demo.py ScriptedLabeler), asked under the signed claim
    id each case claim matches, so its signed key and its authorship doubts both apply. The
    demo's agent claims are not proposed here, so their labels never come up."""

    def __init__(self, conn: sqlite3.Connection, ids: dict[str, str]) -> None:
        self.ids = ids
        self.inner = ScriptedLabeler(conn, {g.claim_id: g for g in load_gold()})

    def label(self, assumption: Assumption, candidate: EvidenceCandidate) -> StanceLabel:
        if PAUSE["after"] and not PAUSE["done"]:
            PAUSE["labels"] += 1
            if PAUSE["labels"] > PAUSE["after"]:
                PAUSE["done"] = True
                raise CloudPaused("the cloud model stopped answering (stand-in: connection lost)")
        gid = self.ids.get(assumption.claim_id)
        asked = SimpleNamespace(
            id=assumption.id, claim_id=gid or "", template_id=assumption.template_id
        )
        out = self.inner.label(asked, candidate)  # type: ignore[arg-type]
        why = out.rationale.replace("Demo label", "Stand-in label", 1)
        return out.model_copy(update={"model_run_id": STANDIN_RUN.id, "rationale": why})


def filler_for(conn: sqlite3.Connection, ids: dict[str, str]) -> Filler:
    """The signed case01 sheet's assumptions for each case claim that matches a signed claim;
    none for a claim the examiner edited or typed."""
    sheet = run_pipeline.spec_filler(SHEET, conn)

    def filler(claim: Claim, allowed: list[Template]) -> list[Proposal]:
        gid = ids.get(claim.id)
        return list(sheet(SimpleNamespace(id=gid), allowed)) if gid else []

    return filler


def components_for(conn: sqlite3.Connection, ai_review: bool, **_: object) -> pipeline.Components:
    ids = _gold_ids(conn)
    filler = filler_for(conn, ids)
    comps = pipeline.real_components(
        conn,
        replace={"labeler": _Labeler(conn, ids), "reviewer": FakeReviewer(False)},
        filler=filler,
    )
    comps.reviewable = lambda item: False  # no AI reviewer: the examiner decides
    comps.model_runs = (*comps.model_runs, STANDIN_RUN)
    return comps


def make_server(home: Path, port: int) -> HTTPServer:
    """The product's screen server on home, with the stand-ins. Its cloud settings are a file
    beside home, never this machine's ~/.mabillon/cloud.json, so a key saved there is not used."""
    from ui import server as ui_server
    from ui.app import App

    if cloud_llm.key_from_environment():
        raise SystemExit(
            f"{cloud_llm.key_env_in_use()} is set; unset it for the walk, which must save its own "
            "dummy key through the screen"
        )
    srv = ui_server.make_server(home=home, port=port)
    app: App = srv.app  # type: ignore[attr-defined]
    app.cloud_config = home.parent / "first-case-cloud.json"
    app.components_for = components_for
    app.extractor_for = extractor_for
    app.model_check = None  # the walk sets the case up for cloud AI, which checks no local model
    return srv


def main(argv: list[str] | None = None) -> int:
    from ui import screen_key
    from ui.server import launch_url

    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--home", type=Path, help="a new, empty cases folder")
    p.add_argument("--inputs", type=Path, required=True, help="where to write the walk's files")
    p.add_argument("--port", type=int, default=8770)
    p.add_argument(
        "--cloud-pause-after",
        type=int,
        default=0,
        metavar="N",
        help="the first audit loses the cloud model after N labels (0: never)",
    )
    p.add_argument(
        "--inputs-only",
        action="store_true",
        help="only write the input files (the human first-case test's pack), then stop",
    )
    a = p.parse_args(argv)
    if a.inputs_only:
        write_inputs(a.inputs)
        print(f"first-case inputs (synthetic case01) in {a.inputs}")
        return 0
    if a.home is None:
        p.error("--home is required unless --inputs-only")
    PAUSE["after"] = a.cloud_pause_after
    if a.home.exists() and any(a.home.iterdir()):
        raise SystemExit(f"{a.home} is not empty; the walk starts from no cases")
    a.home.mkdir(parents=True, exist_ok=True)
    write_inputs(a.inputs)
    srv = make_server(a.home, a.port)
    screen_key.write_key(srv.key)  # type: ignore[attr-defined]
    print(f"first-case stand-in: {launch_url(srv)}", flush=True)
    print(f"  cases in {a.home}; inputs in {a.inputs}; synthetic case01, no model", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        screen_key.remove_key(srv.key)  # type: ignore[attr-defined]
    return 0


if __name__ == "__main__":
    sys.exit(main())
