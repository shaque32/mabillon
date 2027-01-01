"""What a page showed when an expert decides from it, hashed.

A page stays open while its case changes: in another tab, by a re-run of the rules, by an audit.
Its forms then ask about something that is no longer there. "Confirm this verdict" signed the
verdict of a later re-run, which that page had never shown, and an Accept counted for the words
the claim was given since (bug hunt of 2026-12-30).

So every form that decides a verdict, a record or a part of a claim carries, as `seen`, the hash of
the claim and the verdict its page showed, and core/review/actions.py records nothing once they
changed. The forms
about a failed check and a near miss carry a hash of their own (core/audit/testability.py,
core/audit/near_miss.py). The forms that say who used a phone carry the user their page showed
(`of_user`). A caller with no page, such as the command line, passes none."""

from __future__ import annotations

import hashlib
import sqlite3
from typing import TYPE_CHECKING

from core.audit import near_miss
from core.contracts import canonical_json

if TYPE_CHECKING:
    from core.audit.search_card import Shown, ShownPart
    from core.review.status import ClaimState

# Not what the expert read: a re-run that gives the same verdict on the same grounds changes none.
_OF_THE_RUN = {"id", "pipeline_run_id", "decided_at_utc"}


def _sha(*shown: object) -> str:
    return hashlib.sha256(canonical_json(list(shown)).encode("utf-8")).hexdigest()


def of_claim(st: ClaimState) -> str:
    """The claim as worded, its type, and its verdict with its grounds and its sign-off."""
    d = st.decision
    verdict = d.model_dump(mode="json", exclude=_OF_THE_RUN) if d is not None else None
    return _sha(near_miss.row_sha256(st.claim), verdict)


def of_verdict(st: ClaimState) -> str:
    """The same, with the label the page gives it and whether something it rests on changed."""
    changed = [st.decided_after_run, st.edited_after_run, st.case_changed_after_run]
    return _sha(of_claim(st), st.label, changed)


def of_item(conn: sqlite3.Connection, st: ClaimState, evidence_id: str) -> str:
    """The same as of_claim, with one of its records and the last decision on it."""
    last = conn.execute(
        "SELECT id FROM evidence_reviews WHERE evidence_id = ? ORDER BY seq DESC LIMIT 1",
        (evidence_id,),
    ).fetchone()
    return _sha(of_claim(st), evidence_id, last[0] if last else None)


def of_part(st: ClaimState, part: ShownPart) -> str:
    """The same as of_claim, with one part of what the claim search proposed and the decision that
    stands on it."""
    d = part.decided
    return _sha(of_claim(st), part.read.id, d.model_dump(mode="json") if d else None)


def of_question(st: ClaimState, card: Shown) -> str:
    """The same as of_claim, with the parts that "Are these records about the same event?" asks
    about and the answer that stands."""
    a = card.same_event
    ids = sorted(p.read.id for p in card.parts)
    return _sha(of_claim(st), ids, a.model_dump(mode="json") if a else None)


def of_user(conn: sqlite3.Connection, device_id: str) -> str:
    """Who used a phone: the person, by the name shown, and whether that stands or was
    withdrawn."""
    row = conn.execute(
        "SELECT s.person_id, p.name, s.status FROM stipulations s JOIN persons p"
        " ON p.id = s.person_id WHERE s.subject_id = ?",
        (device_id,),
    ).fetchone()
    return _sha(device_id, *(row or ()))
