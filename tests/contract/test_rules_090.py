"""Rules 0.9.0 (Arsh, 2026-12-24): rule 1c, a named near miss (`nearest_record`,
`claim_weekday`) contradicts a claim only once an expert confirms it. Synthetic only."""

from __future__ import annotations

import pytest

from core.audit import rules
from core.contracts import AssumptionKind as K
from core.contracts import CheckOutcome as O
from core.contracts import EvidenceStatus as S
from core.contracts import Verdict
from tests.contract.test_rules import asm, claim_of, ev
from tests.contract.test_rules_050 import COMMUNICATION, SENDER, TIME, chk

DATE = asm(7, K.TIME, template="claim_date")


def decide(assumptions, checks, evidence=(), near=frozenset()):
    return rules.decide_verdict(
        COMMUNICATION, assumptions, list(evidence), checks, [], "run", confirmed_near=near
    )


def near(a, name="nearest_record"):
    return chk(a, O.INCONCLUSIVE, name=name, records=() if name == "claim_weekday" else ("m:1",))


def test_only_two_checks_name_a_near_miss():
    assert rules._NEAR_MISS == frozenset({"nearest_record", "claim_weekday"})


@pytest.mark.parametrize("name", ["nearest_record", "claim_weekday"])
def test_a_near_miss_contradicts_only_once_confirmed(name):
    rows = [chk(TIME, O.INCONCLUSIVE), near(TIME, name)]
    before = decide([TIME], rows)
    assert before.verdict is Verdict.UNPROVEN
    assert any("only once an expert confirms" in r for r in before.reasons)
    after = decide([TIME], rows, near=frozenset({rows[1].id}))
    assert after.verdict is Verdict.CONTRADICTED
    assert after.cited_check_ids == (rows[1].id,)


def test_a_confirm_of_any_other_result_counts_for_nothing():
    plain = chk(TIME, O.INCONCLUSIVE)  # a time check that stayed open is no near miss
    passed = chk(SENDER, O.PASS, name="nearest_record")  # nor is a result that is not open
    d = decide([TIME, SENDER], [plain, passed], near=frozenset({plain.id, passed.id}))
    assert d.verdict is Verdict.UNPROVEN


def test_a_near_miss_on_a_side_point_contradicts_nothing():
    side = asm(8, K.TIME, core=False)
    row = near(side)
    d = decide([TIME, side], [row], near=frozenset({row.id}))
    assert d.verdict is Verdict.UNPROVEN


def test_only_a_wrong_weekday_blocks_supported_while_unconfirmed():
    support = [ev(1, TIME, status=S.ACCEPTED), ev(2, SENDER, status=S.ACCEPTED)]
    d = decide([TIME, SENDER], [near(TIME)], support)
    assert d.verdict is Verdict.SUPPORTED
    support.append(ev(3, DATE, status=S.ACCEPTED))
    d = decide([TIME, SENDER, DATE], [near(DATE, "claim_weekday")], support)
    assert d.verdict is Verdict.UNPROVEN


def test_the_verdict_on_a_date_says_what_it_does_not_mean():
    row = near(DATE, "claim_weekday")
    d = decide([DATE], [row], near=frozenset({row.id}))
    assert d.reasons[0] == (
        "Rule 1c: contradicted on its date. d An expert confirmed that the date is wrong as "
        "written. This does not say that the event did not happen."
    )


def test_a_call_that_passes_no_confirms_decides_as_before():
    rows = [chk(TIME), near(SENDER)]
    args = (claim_of(COMMUNICATION.claim_type), [TIME, SENDER], [], rows, [], "run")
    assert rules.decide_verdict(*args).verdict is Verdict.UNPROVEN
