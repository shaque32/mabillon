"""A claim dated by an event its document names keeps its type (core/claims/safe_type.py): here the
audit's side of that. Whatever the model answers, and whether or not the examiner entered the
event's day, code alone never makes such a claim SUPPORTED: the event stays a core assumption for
a person. Real path on case03 (synthetic data only)."""

import json

import pytest

from core.claims.safe_type import defined_labels, rests_outside
from core.contracts import CheckOutcome, ClaimType, Verdict
from core.review import actions
from eval import run_pipeline as rp
from tests.test_call_direction_words import ROOT, _audit, _row
from tests.test_fill_weekday_zone_app import Q

TIES = {
    "NIGHT_OF": "On the night of the SEARCH",
    "NIGHT_BEFORE": "On the night before the SEARCH",
    "SATURDAY_BEFORE": "On the Saturday before the SEARCH",
    "DAYS_BEFORE": "In the ten days before the SEARCH",
    "HOUR_AFTER": "Within an hour after the SEARCH",
    "DURING": "During the SEARCH",
    "BEFORE": "Before the SEARCH",
    "WEEK": "In the week before the SEARCH began",
    "WHOLE_DAYS": "Seven days before the SEARCH",
    "DATED_TOO": "On March 7, 2026, the week before the SEARCH",
}
# true to the records but for the tie: ORLOV sent DIAZ this text on March 7, 2026
TEXTS = {k: f'{tie}, ORLOV texted DIAZ "{Q}".' for k, tie in TIES.items()}


def _rows(tie: str | None) -> list[dict]:
    sent = dict(channels=["SMS"], quoted_text=Q)
    rows = [_row("sender", people=["ORLOV"], **sent)]
    if tie:
        day = {"as_written": tie, "start": "2026-03-07T00:00", "end": "2026-03-07T23:59",
               "zone": "phone"}  # fmt: skip
        rows.append(_row("record_time", people=["ORLOV", "DIAZ"], window=day, **sent))
    return rows


@pytest.fixture(scope="module")
def case03(tmp_path_factory):
    out = tmp_path_factory.mktemp("case03")
    lines = (ROOT / "eval/gold/case03/gold.jsonl").read_text("utf-8").splitlines()
    base = next(g for g in map(json.loads, lines) if g["claim_id"] == "C03")
    path = out / "gold.jsonl"
    texts = {**TEXTS, "CONTROL": f'On March 7, 2026, ORLOV texted DIAZ "{Q}".'}
    path.write_text(
        "".join(json.dumps({**base, "claim_id": k, "text": v}) + "\n" for k, v in texts.items()),
        "utf-8",
    )
    saved, rp.gold_path = rp.gold_path, lambda case: path
    try:
        conn = rp.build_case("case03", out / "case03.db")
    finally:
        rp.gold_path = saved
    yield conn
    conn.close()


def test_the_control_is_supported_by_its_checks_alone(case03):
    _, _, decision = _audit(case03, "CONTROL", _rows("On March 7, 2026"))
    assert decision.verdict is Verdict.SUPPORTED


@pytest.mark.parametrize("claim_id", sorted(TIES))
@pytest.mark.parametrize("model", ["no time row", "the tie", "a date"])
def test_with_no_day_entered_the_checks_alone_never_support_it(case03, claim_id, model):
    labels = defined_labels(t for (t,) in case03.execute("SELECT text FROM govdoc_paragraphs"))
    assert "SEARCH" in labels
    assert rests_outside(TEXTS[claim_id], ClaimType.COMMUNICATION, labels) is None
    tie = {"no time row": None, "the tie": TIES[claim_id], "a date": "On March 7, 2026"}[model]
    made, _, decision = _audit(case03, claim_id, _rows(tie))
    assert decision.verdict is Verdict.UNPROVEN, [a.text for a in made]


@pytest.mark.parametrize("claim_id", sorted(TIES))
def test_with_the_day_entered_a_person_still_settles_it(case03, claim_id):
    pid, text = case03.execute(
        "SELECT id, text FROM govdoc_paragraphs WHERE text LIKE '%\"SEARCH\"%'"
    ).fetchone()
    actions.add_event(case03, "SEARCH", "2026-03-14", "2026-03-14", pid, text, "expert:test")
    try:
        made, checks, decision = _audit(case03, claim_id, _rows(TIES[claim_id]))
    finally:
        actions.remove_event(case03, "SEARCH", "expert:test")
    assert decision.verdict is Verdict.UNPROVEN, [a.text for a in made]
    if claim_id == "WHOLE_DAYS":  # March 14 less seven days: the time check runs, on March 7
        (time,) = [c for c in checks if c.check_name == "time"]
        assert time.outcome is CheckOutcome.PASS
        assert any(a.template_id == "event" and a.is_core for a in made)
