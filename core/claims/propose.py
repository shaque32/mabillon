"""`mabillon claims propose`: the local model proposes claims, the expert edits the list.

Proposals go in as status 'proposed' with the model run that made them. Nothing here accepts
a claim: the expert accepts, edits or removes each one (core/review/actions.py). A paragraph
that already has a claim of any status (the expert's own, or an earlier proposal, even a
removed one) is skipped, so proposing again never duplicates or revives a claim.

Everything is stored in one transaction: the ModelRun, every model call (kept or dropped),
the proposed claims and one audit-log entry naming them, the drops, and each claim whose type
code changed (core/claims/safe_type.py) with the model's type and the words that caused it.
When the prompt takes one, the entry also says where the earlier place sent beside each paragraph
stands (core/claims/places.py); its words are in the document and in the logged prompt.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from core.claims.extract import ClaimDrop, LocalClaimExtractor, Retype
from core.claims.places import PLACE_RULES_VERSION
from core.claims.safe_type import TYPE_RULES_VERSION
from core.contracts import Claim, ClaimStatus, GovDocParagraph, canonical_json
from core.ingest.govdoc import whole_paragraphs
from core.pipeline import claim_digest
from core.review import audit_log

PROPOSE_ACTION = "claims.proposed"
PROPOSER = "system:claim-extractor"

Clock = Callable[[], datetime]


@dataclass
class ProposeResult:
    model_run_id: str | None
    claims: list[Claim] = field(default_factory=list)
    drops: list[ClaimDrop] = field(default_factory=list)
    retypes: list[Retype] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # paragraphs that already had claims


def load_paragraphs(
    conn: sqlite3.Connection, ids: Sequence[str] | None = None
) -> list[GovDocParagraph]:
    """Every government-document paragraph in document order, or just `ids`. A paragraph that
    runs across a page break comes back once, whole: the id, page and span of its first part,
    the text of all its parts. Any part's id names it."""
    whole = whole_paragraphs(conn)
    paras = [w.first.model_copy(update={"text": w.text}) for w in whole]
    if ids is None:
        return paras
    owner = {pid: w.first.id for w in whole for pid in w.part_ids}
    unknown = [i for i in ids if i not in owner]
    if unknown:
        raise ValueError(f"no such paragraph: {', '.join(unknown)}")
    wanted = {owner[i] for i in ids}
    return [p for p in paras if p.id in wanted]


def has_claims(conn: sqlite3.Connection, paragraph_id: str) -> bool:
    """Claims on any part of the paragraph (a case from before paragraphs were read whole may
    hold claims on a part after a page break)."""
    row = conn.execute(
        "SELECT 1 FROM claims c JOIN govdoc_paragraphs a ON a.id = c.paragraph_id"
        " JOIN govdoc_paragraphs b ON b.govdoc_id = a.govdoc_id AND b.para_no = a.para_no"
        " WHERE b.id = ? LIMIT 1",
        (paragraph_id,),
    )
    return row.fetchone() is not None


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def propose_claims(
    conn: sqlite3.Connection,
    extractor: LocalClaimExtractor,
    paragraphs: Sequence[GovDocParagraph],
    clock: Clock | None = None,
) -> ProposeResult:
    """Run the extractor on each paragraph that has no claims yet and store what it proposes."""
    now = (clock or (lambda: datetime.now(UTC)))()
    runs = getattr(extractor, "model_runs", ())
    result = ProposeResult(model_run_id=runs[0].id if runs else None)
    todo: list[GovDocParagraph] = []
    for p in paragraphs:
        if has_claims(conn, p.id):
            result.skipped.append(p.id)
        else:
            todo.append(p)
    before, typed = len(extractor.drops), len(getattr(extractor, "retypes", ()))
    doc = load_paragraphs(conn) if todo and extractor.takes_place else ()
    for p in todo:
        result.claims.extend(extractor.extract_paragraph(p, doc))
    sent = [(p.id, extractor.places[p.id]) for p in todo if p.id in extractor.places]
    result.drops = extractor.drops[before:]
    result.retypes = list(getattr(extractor, "retypes", ()))[typed:]

    with conn:
        for m in runs:
            conn.execute(
                "INSERT OR IGNORE INTO model_runs (id, pipeline_run_id, purpose, model_name,"
                " model_sha256, prompt_version, prompt_sha256, params_json, seed,"
                " started_at_utc) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    m.id,
                    m.purpose,
                    m.model_name,
                    m.model_sha256,
                    m.prompt_version,
                    m.prompt_sha256,
                    canonical_json(m.params),
                    m.seed,
                    _iso(m.started_at_utc),
                ),
            )
        for call in extractor.recorder.calls:
            conn.execute(
                "INSERT OR IGNORE INTO model_calls (id, model_run_id, seq, subject_json, prompt,"
                " raw_output, outcome, error, at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    call.id,
                    call.model_run_id,
                    call.seq,
                    canonical_json(list(call.subject_ids)),
                    call.prompt,
                    call.raw_output,
                    call.outcome.value,
                    call.error,
                    _iso(call.at_utc),
                ),
            )
        for c in result.claims:
            if c.status != ClaimStatus.PROPOSED:
                raise ValueError(f"{c.id}: an extractor only proposes claims")
            conn.execute(
                "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (c.id, c.paragraph_id, c.text, c.claim_type.value, c.status.value, c.model_run_id),
            )
        audit_log.append(
            conn,
            now,
            PROPOSER,
            PROPOSE_ACTION,
            {
                "model_run_id": result.model_run_id,
                "claims": [c.id for c in result.claims],
                # Each stored row's SHA-256, so core/bundle/verify.py can tell a later edit made
                # outside Mabillon from the expert's logged changes (claim.status).
                "claim_sha256": {c.id: claim_digest(conn, c.id) for c in result.claims},
                "paragraphs": [p.id for p in todo],
                "skipped_paragraphs": result.skipped,
                "drops": [
                    {"paragraph_id": d.paragraph_id, "index": d.index, "reason": d.reason}
                    for d in result.drops
                ],
                "retyped": [
                    {
                        "claim_id": r.claim_id,
                        "from": r.was.value,
                        "to": r.now.value,
                        "words": r.words,
                    }
                    for r in result.retypes
                ],
                "type_rules_version": TYPE_RULES_VERSION,
                **(
                    {
                        "places": [
                            {
                                "paragraph_id": pid,
                                "from": x.paragraph_id,
                                "kind": x.kind,
                                "name": x.name,
                                "spans": [list(s) for s in x.spans],
                                "day": x.day,
                            }
                            for pid, x in sent
                        ],
                        "place_rules_version": PLACE_RULES_VERSION,
                    }
                    if sent
                    else {}
                ),
            },
        )
    return result
