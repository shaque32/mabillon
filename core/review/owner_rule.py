"""Whether rule 3c'' (rules 0.8.0) is the only rule holding a claim unproven.

The screen's "Phone owner, not user" line and the report's 3c'' plain line both say the claim
waits for the expert to accept a supporting record. That is true only when nothing else holds
it: another rule beside 3c'' (3e, a needed identity row; 3d, an accepted complicating item) is
not lifted by an accepted record (Claude duet on e764eda, #316). Display only: the verdict
comes from core/audit/rules.py.
"""

from __future__ import annotations

from collections.abc import Iterable

OWNER_RULE = "Rule 3c'':"
# the generic line 3c'' stands beside ("no supporting item ... accepted"), which an accepted
# record lifts with it
_ALONGSIDE = "Rule 3c:"


def owner_rule_alone(reasons: Iterable[str]) -> bool:
    """True when a reason is rule 3c'' and every other reason is the generic rule 3c line."""
    rs = [str(r) for r in reasons]
    return any(r.startswith(OWNER_RULE) for r in rs) and all(
        r.startswith(OWNER_RULE) or r.startswith(_ALONGSIDE) for r in rs
    )
