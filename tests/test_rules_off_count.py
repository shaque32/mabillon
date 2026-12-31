"""Rule 2d (0.11.0): a record the count check did not find is no support for the claim's number.

Taking `_off_count` out of the rules' list of support turns each first case below into Supported."""

from __future__ import annotations

import pytest

from core.contracts import Verdict
from tests.test_rules_count_number import ACC, COU, OPEN, _decide


@pytest.mark.parametrize("who", [ACC, COU])
@pytest.mark.parametrize(
    ("op", "want", "counted", "near"),
    [
        ("ge", 3, 2, 1),
        ("eq", 3, 2, 1),
        ("eq", 2, 1, 1),
        ("ge", 5, 2, 4),  # however many of them
    ],
)
def test_an_accepted_record_outside_the_count_never_makes_up_the_number(
    op, want, counted, near, who
):
    d = _decide(op, want, [who] * counted, "inconclusive", extra=[who] * near)
    assert d.verdict is Verdict.UNPROVEN and d.supported_basis is None
    assert not d.cited_evidence_ids


@pytest.mark.parametrize("who", [ACC, COU])
@pytest.mark.parametrize("op", ["ge", "eq"])
def test_the_number_made_of_counted_records_cites_those_alone(op, who):
    d = _decide(op, 3, [who] * 3, "inconclusive", extra=[who, OPEN])
    assert d.verdict is Verdict.SUPPORTED
    assert set(d.cited_evidence_ids) == {"ev:msg:0", "ev:msg:1", "ev:msg:2"}
