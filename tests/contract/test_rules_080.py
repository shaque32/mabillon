"""Rules 0.8.0 (Arsh, 2026-12-15): rule 3c'', a confirmed phone-owner stipulation says whose
phone it is, not who used it, so a claim whose core assumption names a person it covers is not
carried by code checks alone (case03 C03, C04, C17 on their signed sheets). Synthetic only."""

from __future__ import annotations

import pytest

from core.audit import rules
from core.contracts import AssumptionKind as K
from core.contracts import CheckOutcome as O
from core.contracts import ClaimType as CT
from core.contracts import EvidenceStatus as S
from core.contracts import StipulationStatus as SS
from core.contracts import SupportedBasis, Verdict
from tests.contract.test_rules import asm, claim_of, decide, ev, stip
from tests.contract.test_rules_050 import COMMUNICATION, TIME, TIMING, chk

PETROV = "person:petrov"
WHO = asm(3, K.IDENTITY, people=(PETROV,), template="sender")
AT = asm(1, K.TIME, people=(PETROV,))
HOW_MANY = asm(4, K.COMPLETENESS, people=(PETROV,))


def test_version_0_8_1():
    assert rules.RULE_VERSION == "0.8.1"


def test_no_rule_3c_prime_sentence_where_rule_3c_double_prime_held_the_checks_back():
    # 0.8.1 (Arsh, 2026-12-19): the checks did cover every core assumption, so the rule 3c'
    # sentence ("code checks alone do not cover every core assumption, ...") was untrue here
    d = decide([WHO, TIME], (), [chk(WHO, name="sender"), chk(TIME)], [stip(PETROV)], COMMUNICATION)
    assert d.verdict is Verdict.UNPROVEN
    assert any(r.startswith("Rule 3c'':") for r in d.reasons)
    assert any(r.startswith("Rule 3c:") for r in d.reasons)
    assert not any("Rule 3c':" in r for r in d.reasons), d.reasons
    # a claim the checks do not carry, with no stipulation, still gets the sentence
    d = decide([WHO, TIME], (), [chk(TIME)], [], COMMUNICATION)
    assert d.verdict is Verdict.UNPROVEN
    assert any("Rule 3c': code checks alone do not cover" in r for r in d.reasons), d.reasons


@pytest.mark.parametrize(
    ("assumptions", "names", "claim"),
    [
        ([WHO, TIME], ["sender", "time"], COMMUNICATION),  # who sent it (C03, C17)
        ([AT], ["time"], TIMING),  # when, on a row naming the owner (C04)
        ([TIME, HOW_MANY], ["time", "count"], claim_of(CT.COUNT)),  # how many
    ],
)
def test_a_core_row_naming_a_stipulated_owner_is_not_carried_by_checks(assumptions, names, claim):
    checks = [chk(a, name=n) for a, n in zip(assumptions, names, strict=True)]
    d = decide(assumptions, (), checks, [stip(PETROV)], claim=claim)
    assert d.verdict is Verdict.UNPROVEN
    assert d.supported_basis is None
    assert any(r.startswith("Rule 3c'':") for r in d.reasons)
    # the same claim decided under 0.7.0's terms: no stipulation covers anyone
    before = decide(assumptions, (), checks, [], claim=claim)
    assert before.verdict is Verdict.SUPPORTED
    assert before.supported_basis is SupportedBasis.CHECKED


@pytest.mark.parametrize(
    "stipulations",
    [
        [],  # no stipulation
        [stip("person:reyes", device="dev:item2")],  # another person's phone
    ],
)
def test_a_person_no_confirmed_stipulation_covers_is_not_affected(stipulations):
    d = decide([WHO, TIME], (), [chk(WHO, name="sender"), chk(TIME)], stipulations, COMMUNICATION)
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is SupportedBasis.CHECKED
    assert not any(r.startswith("Rule 3c'':") for r in d.reasons)


def test_a_proposed_stipulation_still_blocks_under_rule_2_not_3c_double_prime():
    d = decide(
        [WHO, TIME], (), [chk(WHO, name="sender"), chk(TIME)], [stip(PETROV, status=SS.PROPOSED)],
        COMMUNICATION,
    )  # fmt: skip
    assert d.verdict is Verdict.UNPROVEN
    assert any(r.startswith("Rule 2:") for r in d.reasons)
    assert not any(r.startswith("Rule 3c'':") for r in d.reasons)


def test_a_claim_naming_no_person_is_not_affected():
    d = decide([TIME], (), [chk(TIME)], [stip(PETROV)], claim=TIMING)
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is SupportedBasis.CHECKED


def test_an_expert_s_acceptance_carries_the_claim():
    support = ev(1, WHO, status=S.ACCEPTED)
    d = decide(
        [WHO, TIME], [support], [chk(WHO, name="sender"), chk(TIME)], [stip(PETROV)],
        COMMUNICATION,
    )  # fmt: skip
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is SupportedBasis.CONFIRMED
    assert not any(r.startswith("Rule 3c'':") for r in d.reasons)


def test_counsel_s_acceptance_carries_it_as_counsel_reviewed():
    support = ev(1, WHO, status=S.COUNSEL_ACCEPTED)
    d = decide(
        [WHO, TIME], [support], [chk(WHO, name="sender"), chk(TIME)], [stip(PETROV)],
        COMMUNICATION,
    )  # fmt: skip
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is SupportedBasis.COUNSEL_REVIEWED


def test_ai_review_alone_still_does_not_carry_it():
    support = ev(1, WHO, status=S.AI_ACCEPTED)
    d = decide(
        [WHO, TIME], [support], [chk(WHO, name="sender"), chk(TIME)], [stip(PETROV)],
        COMMUNICATION,
    )  # fmt: skip
    assert d.verdict is Verdict.UNPROVEN


def test_a_failed_check_still_contradicts():
    """3c'' only takes away the checked basis; a failed check decides as before."""
    d = decide(
        [WHO, TIME], (), [chk(WHO, name="sender"), chk(TIME, outcome=O.FAIL)],
        [stip(PETROV)], COMMUNICATION,
    )  # fmt: skip
    assert d.verdict is Verdict.CONTRADICTED
