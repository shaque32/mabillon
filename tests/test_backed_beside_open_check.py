"""No page and no report says that every part of a claim is backed while a check on a part that has
to be true is still open.

An accepted record covers its part of the claim even when the check on that part settled nothing
(rule 2b), so a claim can read Supported with an open check. Synthetic case01: its stored checks are
reopened one, all or none at a time, its support is accepted by an expert, by counsel or by both,
and the signed rules decide again. No model."""

from __future__ import annotations

import html
import re

import pytest

import eval.run_pipeline as rp
from core import db, pipeline
from core.contracts import CheckOutcome, EvidenceStatus, SupportedBasis, Verdict
from core.report.html import render_report
from core.review.actions import decide_evidence
from core.review.redecide import redecide
from core.review.status import ClaimState, claim_states
from eval.simulated_expert import GoldKey
from tests.test_start_case import get
from ui.app import App

EXAMINER, COUNSEL = "expert:Dana Reyes", "counsel:Ann Lee"
WHO = {"expert": ("expert",), "counsel": ("counsel",), "both": ("expert", "counsel")}


def _text(page: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


@pytest.fixture(scope="module")
def audited(tmp_path_factory):  # noqa: ANN001, ANN201
    path = tmp_path_factory.mktemp("backed") / "case01.db"
    conn = rp.build_case("case01", path)
    gold = GoldKey(rp.load_jsonl(rp.gold_path("case01"), rp.GoldClaim))
    parts = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    pipeline.run_audit(conn, parts)
    conn.commit()
    yield conn
    conn.close()


def _reviewed(conn, who: str) -> None:  # noqa: ANN001
    """Every item that reads as support accepted, by the reviewers in turn. No screen records
    counsel's review yet, so its rows are written here."""
    ids = conn.execute("SELECT id FROM evidence_items WHERE stance = 'supports' ORDER BY id")
    for n, (eid,) in enumerate(ids.fetchall()):
        if WHO[who][n % len(WHO[who])] == "expert":
            decide_evidence(conn, eid, EvidenceStatus.ACCEPTED, EXAMINER, "I read it.")
            continue
        with conn:
            conn.execute(
                "INSERT INTO evidence_reviews (id, evidence_id, seq, reviewer_kind, reviewer, "
                "status, reason, decided_at_utc) VALUES (?, ?, 1, 'counsel', ?, "
                "'counsel_accepted', 'I read it.', '2026-12-24T00:00:00Z')",
                (f"rv:{eid}#1", eid, COUNSEL),
            )


def _reopen(conn, which: str) -> None:  # noqa: ANN001
    """Leave no check, every check, or each claim's first or last check unsettled."""
    pick = {
        "none": "0",
        "all": "1",
        "first": "id IN (SELECT MIN(c.id) FROM check_results c JOIN assumptions a ON a.id = "
        "c.assumption_id WHERE a.is_core GROUP BY a.claim_id)",
        "last": "id IN (SELECT MAX(c.id) FROM check_results c JOIN assumptions a ON a.id = "
        "c.assumption_id WHERE a.is_core GROUP BY a.claim_id)",
    }[which]
    conn.execute(f"UPDATE check_results SET outcome = 'inconclusive' WHERE {pick}")  # noqa: S608


def _open(st: ClaimState) -> int:
    core = {a.id for a in st.assumptions if a.is_core}
    return sum(
        c.assumption_id in core and c.outcome is CheckOutcome.INCONCLUSIVE for c in st.checks
    )


@pytest.mark.parametrize("which", ["none", "first", "last", "all"])
@pytest.mark.parametrize("who", list(WHO))
def test_no_screen_calls_every_part_backed_beside_an_open_check(audited, tmp_path, who, which):
    conn = db.connect(tmp_path / "case01.db")
    audited.backup(conn)
    _reviewed(conn, who)
    with conn:
        _reopen(conn, which)
    redecide(conn, EXAMINER)
    conn.commit()
    app = App(tmp_path / "case01.db", "Dana Reyes", 8765, model_check=None)
    whole = render_report(conn)
    met = {True: 0, False: 0}
    for st in claim_states(conn):
        if st.decision is None or st.decision.verdict is not Verdict.SUPPORTED:
            continue
        is_open = _open(st) > 0
        met[is_open] += 1
        report = whole.split(f'<div class="claim" id="{st.claim.id}">', 1)[1]
        page = get(app, "/claim", id=st.claim.id)
        assert page.status == 200
        for screen in (report.split('<div class="claim"', 1)[0], page.body.decode("utf-8")):
            text = _text(screen)
            backed = re.search(r"[Ee]very part[^.]*\b(?:is backed|passed)\b", text)
            assert bool(backed) is not is_open, (st.claim.id, text)
            assert ("still open, see below." in text) is is_open
            assert bool(re.search(r"checks? (?:is|are) still open: ", text)) is is_open
            if is_open and st.decision.supported_basis is SupportedBasis.COUNSEL_REVIEWED:
                assert "An expert accepted evidence for this claim" not in text
    conn.close()
    assert met[which != "none"] >= 3  # the pair this test is about was there to read
