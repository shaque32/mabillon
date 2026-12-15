"""The first-case walk's stand-in (eval/first_case_standin.py) scripts the model from the signed
case01 key: these checks keep it honest when the claims prompt, the filler or the labeler change.
The walk itself runs in a browser in CI (.github/workflows/first-case.yml)."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from core.casework import cases
from core.claims.propose import load_paragraphs, propose_claims
from core.db import connect
from eval import first_case_standin as standin

ACTOR = "expert:Test Expert"


def _import(case: cases.Case, conn, path: Path, kind: str) -> None:  # noqa: ANN001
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


def test_proposes_every_signed_claim_and_fills_and_labels_each(inputs, tmp_path):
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

        ids = standin._gold_ids(conn)
        assert sorted(ids.values()) == sorted(g.claim_id for g in gold)
        assert standin.STANDIN_RUN in standin.components_for(conn, False).model_runs
        filler = standin.filler_for(conn, ids)
        for c in result.claims:
            assert filler(c, None), f"no assumptions for {ids[c.id]}"
    finally:
        conn.close()


def test_a_claim_the_examiner_typed_gets_no_scripted_assumptions(inputs, tmp_path):
    case = cases.create_case(tmp_path / "cases", "Stand-in check (synthetic)", ACTOR)
    conn = connect(case.db)
    try:
        _import(case, conn, inputs / "affidavit.pdf", "govdoc")
        filler = standin.filler_for(conn, standin._gold_ids(conn))

        class Typed:
            id = "claim:typed"
            text = "A claim nobody signed."

        assert filler(Typed(), None) == []
    finally:
        conn.close()
