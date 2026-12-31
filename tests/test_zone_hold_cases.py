"""The phone-zone hold on the cases other tests use, with the question left unanswered.

Those tests (tests/test_demo.py, test_override_checked.py, test_screen_records.py,
test_verdict_override.py, test_simulated_expert.py, test_synthetic_case04/05/06.py) give their
case the examiner's answer "Yes, it kept this zone" at setup, before the audit, as a real case
would have (eval/demo.build_scripted and eval/run_pipeline.run_once). These run the same cases
with nobody answering and check that the hold holds: the results another zone would change
wait, and the claims resting on them stay unproven.
"""

from __future__ import annotations

import contextlib
import io
import sqlite3
from pathlib import Path

import pytest

from core import pipeline
from core.audit import zone_hold
from core.casework import cases
from core.contracts import CheckOutcome, Verdict
from core.db import connect
from eval import demo
from eval import run_pipeline as rp
from tests.untied import WAITS as UNTIED
from ui.app import App, Request

ROOT = Path(__file__).resolve().parents[1]
PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}
CASE01_PHONES = {"dev:item1", "dev:item2"}


def _held(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """Claim id -> the outcomes of its check results that wait on a phone's zone."""
    out: dict[str, set[str]] = {}
    for claim_id, outcome in conn.execute(
        "SELECT a.claim_id, k.outcome FROM check_results k"
        " JOIN assumptions a ON a.id = k.assumption_id WHERE instr(k.detail, ?) > 0",
        (zone_hold.HELD_MARK,),
    ):
        out.setdefault(claim_id, set()).add(outcome)
    return out


def _failed(conn: sqlite3.Connection) -> set[str]:
    return {
        r[0]
        for r in conn.execute(
            "SELECT a.claim_id FROM check_results k JOIN assumptions a ON a.id = k.assumption_id"
            " WHERE k.outcome = 'fail'"
        )
    }


def _verdicts(conn: sqlite3.Connection) -> dict[str, str]:
    run = pipeline.last_run(conn)
    return dict(
        conn.execute(
            "SELECT claim_id, verdict FROM verdicts WHERE pipeline_run_id = ?", (run["run_id"],)
        )
    )


# ---------------------------------------------------------------- the scripted demo


@pytest.fixture(scope="module")
def demo_cases(tmp_path_factory) -> dict[str, tuple[Path, cases.Case]]:
    """The scripted demo built twice: as the script builds it, and with the question unanswered.
    Each is (its cases folder, the case)."""
    built = {}
    for name, answer in (("answered", zone_hold.KEPT), ("unanswered", None)):
        home = demo.cases_dir(tmp_path_factory.mktemp(f"demo-{name}"))
        built[name] = (home, demo.build_scripted(home, zone_answer=answer))
    return built


def test_the_demo_script_answers_kept_for_both_phones_before_its_audit(demo_cases):
    conn = connect(demo_cases["answered"][1].db)
    try:
        given = zone_hold.answers(conn)
        assert set(given) == {did for did, _, _ in zone_hold.asked(conn)} == CASE01_PHONES
        assert {(a.answer, a.actor) for a in given.values()} == {
            (zone_hold.KEPT, demo.ZONE_EXAMINER)
        }
        (last_answer, first_run) = conn.execute(
            "SELECT max(CASE WHEN action = ? THEN seq END),"
            " min(CASE WHEN action = 'pipeline.run' THEN seq END) FROM audit_log",
            (zone_hold.ANSWER_ACTION,),
        ).fetchone()
        assert last_answer < first_run  # answered before the audit, in the hash-chained log
        assert _held(conn) == {}
    finally:
        conn.close()


def test_the_demo_case_screen_shows_the_scripted_answer(demo_cases):
    home, case = demo_cases["answered"]
    app = App(home=home, port=PORT, model_check=None)
    app.open_case(case)
    page = app.handle(Request("GET", "/", {}, dict(HOST))).body.decode()
    assert page.count("Yes, it kept this zone</strong>, answered by") == 2
    assert "Demo examiner (scripted, each phone kept the zone its file states)" in page


def test_the_demo_unanswered_holds_what_another_zone_would_change(demo_cases):
    conn = connect(demo_cases["unanswered"][1].db)
    try:
        assert zone_hold.answers(conn) == {}
        assert {did for did, _, _ in zone_hold.asked(conn)} == CASE01_PHONES
        held = _held(conn)
        # C10 and C11 fail read in New York; C05 and C07 pass there. Each waits.
        assert {"C05", "C07", "C10", "C11"} <= set(held)
        assert all(o == {CheckOutcome.INCONCLUSIVE.value} for o in held.values()), held
        assert not {"C10", "C11"} & _failed(conn)
        # C07 is supported once the phones are said to have kept their zone; here it waits.
        assert _verdicts(conn)["C07"] == Verdict.UNPROVEN.value
    finally:
        conn.close()
    answered = connect(demo_cases["answered"][1].db)
    try:
        assert _verdicts(answered)["C07"] == Verdict.SUPPORTED.value
        assert {"C10", "C11"} <= _failed(answered)
    finally:
        answered.close()


# ---------------------------------------------------------------- case01, the eval gate's case


def test_case01_unanswered_holds_the_time_checks_that_fail_in_its_files_zone(tmp_path):
    with contextlib.redirect_stdout(io.StringIO()):
        preds = rp.run_once(
            "case01",
            "model-free",
            "accept",
            tmp_path,
            Path("eval/probe_draft/case01_assumptions.jsonl"),
            expert="simulated",
            zone_answer=None,
        )
    assert len(preds) == 20
    conn = connect(tmp_path / "case01.db")
    try:
        assert zone_hold.answers(conn) == {}
        failed = _failed(conn)
        # tests/test_simulated_expert.py sees C04, C10, C11 and C14 fail once the phones kept
        # their zone. Unanswered, C10's and C11's fails wait; C04's and C14's do not.
        assert {"C04", "C14"} <= failed
        assert not {"C10", "C11"} & failed
        assert {"C10", "C11"} <= set(_held(conn))
    finally:
        conn.close()


# ---------------------------------------------------------------- case04 to case06


@pytest.mark.parametrize("case", ["case04", "case05", "case06"])
def test_a_synthetic_case_unanswered_holds_c43(case, tmp_path, monkeypatch):
    """The drafted verdicts come back with "kept" answered (tests/test_synthetic_case0N.py).
    Unanswered, C43 waits and stays unproven. In case05, C30's count of twelve in a night the
    clocks went back waits too (read in Africa/Abidjan it would be inconclusive), and rule 2d
    (rules 0.11.0) no longer lets accepted messages carry a number whose count check did not
    pass, so C30 stays unproven until the answer as well. The exact counts in `UNTIED` wait for
    another reason, with or without the answer. Nothing else moves."""
    from eval.synthetic import case04_key, case05_key, case06_key

    key = {"case04": case04_key, "case05": case05_key, "case06": case06_key}[case]
    monkeypatch.chdir(ROOT)
    spec = ROOT / "eval" / "synthetic" / case / "draft_assumptions.jsonl"
    with contextlib.redirect_stdout(io.StringIO()):
        preds = rp.run_once(
            case, "model-free", "accept", tmp_path, spec, "simulated", zone_answer=None
        )
    got = {p.claim_id: p.verdict.value for p in preds}
    want = {c.claim_id: c.verdict for c in key.CLAIMS}
    assert want["C43"] == Verdict.SUPPORTED.value
    waits = ({"C43", "C30"} if case == "case05" else {"C43"}) | UNTIED[case]
    assert {c for c in want if got[c] != want[c]} == waits
    assert {got[c] for c in waits} == {Verdict.UNPROVEN.value}
    assert got["C43"] == Verdict.UNPROVEN.value
    conn = connect(tmp_path / f"{case}.db")
    try:
        assert zone_hold.answers(conn) == {}
        assert "C43" in _held(conn)
    finally:
        conn.close()


# ---------------------------------------------------------------- the eval's one line


def test_the_eval_line_never_runs_the_hidden_case():
    from eval import zone_unanswered

    with pytest.raises(SystemExit, match="hidden"):
        zone_unanswered.main(["--cases", "case02"])


def test_the_eval_line_names_what_it_counts():
    from eval import zone_unanswered

    assert zone_unanswered.LINE.format(
        n=23, m=39, scope=zone_unanswered.scope(["case01", "case03"])
    ) == (
        "With the phone-zone question unanswered: 23 of 39 decided "
        "(case01 before review, case03; model-free, no expert)."
    )
