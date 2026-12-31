"""An expert sets a claim's type back to the model's after code changed it
(core/review/actions.set_type_back): the export and verify-bundle keep working, a change of type
the log does not explain is still caught, and the audit does not use the old verdict's checks.
Synthetic case01 only."""

import json
from datetime import UTC, datetime

import pytest

from core import pipeline
from core.bundle import export
from core.bundle.verify import FAIL, PASS, failed, verify_bundle
from core.claims.left_out import retyped
from core.claims.propose import PROPOSE_ACTION
from core.contracts import ClaimStatus
from core.pipeline import claim_digest
from core.report.html import render_report
from core.review import actions, audit_log
from core.review.actions import ReviewError
from core.review.redecide import redecide
from core.review.status import claim_state
from tests.test_bundle import AT, EXPERT, _edit_row, _export, _fails, _levels, _rewrite
from tests.test_report_consistency import START, _build

LATER = datetime(2026, 10, 21, 12, tzinfo=UTC)


def _retype(conn, was: str, now: str, audited: bool) -> str:  # noqa: ANN001
    """A claim as propose_claims leaves it when code changed its type from `was` to `now`: an
    audited one of case01, or a new one the audit never read."""
    if audited:
        cid = conn.execute(
            "SELECT id FROM claims WHERE claim_type = ? AND status = 'accepted' ORDER BY id", (now,)
        ).fetchone()[0]
    else:
        cid = "claim:new"
        para, run = conn.execute(
            "SELECT c.paragraph_id, r.id FROM claims c, model_runs r LIMIT 1"
        ).fetchone()
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
            " VALUES (?, ?, 'REYES called PETROV before the raid.', ?, 'proposed', ?)",
            (cid, para, now, run),
        )
    with conn:
        audit_log.append(
            conn,
            AT,
            "system:claim-extractor",
            PROPOSE_ACTION,
            {
                "claims": [cid],
                "claim_sha256": {cid: claim_digest(conn, cid)},
                "retyped": [{"claim_id": cid, "from": was, "to": now, "words": "before the raid"}],
            },
        )
    return cid


@pytest.fixture
def case(tmp_path):  # noqa: ANN001, ANN201
    conn = _build(tmp_path / "case01.db", START, people_first=True)
    yield conn
    conn.close()


@pytest.mark.parametrize("then", ["nothing", "accepted", "reworded"])
def test_a_type_set_back_exports_and_verifies(case, tmp_path, then):
    cid = _retype(case, "timing", "event", audited=False)
    actions.set_type_back(case, cid, EXPERT, clock=lambda: AT)
    if then == "accepted":
        actions.set_claim_status(case, cid, ClaimStatus.ACCEPTED, EXPERT, clock=lambda: AT)
    if then == "reworded":
        actions.set_claim_status(case, cid, ClaimStatus.EDITED, EXPERT, "New.", clock=lambda: AT)
    path = _export(case, tmp_path)
    findings = verify_bundle(path)
    assert PASS in _levels(findings, "claims") and not failed(findings), _fails(findings)
    for change in ("event", "count"):  # a later change no log entry explains
        name, edit = _edit_row(
            "claims", lambda r: r["id"] == cid, lambda r, c=change: r.update(claim_type=c)
        )
        findings = verify_bundle(_rewrite(path, tmp_path / "b.zip", name, edit))
        assert FAIL in _levels(findings, "claims"), change


def test_an_unlogged_change_of_type_is_still_caught(case, tmp_path):
    cid = _retype(case, "timing", "event", audited=False)
    with case:
        case.execute("UPDATE claims SET claim_type = 'timing' WHERE id = ?", (cid,))
    path = tmp_path / "b.zip"
    try:
        export.export_bundle(
            case, path, EXPERT, counsel_confirmed=True, clock=lambda: AT, include="all"
        )
    except ReviewError as err:  # the export checks its own bundle and refuses
        assert cid in str(err)
    else:
        assert FAIL in _levels(verify_bundle(path), "claims")


def test_a_logged_change_code_never_made_is_refused_by_verify(case, tmp_path):
    """A claim.type entry counts only where the proposer logged the same change, the other way."""
    cid = _retype(case, "timing", "event", audited=False)
    with case:
        case.execute("UPDATE claims SET claim_type = 'count' WHERE id = ?", (cid,))
        audit_log.append(
            case, AT, EXPERT, "claim.type",
            {"claim_id": cid, "claim_type": "count", "was": "event", "words": "x"},
        )  # fmt: skip
    path = tmp_path / "b.zip"
    try:
        export.export_bundle(
            case, path, EXPERT, counsel_confirmed=True, clock=lambda: AT, include="all"
        )
    except ReviewError as err:
        assert cid in str(err)
    else:
        assert FAIL in _levels(verify_bundle(path), "claims")


def test_set_back_after_the_audit_the_verdict_still_verifies_and_waits_for_a_full_audit(
    case, tmp_path
):
    """The stored verdict was decided on the type code gave. verify-bundle decides it again on that
    type, and a rules-only re-run never decides on assumptions built for another type."""
    cid = _retype(case, "communication", "content_meaning", audited=True)
    assert not claim_state(case, cid).edited_after_run
    actions.set_type_back(case, cid, EXPERT, clock=lambda: LATER)
    st = claim_state(case, cid)
    assert st.stale and st.type_changed
    assert (0, "Claim type changed after the audit. Run the full audit again.") in st.needs()
    findings = verify_bundle(_export(case, tmp_path))
    assert not failed(findings), _fails(findings)
    assert "type changed after the audit" in redecide(case, EXPERT).skipped[cid]


def test_a_claim_reworded_and_set_back_after_the_audit_says_both(case):
    """An examiner who rewords a claim and then sets its type back, as the page advises, changed
    two things: the assumptions on screen come from the old words and the old type."""
    cid = _retype(case, "communication", "content_meaning", audited=True)
    text = claim_state(case, cid).claim.text
    edited = ClaimStatus.EDITED
    actions.set_claim_status(
        case, cid, edited, EXPERT, text=f"{text[:-1]} again.", clock=lambda: LATER
    )
    assert claim_state(case, cid).changed == "text"
    actions.set_type_back(case, cid, EXPERT, clock=lambda: LATER)
    st = claim_state(case, cid)
    said = "Claim text and type changed after the audit. Run the full audit again."
    assert (0, said) in st.needs()
    assert "The claim text and type changed after this audit." in render_report(case)


def test_what_is_refused(case):
    cid = _retype(case, "timing", "event", audited=False)
    other = case.execute("SELECT id FROM claims WHERE id != ? LIMIT 1", (cid,)).fetchone()[0]
    stored = case.execute("SELECT * FROM claims ORDER BY id").fetchall()
    with pytest.raises(ReviewError, match="did not change this claim's type"):
        actions.set_type_back(case, other, EXPERT)
    with pytest.raises(ReviewError, match="no claim"):
        actions.set_type_back(case, "claim:none", EXPERT)
    with pytest.raises(ReviewError):
        actions.set_type_back(case, cid, "system:claim-extractor")
    run = pipeline.last_run(case)["run_id"]
    case.execute("UPDATE pipeline_runs SET status = 'running' WHERE id = ?", (run,))
    with pytest.raises(ReviewError, match="audit is running"):
        actions.set_type_back(case, cid, EXPERT)
    case.execute("UPDATE pipeline_runs SET status = 'completed' WHERE id = ?", (run,))
    assert case.execute("SELECT * FROM claims ORDER BY id").fetchall() == stored
    actions.set_type_back(case, cid, EXPERT)
    assert retyped(case)[cid].back_by == EXPERT
    with pytest.raises(ReviewError, match="already timing"):  # one step, one way
        actions.set_type_back(case, cid, EXPERT)
    entry = case.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'claim.type'"
    ).fetchall()
    assert len(entry) == 1
    assert json.loads(entry[0][0])["claim_type"] == "timing"


def test_a_claim_stored_again_without_a_change_forgets_the_old_one(case, tmp_path):
    """Its file was removed and added again: the later proposal gives the same id, and its type
    was the model's own that time."""
    cid = _retype(case, "timing", "event", audited=False)
    with case:
        audit_log.append(
            case, AT, "system:claim-extractor", PROPOSE_ACTION,
            {"claims": [cid], "claim_sha256": {cid: claim_digest(case, cid)}, "retyped": []},
        )  # fmt: skip
        case.execute("UPDATE claims SET claim_type = 'timing' WHERE id = ?", (cid,))
        audit_log.append(
            case, AT, EXPERT, "claim.type",
            {"claim_id": cid, "claim_type": "timing", "was": "event", "words": "before the raid"},
        )  # fmt: skip
    path = tmp_path / "b.zip"
    try:
        export.export_bundle(
            case, path, EXPERT, counsel_confirmed=True, clock=lambda: AT, include="all"
        )
    except ReviewError as err:
        assert cid in str(err)
    else:
        assert FAIL in _levels(verify_bundle(path), "claims")
