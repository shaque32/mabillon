"""A decision on a record belongs to the claim as it read when the decision was made.

An evidence item's id is made of its assumption, its record, the stance and the quote
(core/contracts.py), not of the claim's words. So when a claim is reworded, the next audit finds
the same items again wherever the new words need the same record for the same part, and each comes
back with the decision made for the old words. A record accepted for "'tickets' refers to concert
tickets" made "'tickets' refers to narcotics" Supported, with nothing left to review.

The audit that reads the new words therefore asks again (`ask_again`, which core/pipeline.py calls
inside the claim's own transaction, before the rules run). Each item last decided while the claim
read otherwise, or was of another type, is put back to open:

- by one more row of its reviews, which are append-only, so the old decision stays on record;
- whoever decided it: an expert, counsel or the AI reviewer. The row is an expert's in every case,
  the only kind that may follow all three (core/audit/invariants.check_evidence). It names the
  expert who changed the claim, and `REASONS` holds the words Mabillon gives for it;
- with an evidence.decide entry in the audit log like any other, which also names the entry that
  changed the claim (`CHANGED`). By that key the pages and the report tell it from an expert's own
  reopening, and show the old decision with the words it was made for (`asked_again`).

Nothing is put back before that audit. Until then the verdict on screen rests on the old words and
is marked so; words put back in time keep their decisions; and a decision made after the change
stands, because the page showed the expert the new words. An audit made before pipeline 0.2.3 did
not ask, so a re-run of the rules on what it stored asks first (core/review/redecide.py).

What else the expert decides on a claim never carried over: a verdict's confirmation or override
stays with its run, and an answer about a near miss, a failed check or an agent's proposal is tied
to a hash of the claim's words and type (core/audit/near_miss.py, core/audit/testability.py)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from core.claims.safe_type import TYPE_BACK_ACTION
from core.contracts import Claim, EvidenceStatus, ReviewerKind, review_id
from core.review import audit_log

DECIDE = "evidence.decide"
CHANGED = "claim_changed"  # in that entry: the log entry after which the claim read otherwise
REASONS = {
    "words": "The claim was reworded after this decision, so the audit asks again.",
    "type": "The claim's type was changed after this decision, so the audit asks again.",
}


@dataclass(frozen=True)
class _Said:
    """What a claim says. `text` is None where an older Mabillon did not log it."""

    text: str | None
    claim_type: str


@dataclass(frozen=True)
class _Change:
    seq: int
    at_utc: str
    actor: str
    before: _Said  # the claim until this entry


@dataclass(frozen=True)
class Again:
    """The decision an item had until the audit asked again, and the claim it was made for.

    `text` is the claim's words then, None when only its type changed or when an older Mabillon
    did not log them; `claim_type` is its type then, None when that is the same."""

    kind: str  # expert, counsel or ai
    who: str  # as stored: 'expert:<name>'
    status: str
    reason: str
    at_utc: str
    reworded: bool
    text: str | None
    claim_type: str | None

    @property
    def since(self) -> str:
        """What was done to the claim after it, as the pages and the report say it."""
        return "the claim was reworded" if self.reworded else "the claim's type was changed"

    @property
    def did(self) -> str:
        return "dismissed" if self.status == EvidenceStatus.DISMISSED.value else "accepted"


def _changes(conn: sqlite3.Connection, claim_id: str) -> tuple[_Said, list[_Change]]:
    """The claim as it reads now, and every log entry that changed its words or its type, oldest
    first. Saving the same words again is no change."""
    now = _Said(
        *conn.execute("SELECT text, claim_type FROM claims WHERE id = ?", (claim_id,)).fetchone()
    )
    entries = []
    known: str | None = None  # the last words the log holds, for an entry that names none
    for seq, at, actor, action, payload in conn.execute(
        "SELECT seq, at_utc, actor, action, payload_json FROM audit_log"
        " WHERE action IN ('claim.add', 'claim.status', ?) ORDER BY seq",
        (TYPE_BACK_ACTION,),
    ):
        p = json.loads(payload)
        if p.get("claim_id") != claim_id:
            continue
        if action == TYPE_BACK_ACTION:
            entries.append((seq, at, actor, {"claim_type": p["was"]}))
        elif p.get("text") is not None:
            if action == "claim.status":
                entries.append((seq, at, actor, {"text": p.get("was_text", known)}))
            known = p["text"]
    out: list[_Change] = []
    said = now
    for seq, at, actor, was in reversed(entries):
        before = _Said(**{"text": said.text, "claim_type": said.claim_type, **was})
        if before != said:
            out.append(_Change(seq, at, actor, before))
        said = before
    return now, out[::-1]


def _time(at_utc: str) -> datetime:
    return datetime.fromisoformat(at_utc)


def _until(
    conn: sqlite3.Connection, changes: list[_Change], review: Sequence, seq: int | None
) -> int:
    """How many of the changes came before a review. An expert's counts from its own log entry
    (`seq`). The AI reviewer's counts from the start of the audit that asked it, which read every
    claim then, and any other from its own time."""
    if seq is not None:
        return sum(c.seq < seq for c in changes)
    kind, at = review
    moment = _time(at)
    if kind == ReviewerKind.AI.value:
        starts = (_time(r[0]) for r in conn.execute("SELECT started_at_utc FROM pipeline_runs"))
        moment = max((t for t in starts if t <= moment), default=moment)
    return sum(_time(c.at_utc) <= moment for c in changes)


def ask_again(
    conn: sqlite3.Connection, claim: Claim, evidence_ids: Sequence[str], now: datetime
) -> None:
    """Put back to open each of these items that was last decided while the claim read otherwise.
    `claim` is what the audit read, `now` its start, so no page counts the row as a decision made
    after the audit. The caller holds the write transaction."""
    decided = {}
    for eid in evidence_ids:
        last = conn.execute(
            "SELECT id, seq, status, reviewer_kind, decided_at_utc FROM evidence_reviews"
            " WHERE evidence_id = ? ORDER BY seq DESC LIMIT 1",
            (eid,),
        ).fetchone()
        if last is not None and last[2] != EvidenceStatus.OPEN.value:
            decided[eid] = last
    if not decided:
        return
    said, changes = _changes(conn, claim.id)
    if not changes or said != _Said(claim.text, claim.claim_type.value):
        return  # reworded while the audit ran: the next one reads the new words and asks then
    entries = {
        json.loads(p).get("review_id"): seq
        for seq, p in conn.execute(
            "SELECT seq, payload_json FROM audit_log WHERE action = ?", (DECIDE,)
        )
    }
    for eid, (rid, n, _status, *review) in decided.items():
        until = _until(conn, changes, review, entries.get(rid))
        if until == len(changes) or changes[until].before == said:
            continue
        change = changes[until]
        why = REASONS["type" if change.before.text == said.text else "words"]
        new = review_id(eid, n + 1)
        audit_log.append(
            conn,
            now,
            change.actor,
            DECIDE,
            {
                "evidence_id": eid,
                "review_id": new,
                "status": EvidenceStatus.OPEN.value,
                "reason": why,
                CHANGED: change.seq,
            },
        )
        conn.execute(
            "INSERT INTO evidence_reviews (id, evidence_id, seq, reviewer_kind, reviewer, status,"
            " reason, model_run_id, model_call_id, decided_at_utc)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
            (
                new,
                eid,
                n + 1,
                ReviewerKind.EXPERT.value,
                change.actor,
                EvidenceStatus.OPEN.value,
                why,
                now.isoformat().replace("+00:00", "Z"),
            ),
        )


def asked(conn: sqlite3.Connection) -> frozenset[str]:
    """The review rows an audit wrote to ask again, by id: none is a decision of the expert whose
    name it carries."""
    rows = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? AND instr(payload_json, ?)",
        (DECIDE, f'"{CHANGED}"'),
    )
    return frozenset(
        str(p["review_id"]) for p in map(json.loads, (r[0] for r in rows)) if CHANGED in p
    )


def asked_again(conn: sqlite3.Connection, evidence_id: str) -> Again | None:
    """The decision this item had, when its last review is an audit's asking again; else None."""
    rows = conn.execute(
        "SELECT id, status, reviewer_kind, reviewer, reason, decided_at_utc FROM evidence_reviews"
        " WHERE evidence_id = ? ORDER BY seq DESC LIMIT 2",
        (evidence_id,),
    ).fetchall()
    if len(rows) < 2 or rows[0][1] != EvidenceStatus.OPEN.value:
        return None
    seqs = {}
    asked = False
    for rid in (rows[0][0], rows[1][0]):
        for seq, payload in conn.execute(
            "SELECT seq, payload_json FROM audit_log WHERE action = ? AND instr(payload_json, ?)",
            (DECIDE, json.dumps(rid, ensure_ascii=False)),
        ):
            p = json.loads(payload)
            if p.get("review_id") == rid:
                seqs[rid] = seq
                asked = asked or (rid == rows[0][0] and CHANGED in p)
    if not asked:
        return None
    (claim_id,) = conn.execute(
        "SELECT a.claim_id FROM evidence_items e JOIN assumptions a ON a.id = e.assumption_id"
        " WHERE e.id = ?",
        (evidence_id,),
    ).fetchone()
    now, changes = _changes(conn, claim_id)
    states = [c.before for c in changes] + [now]
    then = states[_until(conn, changes, rows[1][2:3] + rows[1][5:6], seqs.get(rows[1][0]))]
    since = states[sum(c.seq < seqs[rows[0][0]] for c in changes)]  # as the audit read it
    _id, status, kind, who, reason, at = rows[1]
    return Again(
        kind,
        who,
        status,
        reason,
        at,
        reworded=then.text != since.text,
        text=then.text if then.text != since.text else None,
        claim_type=then.claim_type if then.claim_type != since.claim_type else None,
    )
