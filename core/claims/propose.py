"""`mabillon claims propose`: the local model proposes claims, the expert edits the list.

Proposals go in as status 'proposed' with the model run that made them. Nothing here accepts
a claim: the expert accepts, edits or removes each one (core/review/actions.py). A paragraph
that already has a claim of any status (the expert's own, or an earlier proposal, even a
removed one) is skipped, so proposing again never duplicates or revives a claim.

A sentence the reader found cut (core/ingest/govdoc.cut_ends) is not sent to the model: half of
"none of the messages was sent" says the opposite of the whole. The rest of its paragraph is
sent, and the audit-log entry says where the sentence stands, for the expert to read by hand.

Everything is stored in one transaction: the ModelRun, every model call (kept or dropped),
the proposed claims and one audit-log entry naming them, the drops, and each claim whose type
code changed (core/claims/safe_type.py) with the model's type and the words that caused it.
When the prompt takes one, the entry also says where the earlier place sent beside each paragraph
stands (core/claims/places.py); its words are in the document and in the logged prompt. The call
that names the days of undated paragraphs (core/claims/days.py) is stored the same way, with the
days code did not keep.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from core.claims.days import DAY_RULES_VERSION
from core.claims.extract import ClaimDrop, LocalClaimExtractor, Retype
from core.claims.links import LINK_RULES_VERSION
from core.claims.places import PLACE_RULES_VERSION
from core.claims.safe_type import TYPE_RULES_VERSION, defined_labels
from core.contracts import Claim, ClaimStatus, GovDocParagraph, canonical_json
from core.ingest.govdoc import CutEnds, cut_ends, ends_in_abbreviation, whole_paragraphs
from core.pipeline import claim_digest
from core.review import audit_log
from core.timeline.stated import sentences

PROPOSE_ACTION = "claims.proposed"
PROPOSER = "system:claim-extractor"
JOB_VERSIONS = {"day": DAY_RULES_VERSION, "link": LINK_RULES_VERSION}

Clock = Callable[[], datetime]


@dataclass(frozen=True)
class CutSentence:
    """A sentence of which the paragraph holds only a part: text[start:end] of the paragraph read
    whole."""

    paragraph_id: str
    start: int
    end: int


@dataclass
class ProposeResult:
    model_run_id: str | None
    claims: list[Claim] = field(default_factory=list)
    drops: list[ClaimDrop] = field(default_factory=list)
    retypes: list[Retype] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # paragraphs that already had claims
    cut: list[CutSentence] = field(default_factory=list)  # half sentences the model was not sent
    days_failed: bool = False  # the call for these paragraphs' days failed (core/claims/days.py)
    days_too_long: bool = False  # it failed because their document is too long for it
    links_failed: bool = False  # the call for what they point back to failed (core/claims/links.py)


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


def without_cut_sentences(
    paragraph: GovDocParagraph, cut: CutEnds
) -> tuple[GovDocParagraph, list[CutSentence]]:
    """The paragraph (read whole) without the sentence it opens or ends in the middle of, and
    those sentences. What is left is still the document's own words, in one piece; it is empty
    when nothing but the cut sentence and a printed number was there."""
    text = paragraph.text
    # a stop after "Det." or "10." ends no sentence, so what stands before it goes too
    spans: list[tuple[int, int]] = []
    for s, e in sentences(text):
        if spans and ends_in_abbreviation(text[slice(*spans[-1])]):
            s = spans.pop()[0]
        spans.append((s, e))
    if len(spans) > 1 and text[slice(*spans[0])].strip().rstrip(".").isdigit():
        spans[:2] = [(spans[0][0], spans[1][1])]
    out: list[CutSentence] = []
    if cut.opens and spans:
        out.append(CutSentence(paragraph.id, *spans.pop(0)))
    if cut.ends and spans:
        out.append(CutSentence(paragraph.id, *spans.pop()))
    if not out:
        return paragraph, []
    kept = text[spans[0][0] : spans[-1][1]] if spans else ""
    return paragraph.model_copy(update={"text": kept}), out


def _blanked(paragraph: GovDocParagraph, cut: Sequence[CutSentence]) -> GovDocParagraph:
    """The paragraph with those sentences as spaces, so that every other word keeps its place."""
    text = paragraph.text
    for c in cut:
        text = text[: c.start] + " " * (c.end - c.start) + text[c.end :]
    return paragraph.model_copy(update={"text": text}) if cut else paragraph


def _cut_ends_of(
    conn: sqlite3.Connection, paragraphs: Sequence[GovDocParagraph]
) -> dict[str, CutEnds]:
    cuts = {d: cut_ends(conn, d) for d in {p.govdoc_id for p in paragraphs}}
    return {p.id: cuts[p.govdoc_id].get(p.para_no, CutEnds()) for p in paragraphs}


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


@dataclass(frozen=True)
class WholeDocument:
    """What every paragraph's proposal reads of all of them. Worked out once for a job: done again
    for each paragraph, 1,000 pages were not through after six minutes, the model's time aside."""

    labels: frozenset[str]
    cuts: dict[str, CutEnds]
    read: list[GovDocParagraph]


def whole_document(conn: sqlite3.Connection) -> WholeDocument:
    doc = load_paragraphs(conn)
    cuts = _cut_ends_of(conn, doc)
    # the earlier place is never looked for in half a sentence either
    read = [_blanked(p, without_cut_sentences(p, cuts[p.id])[1]) for p in doc]
    # from every paragraph, not only the ones read now: a label is defined once, for them all
    return WholeDocument(defined_labels(p.text for p in doc), cuts, read)


def propose_claims(
    conn: sqlite3.Connection,
    extractor: LocalClaimExtractor,
    paragraphs: Sequence[GovDocParagraph],
    clock: Clock | None = None,
    whole: WholeDocument | None = None,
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
    # the calls that read the whole document, each run without the other (days.py, links.py)
    jobs = {
        k: j for k in ("day", "link") if (j := getattr(extractor, f"{k}_finder", None)) is not None
    }
    not_kept = {k: len(j.drops) for k, j in jobs.items()}
    before, typed = len(extractor.drops), len(getattr(extractor, "retypes", ()))
    whole = whole or whole_document(conn)
    extractor.labels = whole.labels
    for p in todo:
        readable, cut = without_cut_sentences(p, whole.cuts[p.id])
        result.cut.extend(cut)
        if readable.text.strip():
            result.claims.extend(extractor.extract_paragraph(readable, whole.read))
    sent = [(p.id, x) for p in todo for x in extractor.places.get(p.id, ())]
    result.drops = extractor.drops[before:]
    docs = {p.govdoc_id for p in todo}
    failed = {k for k, j in jobs.items() if j.failed & docs}
    result.days_too_long = "day" in jobs and bool(jobs["day"].too_long & docs)
    result.days_failed, result.links_failed = "day" in failed, "link" in failed
    result.retypes = list(getattr(extractor, "retypes", ()))[typed:]

    with conn:
        for m in (*runs, *(m for j in jobs.values() for m in j.model_runs)):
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
        for call in (
            *extractor.recorder.calls,
            *(c for j in jobs.values() for c in j.recorder.calls),
        ):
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
                "cut_sentences": [
                    {"paragraph_id": c.paragraph_id, "start": c.start, "end": c.end}
                    for c in result.cut
                ],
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
                                **({"said": x.said} if x.said else {}),
                            }
                            for pid, x in sent
                        ],
                        "place_rules_version": PLACE_RULES_VERSION,
                    }
                    if sent
                    else {}
                ),
                **{
                    f"{k}s_not_kept": [
                        {"paragraph_id": d.paragraph_id, "reason": d.reason}
                        for d in j.drops[not_kept[k] :]
                    ]
                    for k, j in jobs.items()
                },
                **{f"{k}_rules_version": JOB_VERSIONS[k] for k in jobs},
            },
        )
    return result
