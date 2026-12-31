"""Rule 3e' (rules 0.10.0) with one side's messages only: a reviewer's acceptance can carry the
claim while its count of a message each way never passed. The page and the report say so.

Synthetic case01 only, its claim C12 edited here; no model."""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime

import pytest

import eval.run_pipeline as rp
from core import pipeline
from core.audit.assumptions import Proposal, local_window
from core.audit.invariants import check_report_text
from core.contracts import CheckOutcome, ClaimStatus, EvidenceStatus, Stance, Verdict
from core.report.html import render_report
from core.review.actions import decide_evidence, set_claim_status
from core.review.redecide import redecide
from core.review.status import claim_state
from eval.pipeline_fakes import FAKE_REVIEW_RUN, FAKE_STANCE_RUN, FakeReviewer, PhraseLabeler
from tests.test_start_case import get
from ui.app import App

EXAMINER, COUNSEL = "expert:Dana Reyes", "counsel:Ann Lee"
PETROV = "person:dev:item1:owner"
REYES = "acct:item1:SMS:+12125550122"
MARCH = local_window(datetime(2026, 3, 1), datetime(2026, 4, 1), "America/New_York", "March 2026")
TEXT = "In March 2026, PETROV and REYES exchanged messages."
OPEN = "Still open: the count of a message from each side."


class _Supports(PhraseLabeler):
    """Reads every record it is shown as support, as an eager model may."""

    def label(self, assumption, candidate):  # noqa: ANN001, ANN201
        return super().label(assumption, candidate).model_copy(update={"stance": Stance.SUPPORTS})


def _rows() -> list[Proposal]:
    return [
        Proposal(
            "message_count",
            {
                "person_ids": [PETROV],
                "account_ids": [REYES],
                "device_ids": ["dev:item1"],
                "window": MARCH,
                "expected_count": 2,
                "count_op": "ge",
                "each_way": True,
            },
        )
    ]


def _case(folder, sides: int):  # noqa: ANN001, ANN202
    conn = rp.build_case("case01", folder / "case01.db")
    if sides == 1:  # REYES's messages are not on this phone
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF")
        gone = conn.execute("DELETE FROM messages WHERE sender_account_id = ?", (REYES,)).rowcount
        assert gone > 0
        conn.commit()
        conn.execute("PRAGMA foreign_keys = ON")
    set_claim_status(conn, "C12", ClaimStatus.EDITED, EXAMINER, text=TEXT)
    comps = pipeline.real_components(
        conn,
        replace={"labeler": _Supports(), "reviewer": FakeReviewer(False)},
        filler=lambda claim, _allowed: _rows(),
    )
    comps.reviewable = lambda item: False
    comps.model_runs = (*comps.model_runs, FAKE_STANCE_RUN, FAKE_REVIEW_RUN)
    pipeline.run_audit(conn, comps, claim_ids=["C12"])
    return conn


def _accept_one(conn, actor: str):  # noqa: ANN001, ANN202
    item = claim_state(conn, "C12").evidence[0]
    if actor == EXAMINER:
        decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, actor, "I read it.")
    else:  # no screen records counsel's review yet, so its row is written here
        with conn:
            conn.execute(
                "INSERT INTO evidence_reviews (id, evidence_id, seq, reviewer_kind, reviewer, "
                "status, reason, decided_at_utc) VALUES (?, ?, 1, 'counsel', ?, "
                "'counsel_accepted', 'I read it.', ?)",
                # now, for a review from before the claim's words changed is of the old words
                (f"rv:{item.id}#1", item.id, actor, datetime.now(UTC).isoformat()),
            )
    redecide(conn, EXAMINER)
    conn.commit()
    return claim_state(conn, "C12")


def _screens(conn, db) -> list[str]:  # noqa: ANN001
    """The claim's part of the report and its page, as a reader sees them."""
    report = render_report(conn).split('<div class="claim" id="C12">', 1)[1]
    page = get(App(db, "Dana Reyes", 8765, model_check=None), "/claim", id="C12")
    assert page.status == 200
    out = [report.split('<div class="claim"', 1)[0], page.body.decode("utf-8")]
    for text in out:
        check_report_text(text)
    return [html.unescape(re.sub(r"<[^>]+>", "", t)) for t in out]


@pytest.mark.parametrize(
    "actor, who", [(EXAMINER, "an expert accepted"), (COUNSEL, "counsel accepted")]
)
def test_one_accepted_message_leaves_the_two_way_count_open_and_both_screens_say_so(
    tmp_path, actor, who
):
    conn = _case(tmp_path, sides=1)
    before = claim_state(conn, "C12")
    assert [c.outcome for c in before.checks] == [CheckOutcome.INCONCLUSIVE]
    assert before.decision.verdict is Verdict.UNPROVEN
    assert not any(OPEN in text for text in _screens(conn, tmp_path / "case01.db"))
    after = _accept_one(conn, actor)
    assert after.decision.verdict is Verdict.SUPPORTED  # rule 2, as for every count
    for text in _screens(conn, tmp_path / "case01.db"):
        assert text.count(OPEN) == 1
        said = text.split(OPEN, 1)[1][:700]
        assert "do not show a message from each side" in said
        assert "does not mean one was never sent" in said
        assert f"rests on the evidence {who}, not on this count" in said
    conn.close()


def test_a_two_way_count_that_passed_is_not_called_open(tmp_path):
    conn = _case(tmp_path, sides=2)
    assert [c.outcome for c in claim_state(conn, "C12").checks] == [CheckOutcome.PASS]
    after = _accept_one(conn, EXAMINER)
    assert after.decision.verdict is Verdict.SUPPORTED
    assert not any(OPEN in text for text in _screens(conn, tmp_path / "case01.db"))
    conn.close()
