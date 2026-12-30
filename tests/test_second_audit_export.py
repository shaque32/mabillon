"""Two audits of one claim that make the same assumption with another note: the model filled it in
one, code from the claim's wording in the other. The assumption is stored once, so both audits'
verdicts must quote the stored text, or the case cannot be exported.

Synthetic case01. No model.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from core import pipeline
from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import CODE_MADE_NOTE, TemplateAssumptionBuilder
from core.bundle import export
from core.bundle.verify import FAIL, verify_bundle
from core.review.redecide import redecide
from eval import run_pipeline
from eval.pipeline_fakes import fake_components
from tests.fake_model import FakeModel
from tests.test_affidavit_wording import W, proposal

QUOTE = "yeah he said. what do u have"
CLAIM = f'On March 3, 2026, Daniel Petrov wrote in a message, "{QUOTE}".'
WHO = {"people": ["Daniel Petrov"], "quoted_text": QUOTE}
DAY = W("March 3, 2026", "2026-03-03T00:00", "2026-03-04T00:00")
BY_MODEL = [proposal("sender", **WHO), proposal("record_time", **WHO, window=DAY)]


def _audit(conn, rows: list) -> None:  # noqa: ANN001
    answer = json.dumps({"assumptions": [r.model_dump() for r in rows]})
    filler = LocalAssumptionFiller(
        FakeModel(answer), conn, template="{claim} {paragraph} {templates} {channels}"
    )
    parts = dataclasses.replace(
        fake_components(accept=False), assumptions=TemplateAssumptionBuilder(filler)
    )
    pipeline.run_audit(conn, parts, claim_ids=["C09"])
    conn.commit()


def _texts(conn) -> dict[str, str]:  # noqa: ANN001
    return dict(conn.execute("SELECT id, text FROM assumptions WHERE claim_id = 'C09'"))


def _reasons(conn) -> str:  # noqa: ANN001
    (last,) = conn.execute(
        "SELECT reasons_json FROM verdicts WHERE claim_id = 'C09' ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    return " ".join(json.loads(last))


@pytest.mark.parametrize("model_first", [True, False])
@pytest.mark.parametrize("scope", [(), ("history",), ("all",)])
def test_a_case_audited_twice_exports(tmp_path: Path, model_first: bool, scope: tuple[str, ...]):
    conn = run_pipeline.build_case("case01", tmp_path / "case01.db")
    conn.execute("UPDATE claims SET text = ? WHERE id = 'C09'", (CLAIM,))
    order = [BY_MODEL, []] if model_first else [[], BY_MODEL]
    _audit(conn, order[0])
    first = _texts(conn)
    assert any(t.endswith(CODE_MADE_NOTE) for t in first.values()) is not model_first
    _audit(conn, order[1])
    assert {i: t for i, t in _texts(conn).items() if i in first} == first  # never rewritten
    (sender,) = [i for i in _texts(conn) if ":sender:" in i]  # one row for both audits
    told = _reasons(conn)
    assert f"'{first[sender]}'" in told
    out = tmp_path / "bundle.zip"
    export.export_bundle(conn, out, "expert:Test Expert", counsel_confirmed=True, include=scope)
    assert not [f for f in verify_bundle(out) if f.level == FAIL]
    (again,) = redecide(conn, "expert:Test Expert").decisions
    assert " ".join(again.reasons) == told  # the rules-only run reads the stored text
    conn.close()
