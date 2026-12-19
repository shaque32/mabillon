"""The first-case walk's stand-in (eval/first_case_standin.py) scripts the model from the signed
case01 key: these checks keep it honest when the claims prompt, the filler or the labeler change.
The walk itself runs in a browser in CI (.github/workflows/first-case.yml)."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.casework import cases
from core.claims.propose import load_paragraphs, propose_claims
from core.contracts import Stance
from core.db import connect
from core.review import actions
from eval import first_case_standin as standin

ACTOR = "expert:Test Expert"


def _import(case: cases.Case, conn: sqlite3.Connection, path: Path, kind: str) -> None:
    upload = cases.upload_path(case)
    shutil.copyfile(path, upload)
    sha = hashlib.sha256(upload.read_bytes()).hexdigest()
    cases.import_upload(case, conn, upload, sha, path.name, kind, ACTOR)


@pytest.fixture(scope="module")
def inputs(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("inputs")
    standin.write_inputs(folder)
    return folder


def test_inputs_are_the_synthetic_case01_files(inputs):
    names = sorted(p.name for p in inputs.iterdir())
    assert names == ["affidavit.pdf", "item1.xlsx", "item2.xlsx", "owners.json"]
    owners = json.loads((inputs / "owners.json").read_text(encoding="utf-8"))
    assert set(owners) == {"item1", "item2"} and all(owners.values())


def test_proposes_every_signed_claim_then_fills_and_labels_from_the_key(inputs, tmp_path):
    case = cases.create_case(tmp_path / "cases", "Stand-in check (synthetic)", ACTOR)
    conn = connect(case.db)
    try:
        _import(case, conn, inputs / "affidavit.pdf", "govdoc")
        for r in ("item1.xlsx", "item2.xlsx"):
            _import(case, conn, inputs / r, "report")
        result = propose_claims(conn, standin.extractor_for(conn), load_paragraphs(conn))
        gold = standin.load_gold()
        # The product's own span check ran and kept every scripted claim.
        assert not result.drops
        assert sorted(c.text for c in result.claims) == sorted(g.text for g in gold)
        # The CI walks pass --claims 20 (first-case.yml, clean-install.yml,
        # windows-installer.yml): change them with the signed key.
        assert len(gold) == 20

        ids = standin._gold_ids(conn)
        assert sorted(ids.values()) == sorted(g.claim_id for g in gold)
        assert standin.STANDIN_RUN in standin.components_for(conn, False).model_runs
        filler = standin.filler_for(conn, ids)
        for c in result.claims:
            assert filler(c, []), f"no assumptions for {ids[c.id]}"

        # Labels follow the signed key: C01's key record supports it, under the stand-in's run.
        c01 = next(cid for cid, gid in ids.items() if gid == "C01")
        key = next(g for g in gold if g.claim_id == "C01").key_evidence[0]
        labeler = standin._Labeler(conn, ids)
        asm = SimpleNamespace(id="asm:test", claim_id=c01, template_id="contact")
        label = labeler.label(asm, SimpleNamespace(record_id=key))
        assert label.stance == Stance.SUPPORTS
        assert label.model_run_id == standin.STANDIN_RUN.id
        assert label.rationale.startswith("Stand-in label")
        # The demo's authorship doubt on C16 applies under the signed id too.
        c16 = next(cid for cid, gid in ids.items() if gid == "C16")
        asm = SimpleNamespace(id="asm:test16", claim_id=c16, template_id="authorship")
        doubt = labeler.label(asm, SimpleNamespace(record_id="msg:item1:Chats!1026"))
        assert doubt.stance == Stance.COMPLICATES
    finally:
        conn.close()


def test_a_claim_the_examiner_typed_gets_no_scripted_assumptions(inputs, tmp_path):
    case = cases.create_case(tmp_path / "cases", "Stand-in check (synthetic)", ACTOR)
    conn = connect(case.db)
    try:
        _import(case, conn, inputs / "affidavit.pdf", "govdoc")
        # Typed by the examiner with a signed claim's exact text: still no scripted answers.
        c01 = next(g for g in standin.load_gold() if g.claim_id == "C01")
        para = load_paragraphs(conn)[0].id
        actions.add_claim(conn, "claim:typed", para, c01.text, c01.claim_type, ACTOR)
        ids = standin._gold_ids(conn)
        assert "claim:typed" not in ids
        filler = standin.filler_for(conn, ids)
        assert filler(SimpleNamespace(id="claim:typed", text=c01.text), []) == []
    finally:
        conn.close()
