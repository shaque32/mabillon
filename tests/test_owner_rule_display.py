"""The screen's "Phone owner, not user" line and the report's 3c'' plain line promise that an
accepted record lifts the claim, so they show only when rule 3c'' alone holds it (Claude duet
on e764eda, #316). Synthetic only."""

from __future__ import annotations

from core.contracts import Verdict
from core.review.owner_rule import owner_rule_alone
from tests.contract.test_rules import decide
from tests.contract.test_rules_050 import COMMUNICATION, TIME, chk
from tests.contract.test_rules_080 import AT, PETROV, WHO, stip


def test_rule_3c_double_prime_alone_waits_on_an_accepted_record():
    d = decide([WHO, TIME], (), [chk(WHO, name="sender"), chk(TIME)], [stip(PETROV)],
               COMMUNICATION)  # fmt: skip
    assert d.verdict is Verdict.UNPROVEN
    assert owner_rule_alone(d.reasons), d.reasons


def test_another_rule_beside_3c_double_prime_is_not_shown_as_owner_only():
    # a communication claim whose only core row is a checked time row naming Petrov: rule 3e
    # (no core identity row) holds it as well, and accepting a record would not lift that
    d = decide([AT], (), [chk(AT)], [stip(PETROV)], COMMUNICATION)
    assert d.verdict is Verdict.UNPROVEN
    assert any(r.startswith("Rule 3e") for r in d.reasons), d.reasons
    assert any(r.startswith("Rule 3c'':") for r in d.reasons), d.reasons
    assert not owner_rule_alone(d.reasons)


def test_no_3c_double_prime_reason_is_never_owner_only():
    assert not owner_rule_alone(["Rule 3c: no supporting item has been accepted."])
    assert not owner_rule_alone([])
