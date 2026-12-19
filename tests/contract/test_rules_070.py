"""Rules 0.7.0 (Arsh, 2026-12-09): rule 3d'', rule 3d' also holds for a claim with no core identity
assumption when no core assumption names a person."""

from __future__ import annotations

import pytest

from core.audit import rules
from core.contracts import AssumptionKind as K
from core.contracts import ClaimType as CT
from core.contracts import EvidenceStatus as S
from core.contracts import Stance, SupportedBasis, Verdict
from tests.contract.test_rules import asm, claim_of, decide, ev
from tests.contract.test_rules_050 import COMMUNICATION, COUNT, SENDER, TIME, TIMING, chk

PERSON = "person:petrov"


def test_version_0_7_0():
    assert rules.RULE_VERSION == "0.7.0"


def test_a_claim_naming_no_person_lets_an_open_label_through_a_checked_time():
    """V063's shape: a phone's call log records an outgoing call to a number at a time."""
    flag = ev(2, TIME, Stance.COMPLICATES, S.OPEN)
    d = decide([TIME], [flag], [chk(TIME)], claim=TIMING)
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is SupportedBasis.CHECKED
    assert d.cited_evidence_ids == ()  # the label is listed, never cited as support
    assert any(r.startswith("Rule 3d':") and flag.record_id in r for r in d.reasons)


def test_a_count_claim_naming_no_person_lets_an_open_label_through_a_checked_time():
    flag = ev(2, TIME, Stance.COMPLICATES, S.OPEN)
    checks = [chk(TIME), chk(COUNT, name="count")]
    d = decide([TIME, COUNT], [flag], checks, claim=claim_of(CT.COUNT))
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is SupportedBasis.CHECKED


def test_a_person_on_any_core_assumption_keeps_the_label_blocking():
    """The person may sit on another core assumption than the time: the guard still holds."""
    other = asm(4, K.COMPLETENESS, people=(PERSON,))
    flag = ev(2, TIME, Stance.COMPLICATES, S.OPEN)
    d = decide([TIME, other], [flag], [chk(TIME), chk(other, name="count")], claim=TIMING)
    assert d.verdict is Verdict.UNPROVEN
    assert any(r.startswith("Rule 3d:") and flag.record_id in r for r in d.reasons)


def test_a_person_only_on_a_non_core_assumption_does_not_keep_it_blocking():
    """Rule 3d'' reads the core assumptions, as rule 3d' does for identity."""
    side = asm(4, K.COMPLETENESS, core=False, people=(PERSON,))
    flag = ev(2, TIME, Stance.COMPLICATES, S.OPEN)
    d = decide([TIME, side], [flag], [chk(TIME), chk(side, name="count")], claim=TIMING)
    assert d.verdict is Verdict.SUPPORTED
    assert d.supported_basis is SupportedBasis.CHECKED


@pytest.mark.parametrize("status", [S.AI_ACCEPTED, S.COUNSEL_ACCEPTED, S.ACCEPTED])
def test_a_label_a_reviewer_accepted_still_blocks_a_claim_naming_no_person(status):
    accepted = ev(2, TIME, Stance.COMPLICATES, status)
    d = decide([TIME], [accepted], [chk(TIME)], claim=TIMING)
    assert d.verdict is Verdict.UNPROVEN
    assert any(r.startswith("Rule 3d:") and accepted.record_id in r for r in d.reasons)


def test_expert_support_keeps_the_label_blocking_on_a_claim_naming_no_person():
    """As under 0.6.0: accepted support takes another basis, so 3d'' never applies."""
    flag = ev(2, TIME, Stance.COMPLICATES, S.OPEN)
    support = ev(1, TIME, status=S.ACCEPTED)
    d = decide([TIME], [support, flag], [chk(TIME)], claim=TIMING)
    assert d.verdict is Verdict.UNPROVEN
    assert any(r.startswith("Rule 3d:") and flag.record_id in r for r in d.reasons)


def test_an_identity_label_still_blocks_under_0_7_0():
    flag = ev(2, SENDER, Stance.COMPLICATES, S.OPEN)
    d = decide([SENDER, TIME], [flag], [chk(SENDER, name="sender"), chk(TIME)], claim=COMMUNICATION)
    assert d.verdict is Verdict.UNPROVEN


def test_the_invariants_accept_what_rule_3d2_supports():
    """Claude review on #288: the invariant check must not refuse a 3d'' SUPPORTED, or the run
    rolls back and stops on every such claim."""
    from core.audit.invariants import _check_open_labels_on_checked

    flag = ev(2, TIME, Stance.COMPLICATES, S.OPEN)
    d = decide([TIME], [flag], [chk(TIME)], claim=TIMING)
    assert d.verdict is Verdict.SUPPORTED
    _check_open_labels_on_checked(TIMING, [TIME], [flag], [chk(TIME)])
