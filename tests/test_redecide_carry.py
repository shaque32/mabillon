"""Re-running the verdicts keeps an expert's confirmation or override when the rules decide the
claim exactly as before, and lets it lapse, named, when they do not (2026-11-04 walkthrough:
"Re-run verdicts" dropped every override and confirmation on other claims)."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from core import pipeline
from core.audit.assumption_filler import FILLER_VERSION
from core.audit.checks import CHECKS
from core.bundle import export
from core.bundle.verify import FAIL, verify_bundle
from core.contracts import EvidenceStatus, Stance, Verdict
from core.review import actions, audit_log
from core.review.redecide import CARRY_ACTION, redecide
from core.review.status import claim_state
from tests.test_report_consistency import EXPERT, START, _build


def _stored(conn, claim_id: str):  # noqa: ANN001, ANN202
    run = pipeline.last_run(conn)
    return pipeline.load_verdict(conn, claim_id, run["run_id"])


@pytest.fixture
def reviewed(tmp_path: Path):  # noqa: ANN201
    conn = _build(tmp_path / "case01.db", START, people_first=True)
    yield conn
    conn.close()


def test_unchanged_claims_keep_the_experts_confirmation_and_override(reviewed, tmp_path):
    conn = reviewed
    before = {c: _stored(conn, c) for c in ("C05", "C07")}
    assert before["C05"].confirmed_by == EXPERT and before["C07"].override_note == "Reads x."
    result = redecide(conn, EXPERT, lambda: START + timedelta(hours=5))
    after = {c: _stored(conn, c) for c in ("C05", "C07")}
    for c in ("C05", "C07"):
        if c in result.carried:
            assert after[c].confirmed_by == EXPERT
            assert after[c].verdict == before[c].verdict
            assert after[c].override_note == before[c].override_note
        else:
            assert c in result.lapsed and after[c].confirmed_by is None
    assert set(result.carried) | set(result.lapsed) >= {"C05", "C07"}
    assert "C07" in result.carried  # nothing C07 rests on changed since its override
    # The returned decisions are the stored ones, so a caller's tally matches the report.
    returned = {d.claim_id: d for d in result.decisions}
    for c in result.carried:
        stored = _stored(conn, c)
        assert returned[c].verdict == stored.verdict
        assert returned[c].confirmed_by == stored.confirmed_by
    (n,) = conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action = ?", (CARRY_ACTION,)
    ).fetchone()
    assert n == len(result.carried)
    assert audit_log.verify_chain(conn)
    path = export.export_bundle(
        conn, tmp_path / "b.zip", EXPERT, counsel_confirmed=True,
        clock=lambda: START + timedelta(hours=6), include="all",
    ).path  # fmt: skip
    fails = [f.detail for f in verify_bundle(path) if f.level == FAIL]
    assert not fails, fails


def test_a_second_rerun_with_no_change_carries_everything(reviewed):
    conn = reviewed
    redecide(conn, EXPERT, lambda: START + timedelta(hours=5))
    second = redecide(conn, EXPERT, lambda: START + timedelta(hours=6))
    assert not second.lapsed
    assert _stored(conn, "C07").verdict == Verdict.CONTRADICTED
    assert _stored(conn, "C07").override_note == "Reads x."


def test_a_claim_whose_verdict_changed_lapses_and_is_named(reviewed):
    conn = reviewed
    redecide(conn, EXPERT, lambda: START + timedelta(hours=5))
    assert _stored(conn, "C05").confirmed_by == EXPERT
    for item in claim_state(conn, "C05").evidence:  # take back the support the expert accepted
        if item.stance == Stance.SUPPORTS and item.status == EvidenceStatus.ACCEPTED:
            actions.decide_evidence(
                conn, item.id, EvidenceStatus.DISMISSED, EXPERT, "Not it.",
                lambda: START + timedelta(hours=6),
            )  # fmt: skip
    result = redecide(conn, EXPERT, lambda: START + timedelta(hours=7))
    assert "C05" in result.lapsed and "C05" not in result.carried
    assert _stored(conn, "C05").confirmed_by is None


def test_a_rerun_of_an_older_audits_checks_says_so(reviewed):
    # CodeRabbit on #391: a check added since the audit never ran, and the re-run cannot run it
    conn = reviewed
    result = redecide(conn, EXPERT)
    assert result.older_checks == ""
    conn.execute("UPDATE pipeline_runs SET rule_version = '0.8.1'")
    said = redecide(conn, EXPERT).older_checks
    assert "made under rules 0.8.1" in said and "only the full audit runs it" in said


def test_a_rerun_says_so_when_only_a_check_or_the_filler_changed(reviewed):
    conn = reviewed
    last = pipeline.last_run(conn)
    run = last.get("evidence_from_run", last["run_id"])
    conn.execute("UPDATE check_results SET check_version = '0.0.1' WHERE check_name = 'sender'")
    assert "older version of the code" in redecide(conn, EXPERT).older_checks
    conn.execute(
        "UPDATE check_results SET check_version = ? WHERE check_name = 'sender'",
        (CHECKS["sender"].version,),
    )
    assert redecide(conn, EXPERT).older_checks == ""
    for version, says in ((FILLER_VERSION, False), ("1", True)):
        conn.execute(
            "INSERT INTO model_runs VALUES (?, ?, 'assumptions', 'm', 'x', '1', NULL, ?, NULL, ?)",
            (f"mr:{version}", run, json.dumps({"code_version": version}), "2026-06-01T00:00:00Z"),
        )
        assert bool(redecide(conn, EXPERT).older_checks) is says


@pytest.mark.parametrize("hold", ("on", "off", "not there yet"))
def test_a_rerun_says_so_when_the_phone_zone_hold_did_not_judge_the_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hold: str
):
    # Claude duet on 471a9643: a result that another zone would change can stand in such an audit
    real, names = pipeline.real_components, pipeline.Components.names

    def components(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        c = real(*args, **kwargs)
        c.zone_hold = hold == "on"
        return c

    def before_the_hold(self):  # noqa: ANN001, ANN202
        return {k: v for k, v in names(self).items() if k != "zone_hold"}

    monkeypatch.setattr(pipeline, "real_components", components)
    if hold == "not there yet":
        monkeypatch.setattr(pipeline.Components, "names", before_the_hold)
    conn = _build(tmp_path / "case01.db", START, people_first=True)
    try:
        assert ("zone_hold" in pipeline.last_run(conn)["components"]) is (hold != "not there yet")
        first, second = redecide(conn, EXPERT), redecide(conn, EXPERT)
        for result in (first, second):  # a re-run of the re-run rests on the same checks
            assert ("older version of the code" in result.older_checks) is (hold != "on")
    finally:
        conn.close()
