"""Rules 0.10.0 (Arsh, 2026-12-24): rule 3e', a count that needs a message each way stands in for
the sender on a claim that two sides "exchanged messages". Synthetic only."""

from __future__ import annotations

import pytest

from core.audit import rules
from core.contracts import AssumptionKind as K
from core.contracts import AssumptionParams, Stance, SupportedBasis, Verdict
from core.contracts import CheckOutcome as O
from core.contracts import ClaimType as CT
from core.contracts import EvidenceStatus as S
from tests.contract.test_rules import asm, claim_of, decide, ev
from tests.contract.test_rules_050 import COMMUNICATION, SENDER, TIME, chk


def count(*, each_way=True, core=True, people=(), op="ge", n=4):
    a = asm(n, K.COMPLETENESS, core=core, template="message_count")
    p = AssumptionParams(expected_count=2, count_op=op, each_way=each_way, person_ids=people)
    return a.model_copy(update={"params": p})


EXCHANGE = count()


def lacks_sender(d):
    return any(r.startswith("Rule 3e:") for r in d.reasons)


def test_version():
    assert rules.RULE_VERSION == "0.11.0"


def test_checks_alone_carry_an_exchange_that_names_only_accounts():
    d = decide([EXCHANGE], [], [chk(EXCHANGE, name="count")], claim=COMMUNICATION)
    assert d.verdict is Verdict.SUPPORTED and d.supported_basis is SupportedBasis.CHECKED


@pytest.mark.parametrize("outcome", [O.INCONCLUSIVE, O.FAIL])
def test_an_exchange_whose_count_does_not_pass_is_never_supported(outcome):
    d = decide([EXCHANGE], [], [chk(EXCHANGE, outcome, name="count")], claim=COMMUNICATION)
    assert d.verdict is not Verdict.SUPPORTED


@pytest.mark.parametrize("naming", ["the count", "another row"])
def test_an_exchange_that_names_a_person_needs_an_expert_or_counsel(naming):
    if naming == "the count":
        rows = [count(people=("person:1",))]
    else:
        rows = [EXCHANGE, asm(6, K.TIME, people=("person:1",))]
    named = tuple(f"msg:item1:Chats!{i}" for i in range(len(rows)))  # rule 2d: what it counted
    checks = [chk(a, name="count", records=named) for a in rows]
    d = decide(rows, [], checks, claim=COMMUNICATION)
    assert d.verdict is Verdict.UNPROVEN and not lacks_sender(d)
    for status, verdict in (
        (S.AI_ACCEPTED, Verdict.UNPROVEN),
        (S.COUNSEL_ACCEPTED, Verdict.SUPPORTED),
        (S.ACCEPTED, Verdict.SUPPORTED),
    ):
        items = [ev(i, a, status=status) for i, a in enumerate(rows)]
        assert decide(rows, items, checks, claim=COMMUNICATION).verdict is verdict, status


@pytest.mark.parametrize("row", [count(each_way=False), count(core=False)])
def test_no_other_count_stands_in_for_the_sender(row):
    rows = [row, TIME]  # a total between the two may all be one side's; a side point is no center
    d = decide(rows, [], [chk(a) for a in rows], claim=COMMUNICATION)
    assert d.verdict is Verdict.UNPROVEN and lacks_sender(d)


def test_a_claim_that_has_a_sender_row_reads_as_before():
    rows = [EXCHANGE, SENDER]
    d = decide(rows, [], [chk(EXCHANGE, name="count")], claim=COMMUNICATION)
    assert d.verdict is Verdict.UNPROVEN  # its sender was never settled


@pytest.mark.parametrize("claim_type", [CT.IDENTITY, CT.TIMING, CT.CONTENT_MEANING, CT.ROLE])
def test_the_exchange_stands_in_on_communication_claims_only(claim_type):
    d = decide([EXCHANGE], [], [chk(EXCHANGE, name="count")], claim=claim_of(claim_type))
    assert d.verdict is Verdict.UNPROVEN


def test_an_exact_count_still_needs_an_expert():
    row = count(op="eq")
    d = decide([row], [], [chk(row, name="count")], claim=COMMUNICATION)
    assert d.verdict is Verdict.UNPROVEN and not lacks_sender(d)


def test_an_accepted_contradiction_still_decides():
    items = [ev(1, EXCHANGE, stance=Stance.CONTRADICTS, status=S.ACCEPTED)]
    d = decide([EXCHANGE], items, [chk(EXCHANGE, name="count")], claim=COMMUNICATION)
    assert d.verdict is Verdict.CONTRADICTED
