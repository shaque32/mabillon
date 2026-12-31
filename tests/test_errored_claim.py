"""One claim whose words make Mabillon's own code fail never stops the audit (V-f)."""

from __future__ import annotations

import sqlite3

import pytest

from core import pipeline
from core.audit._llm_json import CallRecorder, ModelUnavailable
from core.contracts import ModelCallOutcome, Verdict
from core.support import errors
from tests.test_pipeline import _clock, built_case, comps, conn  # noqa: F401


class _Fails:
    """The case's own part, raising on one claim."""

    def __init__(self, inner, claim_id: str, error: Exception, method: str):
        self.inner, self.claim_id, self.error, self.method = inner, claim_id, error, method

    def __getattr__(self, name: str):
        got = getattr(self.inner, name)
        if name != self.method:
            return got

        def call(x, *args, **kw):
            if getattr(x, "claim_id", x.id) == self.claim_id:
                raise self.error
            return got(x, *args, **kw)

        return call


WHERE = {
    "reading the claim": ("assumptions", "build"),
    "a check": ("checks", "run"),
    "looking records up": ("retriever", "retrieve"),
}


def _run(conn: sqlite3.Connection, where: str, error: Exception):  # noqa: F811
    c = comps()
    part, method = WHERE[where]
    if part == "checks":
        c.checks = [_Fails(x, "C02", error, method) for x in c.checks]
    else:
        setattr(c, part, _Fails(getattr(c, part), "C02", error, method))
    return pipeline.run_audit(conn, c, clock=_clock, claim_ids=["C01", "C02", "C03"])


@pytest.mark.parametrize("where", sorted(WHERE))
@pytest.mark.parametrize("error", [ValueError("October"), KeyError("x"), RecursionError()])
def test_a_claim_that_raises_ends_not_tested_and_the_others_get_their_verdicts(
    conn: sqlite3.Connection,  # noqa: F811
    where: str,
    error: Exception,
) -> None:
    alone = pipeline.run_audit(conn, comps(), clock=_clock, claim_ids=["C01", "C03"])
    result = _run(conn, where, error)
    assert [d.claim_id for d in result.decisions] == ["C01", "C02", "C03"]
    got = {d.claim_id: d.verdict for d in result.decisions}
    assert got["C02"] is Verdict.UNPROVEN
    assert {d.claim_id: d.verdict for d in alone.decisions} == {
        k: v for k, v in got.items() if k != "C02"
    }
    why = result.not_tested["C02"]
    assert why.startswith(pipeline.ERRORED)
    assert why.endswith(f"Refused: the code stopped with {type(error).__name__}.")
    assert "October" not in why  # an error's own words may quote the case
    assert result.manifest["C02"] == {"assumptions": [], "checks": [], "evidence": []}
    assert errors.recent()[-1].where == "audit"
    status = conn.execute(
        "SELECT status FROM pipeline_runs WHERE id = ?", (result.run_id,)
    ).fetchone()[0]
    assert status == "completed"


class _Asks:
    """A part that asks a model once for each claim it reads, as the assumption filler does."""

    def __init__(self, inner, run_id: str):
        self.inner, self.run_id, self.recorder = inner, run_id, CallRecorder(clock=_clock)

    def build(self, claim, *args, **kw):
        self.recorder.record(self.run_id, (claim.id,), "a prompt", "{}", ModelCallOutcome.OK)
        return self.inner.build(claim, *args, **kw)


@pytest.mark.parametrize("where", ["reading the claim", "the rule"])
def test_what_a_failed_claim_had_written_is_taken_back_but_its_model_calls_stay(
    conn,  # noqa: F811
    where: str,
) -> None:
    """The rule step comes last, after the claim's rows are written."""
    c = comps()
    rule, seen = c.rule, []

    def once(claim, assumptions, *args, **kw):
        seen.append(claim.id)
        if len(seen) == 1:
            raise TypeError
        return rule(claim, assumptions, *args, **kw)

    run = comps().model_runs[0].model_copy(update={"id": "mr:asks"})
    if where == "the rule":
        c.rule = once
    else:
        c.assumptions = _Fails(c.assumptions, "C01", TypeError(), "build")
    c.assumptions = _Asks(c.assumptions, run.id)
    c.model_runs, c.recorders = (*c.model_runs, run), (c.assumptions,)
    result = pipeline.run_audit(conn, c, clock=_clock, claim_ids=["C01"])
    assert result.not_tested["C01"].startswith(pipeline.ERRORED)
    assert conn.execute("SELECT COUNT(*) FROM evidence_items").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM check_results").fetchone()[0] == 0
    assert result.stored_items == 0
    (asked,) = c.assumptions.recorder.calls
    kept = "SELECT id, prompt FROM model_calls WHERE model_run_id = 'mr:asks'"
    assert [tuple(x) for x in conn.execute(kept)] == [(asked.id, "a prompt")]
    full = pipeline.run_audit(conn, comps(), clock=_clock, claim_ids=["C01"])
    assert full.stored_items > 0
    assert [tuple(x) for x in conn.execute(kept)] == [(asked.id, "a prompt")]


def test_a_model_that_stops_answering_still_stops_the_run(conn) -> None:  # noqa: F811
    with pytest.raises(ModelUnavailable):
        _run(conn, "reading the claim", ModelUnavailable("gone"))
    with pytest.raises(sqlite3.OperationalError):
        _run(conn, "a check", sqlite3.OperationalError("disk I/O error"))
