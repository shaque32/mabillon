"""Expert review actions. Every action is a human decision and is written to the audit log.

The actor is always 'expert:<name>'. These are the only functions that set an evidence item to
'accepted', confirm or override a verdict, or confirm an identity link. Nothing here is called
by the pipeline on its own.

A human decision always overrides the AI reviewer: an expert decision is a new row in the
append-only evidence_reviews table, the latest row is the item's status, and the pipeline never
asks the AI about an item that already has a decision.

Verdict confirmations and overrides apply to the verdict of the latest completed pipeline run.
A re-run makes new verdicts, which the expert confirms again. Neither is accepted while a model
rationale on the claim's evidence is withheld for a forbidden word and not yet acknowledged
(core/review/withheld.py). An override stays one, whoever confirms it after.

A decision taken from a page names what that page showed (`seen`, core/review/as_shown.py), and is
refused once that has changed: the expert would sign what they never read.

Phone ownership. Every case01 claim rests on "Item 1 is PETROV's phone, Item 2 is REYES's".
Nothing in the extraction data can raise that above inferred, so the expert stipulates it once
per case with stipulate_device_owner. rules.py counts a confirmed stipulation at tier confirmed,
and every report prints each one as a limitation.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from core import db
from core.audit.invariants import FORBIDDEN_WORDS
from core.contracts import (
    ClaimStatus,
    ClaimType,
    EvidenceStatus,
    IdentityLinkStatus,
    PartAction,
    PartDecision,
    PartFinding,
    ProvenanceTier,
    ReviewDecision,
    ReviewerKind,
    SameEvent,
    Stance,
    StipulationKind,
    StipulationStatus,
    SupportedBasis,
    Verdict,
    canonical_json,
    review_id,
    stipulation_id,
)
from core.review import as_shown, audit_log

if TYPE_CHECKING:
    from core.audit.search_card import Shown, ShownPart

Clock = Callable[[], datetime]


class ReviewError(Exception):
    pass


def _now(clock: Clock | None) -> datetime:
    return (clock or (lambda: datetime.now(UTC)))()


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _expert(actor: str) -> str:
    if not actor.startswith("expert:") or len(actor) <= len("expert:"):
        raise ReviewError(f"actor must be 'expert:<name>', got {actor!r}")
    return actor


@contextmanager
def _deciding(conn: sqlite3.Connection) -> Iterator[None]:
    """The case taken for writing before anything is read, so that nothing changes between what a
    decision is checked against and what it records."""
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        yield


def _refuse_an_old_page(
    conn: sqlite3.Connection,
    claim_id: str,
    seen: str | None,
    evidence_id: str | None = None,
    part: ShownPart | None = None,
    question: Shown | None = None,
) -> None:
    """Nothing is decided from a page that showed another claim, verdict or decision than there is
    now. seen: what the page showed of the verdict, of one record, or of one part or the question
    of the claim search's card (core/review/as_shown.py); None when no page asked."""
    from core.review.status import claim_state  # it imports this package

    if seen is None:
        return
    st, what = claim_state(conn, claim_id), "its sign-off"
    now = as_shown.of_verdict(st) if st else None
    if st and evidence_id is not None:
        now, what = as_shown.of_item(conn, st, evidence_id), "a decision on this record"
    elif st and part is not None:
        now, what = as_shown.of_part(st, part), "the decision on this part"
    elif st and question is not None:
        now, what = as_shown.of_question(st, question), "the answer to this question"
    if now != seen:
        raise ReviewError(
            f"the claim, its verdict or {what} changed after the page opened. Read it as it stands"
            " now, then decide"
        )


# ---------------------------------------------------------------- evidence


def decide_evidence(
    conn: sqlite3.Connection,
    evidence_id: str,
    status: EvidenceStatus,
    actor: str,
    reason: str,
    clock: Clock | None = None,
    *,
    seen: str | None = None,
) -> ReviewDecision:
    """Accept, dismiss or reopen one evidence item. Overrides whatever the AI reviewer decided.
    seen: the page's as_shown.of_item, when a page asked."""
    _expert(actor)
    if not reason.strip():
        raise ReviewError("say why, in one sentence")
    with _deciding(conn):
        of = conn.execute(
            "SELECT a.claim_id FROM evidence_items e LEFT JOIN assumptions a"
            " ON a.id = e.assumption_id WHERE e.id = ?",
            (evidence_id,),
        ).fetchone()
        if of is None:
            raise ReviewError(f"no evidence item {evidence_id}")
        _refuse_an_old_page(conn, of[0], seen, evidence_id)
        seq = (
            conn.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM evidence_reviews WHERE evidence_id = ?",
                (evidence_id,),
            ).fetchone()[0]
            + 1
        )
        now = _now(clock)
        d = ReviewDecision(
            id=review_id(evidence_id, seq),
            evidence_id=evidence_id,
            seq=seq,
            reviewer_kind=ReviewerKind.EXPERT,
            reviewer=actor,
            status=status,
            reason=reason,
            model_run_id=None,
            decided_at_utc=now,
        )
        conn.execute(
            "INSERT INTO evidence_reviews (id, evidence_id, seq, reviewer_kind, reviewer, status,"
            " reason, model_run_id, model_call_id, decided_at_utc)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)",
            (d.id, evidence_id, seq, d.reviewer_kind.value, actor, status.value, reason, _iso(now)),
        )
        audit_log.append(
            conn,
            now,
            actor,
            "evidence.decide",
            # the reason too, so editing it in evidence_reviews no longer matches the log
            {
                "evidence_id": evidence_id,
                "review_id": d.id,
                "status": status.value,
                "reason": reason,
            },
        )
    return d


# ---------------------------------------------------------------- agent proposals


def decide_repair(
    conn: sqlite3.Connection,
    claim_id: str,
    run_id: str,
    attempt: int,
    accept: bool,
    actor: str,
    reason: str,
    clock: Clock | None = None,
) -> None:
    """Accept or reject one testability proposal (core/audit/testability.py) from the claim
    page's card: the try the step proposed for this claim in that audit. Only an acceptance puts
    its assumptions in the case, and only from the next audit on, when the step gives the same
    assumptions again for the same claim text. Nothing is used before then, and the claim's text
    is never changed. One proposal at a time; there is no accept-all."""
    import json

    from core.audit import testability

    _expert(actor)
    if not reason.strip():
        raise ReviewError("say why, in one sentence")
    entry = None
    for (payload_json,) in conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq",
        (testability.REPAIR_ACTION,),
    ):
        p = json.loads(payload_json)
        if (
            p.get("run_id") == run_id
            and p.get("claim_id") == claim_id
            and p.get("attempt") == attempt
            and p.get("outcome") == "proposed"
        ):
            entry = p
    if entry is None:
        raise ReviewError(f"no agent proposal for {claim_id} in that audit")
    if entry.get("claim_sha256") != testability.claim_sha256(conn, claim_id):
        raise ReviewError(
            f"{claim_id} changed after the agent proposed this; the next audit proposes again"
        )
    with conn:
        audit_log.append(
            conn,
            _now(clock),
            actor,
            testability.ACCEPT_ACTION if accept else testability.REJECT_ACTION,
            {
                "claim_id": claim_id,
                "claim_sha256": entry["claim_sha256"],
                "testability": entry.get("testability"),
                "run_id": run_id,
                "attempt": attempt,
                "model_call_id": entry.get("model_call_id"),
                "assumption_ids": sorted(entry.get("assumption_ids") or []),
                "reason": reason.strip(),
                "via": "claim page",
            },
        )


def decide_claim_part(
    conn: sqlite3.Connection,
    claim_id: str,
    part_id: str,
    action: PartAction,
    actor: str,
    reason: str = "",
    *,
    says: PartFinding | None = None,
    on_record: str | None = None,
    clock: Clock | None = None,
    seen: str | None = None,
) -> bool:
    """Decide one part of what the claim search (core/audit/claim_search.py) proposed for a claim,
    from the claim page's card. The decision is on that part as shown (`part_id`,
    contracts.claim_part_id), so a changed answer, search or record needs a new one, and a page
    left open across either decides nothing. Rule 5 of core/audit/rules.py reads it at the next
    verdict re-run.

    ACCEPT and REJECT are on the proposed finding, and REOPEN takes the expert's last decision
    back. OVERRULE needs `says`, what the expert says the part is, and their reason in their own
    words; `on_record` is the record on the card that it rests on. None of them confirms whose an
    account is or what zone a phone was in: those have their own steps. seen: the page's
    as_shown.of_part, when a page asked.

    Returns whether the decision gives the claim another verdict. The entry says so too
    (`moves_verdict`): the claim is then marked as not current until the verdicts are re-run."""
    from core.audit import claim_search, parts_of_claim, search_card

    _expert(actor)
    with _deciding(conn):
        run = _finished_run(conn)
        shown = search_card.shown(conn, run, claim_id)
        part = next((p for p in shown.parts if p.read.id == part_id), None) if shown else None
        if shown is None or part is None:
            raise ReviewError(
                f"no such part in the claim search on screen for {claim_id}; reload the claim"
            )
        if shown.stopped:
            raise ReviewError(f"the claim search's answer no longer counts: {shown.stopped[0]}")
        _refuse_an_old_page(conn, claim_id, seen, part=part)
        if action is PartAction.REOPEN and part.decided is None:
            raise ReviewError("you have no decision on this part to take back")
        if action is PartAction.ACCEPT and part.part.finding == "open":
            raise ReviewError(
                "this part is open, so there is nothing to accept: say what it is, with your reason"
            )
        cited = {r.id for p in shown.parts for r in p.part.records}
        if on_record and (action is not PartAction.OVERRULE or on_record not in cited):
            raise ReviewError("name a record the card shows for this claim")
        now = _now(clock)
        try:
            decided = PartDecision(
                part_id=part_id,
                reviewer_kind=ReviewerKind.EXPERT,
                reviewer=actor,
                action=action,
                finding=says,
                reason=reason.strip(),
                decided_at_utc=now,
            )
        except ValidationError as err:
            why = err.errors()[0]["msg"].removeprefix("Value error, ")
            raise ReviewError(f"not recorded: {why}") from None
        payload = {
            "claim_id": claim_id,
            "run_id": shown.run_id,
            "part": part.n,
            "part_id": part_id,
            "part_sha256": part.sha256,
            "words": part.part.words,
            "finding": part.part.finding,
            "record_ids": [r.id for r in part.part.records],
            **({"says": says.value} if says else {}),
            **({"on_record": on_record} if on_record else {}),
            "reason": reason.strip(),
            "via": "claim page",
        }
        moves = search_card.moves_verdict(conn, run, claim_id, (decided, payload))
        audit_log.append(
            conn,
            now,
            actor,
            claim_search.ACCEPT_ACTION
            if action is PartAction.ACCEPT
            else claim_search.REJECT_ACTION
            if action is PartAction.REJECT
            else parts_of_claim.OVERRULE_ACTION
            if action is PartAction.OVERRULE
            else parts_of_claim.REOPEN_ACTION,
            {**payload, "moves_verdict": moves},
        )
    return moves


def _finished_run(conn: sqlite3.Connection) -> dict:
    """The audit on screen, which a decision on the claim search needs finished."""
    from core import pipeline

    run = pipeline.view_run(conn)
    if run is None or run != pipeline.last_run(conn):
        raise ReviewError("the latest audit has not finished; resume it before deciding this")
    return run


def answer_same_event(
    conn: sqlite3.Connection,
    claim_id: str,
    part_ids: Sequence[str],
    same: bool,
    actor: str,
    reason: str = "",
    clock: Clock | None = None,
    *,
    seen: str | None = None,
) -> bool:
    """An expert's answer to rule 5's one question, "Are these records about the same event?", for
    exactly the parts the card shows. A later answer replaces it. seen: the page's
    as_shown.of_question, when a page asked. Returns whether it gives the claim another verdict."""
    from core.audit import parts_of_claim, search_card

    _expert(actor)
    with _deciding(conn):
        run = _finished_run(conn)
        shown = search_card.shown(conn, run, claim_id)
        if shown is None or sorted(part_ids) != sorted(p.read.id for p in shown.parts):
            raise ReviewError("the parts of this claim changed after the page you read; reload it")
        if not shown.asks_same_event:
            raise ReviewError("this claim has no such question open; reload it")
        _refuse_an_old_page(conn, claim_id, seen, question=shown)
        now = _now(clock)
        answer = SameEvent(
            claim_id=claim_id,
            part_ids=tuple(sorted(part_ids)),
            same=same,
            reviewer=actor,
            reason=reason.strip(),
            decided_at_utc=now,
        )
        moves = search_card.moves_verdict(conn, run, claim_id, same_event=answer)
        audit_log.append(
            conn,
            now,
            actor,
            parts_of_claim.SAME_EVENT_ACTION,
            {
                "claim_id": claim_id,
                "run_id": shown.run_id,
                "part_ids": sorted(part_ids),
                "same": same,
                "reason": reason.strip(),
                "via": "claim page",
                "moves_verdict": moves,
            },
        )
    return moves


def confirm_agent_fail(
    conn: sqlite3.Connection,
    claim_id: str,
    check_id: str,
    actor: str,
    reason: str,
    clock: Clock | None = None,
    *,
    seen: str,
) -> None:
    """Confirm one failed check on an assumption the testability step proposed, from the claim
    page (rules 0.4.0, rule 1a). Until then the failure does not contradict the claim, since an
    examiner may have accepted a wrong phone or time window. Once confirmed it counts from the
    next verdict run, for as long as the check fails exactly that way. Only a failure the audit
    on screen shows as waiting can be confirmed, and only as the expert saw it: `seen` is the
    page's testability.seen_sha256 (the failure, its proposal and the claim text), so a page
    left open across a later audit whose check failed another way, or across a claim edit,
    confirms nothing (Codex on #166 and #168). A rejection of the proposal undoes a confirm."""
    from core import pipeline
    from core.audit import testability

    _expert(actor)
    if not reason.strip():
        raise ReviewError("say why, in one sentence")
    run = pipeline.view_run(conn)
    accepted = testability.accepted_in(conn, run)
    items = (run or {}).get("manifest", {}).get(claim_id)
    if claim_id not in accepted or items is None:
        raise ReviewError(f"no agent proposal for {claim_id} in the audit on screen")
    ids, sha = accepted[claim_id]
    checks = pipeline.load_checks(conn, items["checks"])
    assumptions = pipeline.load_assumptions(conn, items["assumptions"])
    check = next(
        (
            c
            for c in testability.awaiting(conn, accepted, claim_id, assumptions, checks)
            if c.id == check_id
        ),
        None,
    )
    if check is None:
        raise ReviewError(
            "this failed check is not waiting for you in the audit on screen; reload the claim"
        )
    if testability.seen_sha256((ids, sha), check) != seen:
        raise ReviewError(
            "the claim, the agent's proposal or this check's failure changed after the page you "
            "read; reload the claim and read the failure again"
        )
    with conn:
        audit_log.append(
            conn,
            _now(clock),
            actor,
            testability.CONFIRM_ACTION,
            {
                "claim_id": claim_id,
                "claim_sha256": sha,
                "assumption_ids": sorted(ids),
                "assumption_id": check.assumption_id,
                "check_id": check.id,
                "check_name": check.check_name,
                "check_sha256": testability.check_sha256(check),
                "run_id": (run or {}).get("run_id"),
                "reason": reason.strip(),
                "via": "claim page",
            },
        )


def answer_near_miss(
    conn: sqlite3.Connection,
    claim_id: str,
    check_id: str,
    confirm: bool,
    actor: str,
    reason: str,
    clock: Clock | None = None,
    *,
    seen: str,
) -> None:
    """Answer one near miss from the claim page (rules 0.9.0, rule 1c; core/audit/near_miss.py):
    yes, the claim is about this record, or this date, and is wrong about it, or no. It answers
    every result that names the same thing the same way (near_miss.groups), an entry each. A yes
    counts from the next verdict run; a later no takes it back. Only a near miss the audit on
    screen shows can be answered, and only as the expert saw it: `seen` is the page's
    near_miss.group_seen, so a page left open across a later audit or a claim edit records
    nothing."""
    from core import pipeline
    from core.audit import near_miss, testability

    _expert(actor)
    if not reason.strip():
        raise ReviewError("say why, in one sentence")
    run = pipeline.view_run(conn)
    items = (run or {}).get("manifest", {}).get(claim_id)
    found = (
        near_miss.shown(
            conn,
            claim_id,
            pipeline.load_assumptions(conn, items["assumptions"]),
            pipeline.load_checks(conn, items["checks"]),
        )
        if items
        else []
    )
    group = next((g for g in near_miss.groups(found) if check_id in {n.check.id for n in g}), None)
    if group is None:
        raise ReviewError("the audit on screen shows no such near miss; reload the claim")
    if near_miss.group_seen(group) != seen:
        raise ReviewError(
            "the claim or what Mabillon found changed after the page you read; reload the claim "
            "and read it again"
        )
    now = _now(clock)
    with conn:
        for x in group:
            audit_log.append(
                conn,
                now,
                actor,
                near_miss.CONFIRM_ACTION if confirm else near_miss.OPEN_ACTION,
                {
                    "claim_id": claim_id,
                    "claim_sha256": near_miss.claim_sha256(conn, claim_id),
                    "assumption_id": x.assumption.id,
                    "check_id": x.check.id,
                    "check_name": x.check.check_name,
                    "check_sha256": testability.check_sha256(x.check),
                    "seen_sha256": x.seen,
                    "run_id": (run or {}).get("run_id"),
                    "reason": reason.strip(),
                    "via": "claim page",
                },
            )


# ---------------------------------------------------------------- verdicts


def _current_verdict(conn: sqlite3.Connection, claim_id: str) -> tuple[str, str]:
    """(verdict id, verdict) in the run the screen shows: the latest completed run, or an
    audit that has not finished (pipeline.view_run()), whose finished claims are reviewable."""
    from core import pipeline  # core.pipeline imports this package

    run = pipeline.view_run(conn)
    if run is not None and run.get("partial"):
        row = conn.execute(
            "SELECT id, verdict FROM verdicts WHERE claim_id = ? AND pipeline_run_id = ?",
            (claim_id, run["run_id"]),
        ).fetchone()
        if row is None:
            raise ReviewError(f"labeling of {claim_id} is not finished; no verdict yet")
        return row[0], row[1]
    row = conn.execute(
        "SELECT v.id, v.verdict FROM verdicts v JOIN pipeline_runs r ON r.id = v.pipeline_run_id"
        " WHERE v.claim_id = ? AND r.status = 'completed'"
        " ORDER BY r.started_at_utc DESC, r.id DESC LIMIT 1",
        (claim_id,),
    ).fetchone()
    if row is None:
        raise ReviewError(f"no verdict for {claim_id}; run the audit first")
    return row[0], row[1]


def _withheld_acknowledged(conn: sqlite3.Connection, claim_id: str) -> None:
    """Sign-off waits until the expert has acknowledged every withheld rationale on the claim."""
    from core.review import withheld  # withheld imports this module

    left = withheld.waiting(conn, claim_id)
    if left:
        raise ReviewError(
            f"acknowledge the {len(left)} withheld model rationale(s) on this claim first: "
            + ", ".join(w.evidence_id for w in left)
        )


def confirm_verdict(
    conn: sqlite3.Connection,
    claim_id: str,
    actor: str,
    note: str = "",
    clock: Clock | None = None,
    *,
    seen: str | None = None,
) -> bool:
    """The expert's sign-off on the verdict the screen shows. An override stays an override, with
    its note and the name of the expert who set it: only the log says who confirmed it since, and
    its entry names that expert (`override_by`). Before this, a confirm took both, and the
    expert's own verdict read as one the rules gave. Returns whether it is an override."""
    _expert(actor)
    with _deciding(conn):
        vid, verdict = _current_verdict(conn, claim_id)
        _refuse_an_old_page(conn, claim_id, seen)
        _withheld_acknowledged(conn, claim_id)
        by, override = conn.execute(
            "SELECT confirmed_by, override_note FROM verdicts WHERE id = ?", (vid,)
        ).fetchone()
        payload = {"verdict_id": vid, "verdict": verdict, "note": note}
        if override is None:
            conn.execute("UPDATE verdicts SET confirmed_by = ? WHERE id = ?", (actor, vid))
        else:
            payload["override_by"] = by
        audit_log.append(conn, _now(clock), actor, "verdict.confirm", payload)
    return override is not None


CHECKED_REASON = "Rule 3c': every core assumption passed its code checks"


def _rules_checked(conn: sqlite3.Connection, vid: str) -> bool:
    """The rules supported this verdict by code checks alone (rule 3c'): it cites no evidence
    and its stored reasons, which an override never changes, give the rule 3c' support."""
    reasons_json, cited_json = conn.execute(
        "SELECT reasons_json, cited_json FROM verdicts WHERE id = ?", (vid,)
    ).fetchone()
    if json.loads(cited_json).get("evidence"):
        return False
    return any(str(r).startswith(CHECKED_REASON) for r in json.loads(reasons_json))


PARTS_REASON = "Rule 5b: every part of the claim is shown by what it rests on"


def _rules_by_parts(conn: sqlite3.Connection, vid: str) -> bool:
    """The rules supported this verdict by the parts of the claim an expert decided (rule 5b,
    rules 0.12.0): its stored reasons, which an override never changes, say so."""
    (reasons_json,) = conn.execute(
        "SELECT reasons_json FROM verdicts WHERE id = ?", (vid,)
    ).fetchone()
    return any(
        str(r).startswith(PARTS_REASON) and str(r).endswith("(expert-confirmed).")
        for r in json.loads(reasons_json)
    )


def _accepted_support(conn: sqlite3.Connection, claim_id: str, vid: str) -> tuple[str, ...]:
    """The claim's supporting items an expert accepted, in the run whose verdict `vid` is: on a
    core assumption, on an observed record, latest decision 'accepted' (only decide_evidence
    sets that). The same items rule 3c counts (core/audit/rules.py)."""
    from core import pipeline  # core.pipeline imports this package

    run = pipeline.view_run(conn)
    items = (run or {}).get("manifest", {}).get(claim_id)
    row = conn.execute("SELECT pipeline_run_id FROM verdicts WHERE id = ?", (vid,)).fetchone()
    if run is None or items is None or row is None or row[0] != run["run_id"]:
        return ()
    core = {a.id for a in pipeline.load_assumptions(conn, items["assumptions"]) if a.is_core}
    return tuple(
        sorted(
            x.id
            for x in pipeline.load_evidence(conn, items["evidence"])
            if x.assumption_id in core
            and x.stance is Stance.SUPPORTS
            and x.status is EvidenceStatus.ACCEPTED
            and x.tier is ProvenanceTier.OBSERVED
        )
    )


def override_verdict(
    conn: sqlite3.Connection,
    claim_id: str,
    verdict: Verdict,
    actor: str,
    note: str,
    clock: Clock | None = None,
    *,
    seen: str | None = None,
) -> None:
    """The expert's own verdict. The report shows it as an expert override, with the note.

    Supported needs the expert's own acceptance of the claim's support (CLAUDE.md: a claim is
    never SUPPORTED without an expert accepting its supporting evidence; VerdictDecision: a
    SUPPORTED verdict cites evidence). So an override to Supported is refused until the expert
    has accepted at least one supporting item on an observed record of a core assumption, and
    the verdict then cites those items, logged with the override so a bundle replays it. Before
    this, an override to Supported on a verdict citing nothing was stored and then could not be
    read, which took down every page of the case. Two exceptions, both back to what the rules
    gave: a verdict they supported by code checks alone (rule 3c', rules 0.5.0) keeps the checked
    basis and its cited checks, since that support needs no reviewer, and one they supported by
    the parts of the claim an expert decided (rule 5b, rules 0.12.0) keeps those."""
    from core import pipeline  # core.pipeline imports this package

    _expert(actor)
    if not note.strip():
        raise ReviewError("an override needs a note saying why")
    with _deciding(conn):
        vid, was = _current_verdict(conn, claim_id)
        _refuse_an_old_page(conn, claim_id, seen)
        _withheld_acknowledged(conn, claim_id)
        payload: dict[str, object] = {"verdict_id": vid, "verdict": verdict.value, "was": was}
        if verdict == Verdict.SUPPORTED and _rules_checked(conn, vid):
            # The rules supported this verdict by code checks alone (rule 3c'): it cites checks and
            # no evidence, and a confirmed basis must cite evidence, so it keeps the checked basis.
            # The label still says expert override.
            basis: str | None = SupportedBasis.CHECKED.value
        elif verdict == Verdict.SUPPORTED and _rules_by_parts(conn, vid):
            basis = SupportedBasis.CONFIRMED.value
        elif verdict == Verdict.SUPPORTED:
            support = _accepted_support(conn, claim_id, vid)
            if not support:
                raise ReviewError(
                    "Supported needs supporting evidence you accepted: accept at least one "
                    "supporting record on this claim first (under What has to be true), then "
                    "override or re-run the verdicts"
                )
            # The verdicts table ties SUPPORTED to a supported_basis; an override records the
            # expert as the basis, and cites the support the expert accepted.
            basis = SupportedBasis.CONFIRMED.value
            payload["cited_evidence_ids"] = list(support)
        else:
            basis = None
        payload["note"] = note
        conn.execute(
            "UPDATE verdicts SET verdict = ?, supported_basis = ?, confirmed_by = ?,"
            " override_note = ? WHERE id = ?",
            (verdict.value, basis, actor, note, vid),
        )
        if "cited_evidence_ids" in payload:
            (cited_json,) = conn.execute(
                "SELECT cited_json FROM verdicts WHERE id = ?", (vid,)
            ).fetchone()
            cited = json.loads(cited_json)
            cited["evidence"] = payload["cited_evidence_ids"]
            conn.execute(
                "UPDATE verdicts SET cited_json = ? WHERE id = ?", (canonical_json(cited), vid)
            )
        # Read it back as the contract reads it, so no override stores a verdict that cannot
        # be loaded: a failure rolls the update back.
        (run_id,) = conn.execute(
            "SELECT pipeline_run_id FROM verdicts WHERE id = ?", (vid,)
        ).fetchone()
        try:
            pipeline.load_verdict(conn, claim_id, run_id)
        except pipeline.StoredVerdictInvalid as err:
            raise ReviewError(f"not stored: {err}") from err
        audit_log.append(conn, _now(clock), actor, "verdict.override", payload)


# ---------------------------------------------------------------- claims


def add_claim(
    conn: sqlite3.Connection,
    claim_id: str,
    paragraph_id: str,
    text: str,
    claim_type: ClaimType,
    actor: str,
    clock: Clock | None = None,
) -> None:
    """A claim the expert wrote or entered. model_run_id stays NULL. Its id is how every page and
    the report call it, so an id that holds a word Mabillon never prints is refused here."""
    _expert(actor)
    if FORBIDDEN_WORDS.search(claim_id):
        raise ReviewError(
            "that id holds a word Mabillon never prints as its own, and pages call a claim by its"
            " id. Give the claim another one, such as a number"
        )
    with conn:
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
            " VALUES (?, ?, ?, ?, ?, NULL)",
            (claim_id, paragraph_id, text, claim_type.value, ClaimStatus.ACCEPTED.value),
        )
        audit_log.append(
            conn,
            _now(clock),
            actor,
            "claim.add",
            {
                "claim_id": claim_id,
                "paragraph_id": paragraph_id,
                "text": text,
                "claim_type": claim_type.value,
            },
        )


def set_claim_status(
    conn: sqlite3.Connection,
    claim_id: str,
    status: ClaimStatus,
    actor: str,
    text: str | None = None,
    clock: Clock | None = None,
) -> None:
    """Accept, edit (with new text) or remove a claim."""
    _expert(actor)
    if status == ClaimStatus.PROPOSED:
        raise ReviewError("only the claim extractor proposes claims")
    if (status == ClaimStatus.EDITED) != (text is not None):
        raise ReviewError("pass new text exactly when the status is 'edited'")
    row = conn.execute("SELECT status, text FROM claims WHERE id = ?", (claim_id,)).fetchone()
    if row is None:
        raise ReviewError(f"no claim {claim_id}")
    with conn:
        conn.execute(
            "UPDATE claims SET status = ?, text = ? WHERE id = ?",
            (status.value, text if text is not None else row[1], claim_id),
        )
        audit_log.append(
            conn,
            _now(clock),
            actor,
            "claim.status",
            {
                "claim_id": claim_id,
                "status": status.value,
                "was": row[0],
                "text": text,
                "was_text": row[1],
            },
        )


def set_type_back(
    conn: sqlite3.Connection, claim_id: str, actor: str, clock: Clock | None = None
) -> ClaimType:
    """Give a claim whose type code changed (core/claims/safe_type.py) the type the model gave it
    again, and nothing else: no other claim, no other type, never the claim's words. The rules
    may then let checks alone support it, so it is the expert's own logged decision. Returns the
    type."""
    from core.claims.left_out import retyped
    from core.claims.safe_type import TYPE_BACK_ACTION

    _expert(actor)
    row = conn.execute("SELECT claim_type, status FROM claims WHERE id = ?", (claim_id,)).fetchone()
    if row is None:
        raise ReviewError(f"no claim {claim_id}")
    if row[1] == ClaimStatus.REMOVED.value:
        raise ReviewError("this claim was removed")
    moved = retyped(conn).get(claim_id)
    if moved is None:
        raise ReviewError("code did not change this claim's type, so there is nothing to set back")
    if moved.back_by or row[0] != moved.code:
        raise ReviewError(f"this claim's type is already {row[0].replace('_', ' ')}")
    if conn.execute("SELECT 1 FROM pipeline_runs WHERE status = 'running' LIMIT 1").fetchone():
        raise ReviewError("the audit is running; set the type back when it ends")
    back = ClaimType(moved.model)
    with conn:
        conn.execute("UPDATE claims SET claim_type = ? WHERE id = ?", (back.value, claim_id))
        audit_log.append(
            conn,
            _now(clock),
            actor,
            TYPE_BACK_ACTION,
            {
                "claim_id": claim_id,
                "claim_type": back.value,
                "was": moved.code,
                "words": moved.words,
            },
        )
    return back


# ---------------------------------------------------------------- identity


def decide_identity_link(
    conn: sqlite3.Connection,
    link_id: str,
    status: IdentityLinkStatus,
    actor: str,
    note: str = "",
    clock: Clock | None = None,
) -> None:
    """Confirm, reject or leave unresolved a link. Links never merge on their own.

    Only 'confirmed' raises the link to tier confirmed, and only a confirmed link counts in a
    check. Any other decision puts the tier back to inferred. The expert can change a decision
    later; each one is a new audit-log entry.
    """
    _expert(actor)
    decided = (
        IdentityLinkStatus.CONFIRMED,
        IdentityLinkStatus.REJECTED,
        IdentityLinkStatus.UNRESOLVED,
    )
    if status not in decided:
        raise ReviewError("an expert decision on a link is 'confirmed', 'rejected' or 'unresolved'")
    if status is not IdentityLinkStatus.UNRESOLVED and not note.strip():
        raise ReviewError("say why, in one sentence")
    row = conn.execute("SELECT status FROM identity_links WHERE id = ?", (link_id,)).fetchone()
    if row is None:
        raise ReviewError(f"no identity link {link_id}")
    now = _now(clock)
    tier = (
        ProvenanceTier.CONFIRMED
        if status == IdentityLinkStatus.CONFIRMED
        else ProvenanceTier.INFERRED
    )
    with conn:
        conn.execute(
            "UPDATE identity_links SET status = ?, tier = ?, decided_by = ?,"
            " decided_at_utc = ? WHERE id = ?",
            (status.value, tier.value, actor, _iso(now), link_id),
        )
        audit_log.append(
            conn,
            now,
            actor,
            "identity.decide",
            {"link_id": link_id, "status": status.value, "was": row[0], "note": note},
        )


def link_account(
    conn: sqlite3.Connection,
    account_id: str,
    person_id: str,
    actor: str,
    note: str,
    clock: Clock | None = None,
) -> str:
    """The expert links an account to a person themselves (a link code did not propose).
    It is the expert's own decision, so it is confirmed at once. Returns the link id."""
    _expert(actor)
    if not note.strip():
        raise ReviewError("say why, in one sentence")
    if conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone() is None:
        raise ReviewError(f"no account {account_id}")
    if conn.execute("SELECT 1 FROM persons WHERE id = ?", (person_id,)).fetchone() is None:
        raise ReviewError(f"no person {person_id}")
    lid = f"link:{account_id}|{person_id}"
    if conn.execute("SELECT 1 FROM identity_links WHERE id = ?", (lid,)).fetchone():
        decide_identity_link(conn, lid, IdentityLinkStatus.CONFIRMED, actor, note, clock)
        return lid
    now = _now(clock)
    with conn:
        conn.execute(
            "INSERT INTO identity_links (id, account_id, person_id, status, tier, basis,"
            " decided_by, decided_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                lid,
                account_id,
                person_id,
                IdentityLinkStatus.CONFIRMED.value,
                ProvenanceTier.CONFIRMED.value,
                f"Linked by {actor}: {note.strip()}",
                actor,
                _iso(now),
            ),
        )
        audit_log.append(
            conn,
            now,
            actor,
            "identity.link",
            {"link_id": lid, "account_id": account_id, "person_id": person_id, "note": note},
        )
    return lid


def add_person(conn: sqlite3.Connection, name: str, actor: str, clock: Clock | None = None) -> str:
    """The expert adds a person the government document names, written as the document writes
    it ("ALEXANDER SOKOLOV"). A person is only a name: nothing ties them to an account until an
    expert confirms a link. Refused when the name would make another person's name ambiguous
    for the assumption filler (same whole name or same surname). Returns the person id."""
    from core.identity import phone_users
    from core.identity.links import tokens

    _expert(actor)
    name = " ".join(name.split())
    if not tokens(name) or len(name) > 120:
        raise ReviewError("enter the name as the document writes it (up to 120 characters)")
    clash = person_clash(conn, name)
    if clash is not None:
        raise ReviewError(clash[1])
    pid = phone_users.somebody_new(conn, name)
    now = _now(clock)
    with conn:
        conn.execute(
            "INSERT INTO persons (id, name, created_by) VALUES (?, ?, ?)", (pid, name, actor)
        )
        audit_log.append(conn, now, actor, "person.add", {"person_id": pid, "name": name})
    return pid


def person_clash(conn: sqlite3.Connection, name: str) -> tuple[str, str] | None:
    """What a new person of this name would also match, so that the audit could not tell the two
    apart: what it is ("Daniel Petrov"), and the sentence that refuses the name. None when the
    name can be added."""
    from core.identity.aliases import meant_by, name_keys
    from core.review import account_names

    for pid, other, alias in meant_by(conn, name):
        called = f", whom the document also calls {alias}" if alias else ""
        return other, (
            f"{name} would also match {other} ({pid}){called}; the audit could not tell them apart"
        )
    taken = name_keys(name)
    for f, what in account_names.forms(conn).items():
        if f in taken:  # a number named first (Codex on #209)
            return what, (
                f"{name} would also match {what}, as the expert named it; the audit could not "
                "tell them apart"
            )
    return None


def remove_person(
    conn: sqlite3.Connection, person_id: str, actor: str, clock: Clock | None = None
) -> None:
    """Remove a person the expert added, with their undecided and rejected links. Refused for a
    phone owner (withdraw the stipulation instead) and for a person with a confirmed link
    (reject it first), so nothing an expert confirmed disappears silently. The person's aliases
    go with them, named in the log entry."""
    _expert(actor)
    row = conn.execute("SELECT name FROM persons WHERE id = ?", (person_id,)).fetchone()
    if row is None:
        raise ReviewError(f"no person {person_id}")
    if conn.execute("SELECT 1 FROM stipulations WHERE person_id = ?", (person_id,)).fetchone():
        raise ReviewError("this person is a phone owner; change the stipulation instead")
    if conn.execute(
        "SELECT 1 FROM identity_links WHERE person_id = ? AND status = 'confirmed'", (person_id,)
    ).fetchone():
        raise ReviewError("reject this person's confirmed links first")
    with conn:
        _take_out(conn, person_id, actor, _now(clock))


def _take_out(
    conn: sqlite3.Connection, person_id: str, actor: str, now: datetime, user_of: str = ""
) -> None:
    """Take a person out of the case with their links and other names, inside the caller's
    transaction. user_of: the phone that has another user now, for somebody who leaves with it."""
    from core.identity.aliases import stored as stored_aliases

    (name,) = conn.execute("SELECT name FROM persons WHERE id = ?", (person_id,)).fetchone()
    gone = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM identity_links WHERE person_id = ? ORDER BY id", (person_id,)
        )
    ]
    aliases = [a.alias for a in stored_aliases(conn) if a.person_id == person_id]
    conn.execute("DELETE FROM identity_links WHERE person_id = ?", (person_id,))
    if aliases:
        conn.execute("DELETE FROM person_aliases WHERE person_id = ?", (person_id,))
    conn.execute("DELETE FROM persons WHERE id = ?", (person_id,))
    said = {
        "person_id": person_id,
        "name": name,
        "links_removed": gone,
        "aliases_removed": aliases,
    }
    audit_log.append(
        conn, now, actor, "person.remove", said | ({"user_of": user_of} if user_of else {})
    )


def check_user(conn: sqlite3.Connection, device_id: str, person_name: str) -> None:
    """Refuse a statement that names nobody, or a phone the case does not have."""
    if not person_name.strip():
        raise ReviewError("person name is empty")
    if not conn.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone():
        raise ReviewError(f"no device {device_id}")


def stipulate_device_owner(
    conn: sqlite3.Connection,
    device_id: str,
    person_name: str,
    actor: str,
    clock: Clock | None = None,
    *,
    person_id: str | None = None,
    apart_from: Collection[str] | None = None,
) -> str:
    """The expert stipulates who used a device. Returns the stipulation id.

    This is a case-level statement the expert makes, not a finding: Mabillon never verifies it.
    Reports print every confirmed stipulation as a limitation.

    person_id: who that is, when the expert says it is somebody the case has or had: the user of
    another phone, a person the document names, or this phone's own user, whose name was written
    wrong. They are called person_name from then on, on every phone. Without one, the name means
    whom it meant in an earlier statement about this phone, or somebody new, never a person from
    elsewhere in the case: nothing here joins two people by itself. apart_from: the expert said it
    is another person than these, whom they were shown, so it is somebody new.

    What an expert confirmed for an earlier user of the phone stays theirs. With nothing confirmed
    for them they leave the case (`_let_go`). A statement that says nothing new records nothing."""
    from core.identity import phone_users

    _expert(actor)
    sid = stipulation_id(StipulationKind.DEVICE_OWNER, device_id)
    with _deciding(conn):
        check_user(conn, device_id, person_name)
        if person_id is None:
            person_id = phone_users.id_for(conn, device_id, person_name, apart_from)
        elif person_id not in phone_users.everybody(conn):
            raise ReviewError(f"no person {person_id}")
        stated = conn.execute(
            "SELECT person_id, status FROM stipulations WHERE id = ?", (sid,)
        ).fetchone()
        had = conn.execute("SELECT name FROM persons WHERE id = ?", (person_id,)).fetchone()
        renamed = had is not None and had[0] != person_name
        if stated == (person_id, StipulationStatus.CONFIRMED.value) and not renamed:
            return sid
        now = _now(clock)
        who: dict[str, Any] = {"name_was": had[0]} if renamed else {}
        called = phone_users.everybody(conn) if apart_from else {}
        if others := [
            _somebody(conn, p, called[p], device_id) for p in apart_from or () if p in called
        ]:
            who["another_than"] = others
        conn.execute(
            "INSERT INTO persons (id, name, created_by) VALUES (?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET name = excluded.name",
            (person_id, person_name, actor),
        )
        # what is stated of their other phones names them too
        for phone in [device_id, *(_phones_of(conn, person_id, device_id) if renamed else ())]:
            _state_user(conn, phone, person_id, person_name, actor, now, who)
        if stated is not None and stated[0] != person_id:
            _let_go(conn, stated[0], device_id, actor, now)
    return sid


def _state_user(
    conn: sqlite3.Connection,
    device_id: str,
    person_id: str,
    name: str,
    actor: str,
    now: datetime,
    who: Mapping[str, Any],
) -> None:
    """One phone's statement and its log entry. who: what the expert said of who that is: the name
    this person had until now, and whom they are not."""
    sid = stipulation_id(StipulationKind.DEVICE_OWNER, device_id)
    statement = f"{name} used {_phone(conn, device_id)}."
    conn.execute(
        "INSERT INTO stipulations (id, kind, subject_id, person_id, statement, status,"
        " decided_by, decided_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(id) DO UPDATE SET person_id = excluded.person_id,"
        " statement = excluded.statement, status = excluded.status,"
        " decided_by = excluded.decided_by, decided_at_utc = excluded.decided_at_utc",
        (
            sid,
            StipulationKind.DEVICE_OWNER.value,
            device_id,
            person_id,
            statement,
            StipulationStatus.CONFIRMED.value,
            actor,
            _iso(now),
        ),
    )
    said = {
        "stipulation_id": sid,
        "person": name,
        "statement": statement,
        "person_id": person_id,
        **who,
    }
    if also := _phones_of(conn, person_id, device_id):
        said["also_used"] = [_phone(conn, d) for d in also]
    audit_log.append(conn, now, actor, "stipulation.confirm", said)


def _phone(conn: sqlite3.Connection, device_id: str) -> str:
    """A phone as a statement and the log name it: its label, and its id in brackets."""
    (label,) = conn.execute("SELECT label FROM devices WHERE id = ?", (device_id,)).fetchone()
    return f"{label} ({device_id})"


def _phones_of(conn: sqlite3.Connection, person_id: str, but: str) -> list[str]:
    """The other phones this person is stated to have used."""
    return [
        r[0]
        for r in conn.execute(
            "SELECT subject_id FROM stipulations WHERE person_id = ? AND subject_id != ?"
            " AND status = ? ORDER BY subject_id",
            (person_id, but, StipulationStatus.CONFIRMED.value),
        )
    ]


def _somebody(conn: sqlite3.Connection, person_id: str, name: str, but: str) -> str:
    """A person as the log names them beside a statement about the phone `but`: their name, and the
    other phones that tell them apart from somebody of that name."""
    phones = " and ".join(_phone(conn, d) for d in _phones_of(conn, person_id, but))
    return f"{name} ({person_id})" + (f", who used {phones}" if phones else "")


def _let_go(
    conn: sqlite3.Connection, person_id: str, device_id: str, actor: str, now: datetime
) -> None:
    """Somebody who no longer is any phone's user leaves the case, unless the case has them for
    another reason: the expert added them by name, or confirmed an account or gave another name for
    them. Left in, a name with a slip in it would be a second person, whom every claim with that
    last name could mean as well."""
    from core.identity import phone_users

    used = conn.execute("SELECT 1 FROM stipulations WHERE person_id = ?", (person_id,)).fetchone()
    if used or phone_users.holds(conn, person_id) or person_id in phone_users.added(conn):
        return
    _take_out(conn, person_id, actor, now, _phone(conn, device_id))


def withdraw_stipulation(
    conn: sqlite3.Connection,
    stipulation_id_: str,
    actor: str,
    clock: Clock | None = None,
    *,
    seen: str | None = None,
) -> None:
    """Take back a statement of who used a phone. seen: the user the page showed, whom alone it
    withdraws."""
    _expert(actor)
    with _deciding(conn):
        row = conn.execute(
            "SELECT subject_id FROM stipulations WHERE id = ?", (stipulation_id_,)
        ).fetchone()
        if row is None:
            raise ReviewError(f"no stipulation {stipulation_id_}")
        if seen is not None and seen != as_shown.of_user(conn, row[0]):
            raise ReviewError(
                "who used this phone changed after the page opened. Read it as it stands now, then"
                " decide"
            )
        now = _now(clock)
        conn.execute(
            "UPDATE stipulations SET status = ?, decided_by = ?, decided_at_utc = ? WHERE id = ?",
            (StipulationStatus.REJECTED.value, actor, _iso(now), stipulation_id_),
        )
        audit_log.append(
            conn, now, actor, "stipulation.withdraw", {"stipulation_id": stipulation_id_}
        )


def name_device(
    conn: sqlite3.Connection,
    device_id: str,
    names: list[str],
    actor: str,
    clock: Clock | None = None,
) -> list[str]:
    """The expert records the names the government document uses for a device ("TARGET
    PHONE", "Item 1"), so the assumption filler can tell which phone a claim names. The list
    replaces the device's earlier names; an empty list clears them. It is the expert's
    statement, not a finding: the report lists each name with who gave it and when. Refused
    when a name would also match another device, so a phone name never reaches two devices.
    Returns the names as recorded."""
    from core.identity.aliases import forms as alias_forms
    from core.review import account_names
    from core.review.device_names import ACTION, keys, logged_names, name_key

    _expert(actor)
    dev = conn.execute("SELECT label FROM devices WHERE id = ?", (device_id,)).fetchone()
    if dev is None:
        raise ReviewError(f"no device {device_id}")
    clean: list[str] = []
    for raw in names:
        name = " ".join(raw.split())
        if not name or len(name) > 80:
            raise ReviewError("enter each name as the document writes it (up to 80 characters)")
        if name_key(name) not in {name_key(n) for n in clean}:
            clean.append(name)
    taken = logged_names(conn)
    for did, sid, label in conn.execute("SELECT id, source_id, label FROM devices ORDER BY id"):
        if did == device_id:
            continue
        theirs = set().union(*(keys(x) for x in (did, sid, label, *taken.get(did, [])) if x))
        for name in clean:
            if keys(name) & theirs:  # with or without a leading "the"
                raise ReviewError(f"{name} already names {label} ({did})")
    numbers = account_names.forms(conn)
    for name in clean:
        clash = sorted(alias_forms(name) & numbers.keys())
        if clash:
            raise ReviewError(f"{name} already names {numbers[clash[0]]}")
    now = _now(clock)
    with conn:
        audit_log.append(
            conn, now, actor, ACTION, {"device_id": device_id, "label": dev[0], "names": clean}
        )
    return clean


def set_device_zone(
    conn: sqlite3.Connection,
    device_id: str,
    zone: str,
    actor: str,
    clock: Clock | None = None,
    shown_file: str | None = None,
) -> str | None:
    """The expert gives the time zone a phone kept time in, when its extraction records none
    (some Android exports carry no device zone), or one in words Mabillon cannot read
    ("(UTC-05:00) Indiana (East)"), which it lists as written. Without one, no time range on the
    phone can be read and every timed claim on it stays untested. It is the expert's statement,
    not a finding: the report lists it with who gave it and when. The zone is an IANA name
    ("America/New_York"); an abbreviation ("EST") or an offset is refused, since it does not
    say when the clocks change. Refused when the extraction records a zone Mabillon reads: an
    expert never replaces the source's own. Refused too for a phone its import found to have
    changed zone (core.zones.recorded_spans): one zone would be read at every instant, after the
    change too. An empty zone clears it. `shown_file`, as for answer_zone_question, refuses a
    zone once another file holds the phone's id. The entry names the phone's file, so the zone is
    never read for a phone from another file. Returns the zone as recorded."""
    from core.zones import (
        FILE_KEY,
        GIVEN_ACTION,
        ZONE_CHANGED,
        device_files,
        recorded_spans,
        stated_zone,
        zone_info,
    )

    _expert(actor)
    if conn.in_transaction:  # the caller's own writes first (a joined write keeps them)
        conn.commit()
    with db.together(conn) as conn:  # read and written as one
        dev = conn.execute(
            "SELECT label, timezone FROM devices WHERE id = ?", (device_id,)
        ).fetchone()
        if dev is None:
            raise ReviewError(f"no device {device_id}")
        sha = device_files(conn).get(device_id, "")
        _same_file(sha, shown_file)
        label, recorded = dev
        if stated_zone(recorded):
            raise ReviewError(f"the extraction records this phone's zone ({recorded}); it is kept")
        name = zone.strip()
        if name and device_id in recorded_spans(conn):
            raise ReviewError(f"no zone can be given: {ZONE_CHANGED}")
        if name and (zone_info(name) is None or "/" not in name):
            raise ReviewError(
                "enter the zone as a place name, such as America/New_York, not an abbreviation"
            )
        audit_log.append(
            conn,
            _now(clock),
            actor,
            GIVEN_ACTION,
            {
                "device_id": device_id,
                "label": label,
                "zone": name or None,
                FILE_KEY: sha,
                # the file's own words for its zone, when it states one Mabillon cannot read
                **({"file_says": recorded} if recorded else {}),
            },
        )
    return name or None


def answer_zone_question(
    conn: sqlite3.Connection,
    device_id: str,
    answer: str,
    actor: str,
    clock: Clock | None = None,
    shown_file: str | None = None,
) -> str:
    """The expert answers, once per phone, the question the phone-zone hold asks (signed
    2026-12-25, core/audit/zone_hold.py): "Was this phone in <zone> on every date its claims
    name?" `answer` is one of zone_hold.KEPT, OTHER or UNKNOWN; none is chosen in advance. It
    is the expert's statement, not a finding: the report lists it with who gave it and when. Only
    "Yes, it kept this zone" lets results that another zone would change stand; the other two
    keep them waiting, and "I don't know" lists the phone in Limitations. The answer can be
    changed later: the claims it touches read "Not current" until the next audit. Refused for a
    phone whose zone its file does not state (nothing to ask). `shown_file`, the SHA-256 of the
    phone's file as the page showed it, refuses an answer once another file holds the phone's id
    (one removed and another added under its name meanwhile). The phone, its zone and its file
    are read in the same write as the entry. Returns the answer recorded."""
    from core.audit import zone_hold

    _expert(actor)
    if answer not in {k for k, _ in zone_hold.CHOICES}:
        raise ReviewError("choose one of the three answers")
    if conn.in_transaction:  # the caller's own writes first (a joined write keeps them)
        conn.commit()
    with db.together(conn) as conn:  # read and written as one
        asked = {did: (label, zone) for did, label, zone in zone_hold.asked(conn)}
        if device_id not in asked:
            raise ReviewError(f"no phone {device_id} whose file states its zone")
        label, zone = asked[device_id]
        sha = zone_hold.file_of(conn, device_id)
        _same_file(sha, shown_file)
        audit_log.append(
            conn,
            _now(clock),
            actor,
            zone_hold.ANSWER_ACTION,
            {
                "device_id": device_id,
                "label": label,
                "zone": zone,
                "answer": answer,
                zone_hold.FILE_KEY: sha,
            },
        )
    return answer


def _same_file(now: str, shown: str | None) -> None:
    if shown is not None and shown != now:
        raise ReviewError(
            "this phone's file was replaced since the page was shown; open the page again"
        )


def name_account(
    conn: sqlite3.Connection,
    identifier: str,
    names: list[str],
    actor: str,
    clock: Clock | None = None,
) -> list[str]:
    """The expert records the names the government document gives a number or an account
    ("the BURNER" for "+1 (720) 555-0186"), so the assumption filler can tell which number a
    claim names. The list replaces the identifier's earlier names; an empty list clears them.
    It is the expert's statement, not a finding: the report lists each name with who gave it
    and when. A name means the number or id only, never a person, so it confirms no identity
    link. Refused when no account in the case holds the identifier, or when a name would also
    match a person (their name, surname or an alias), a phone, an event or another number's
    name, with or without a leading "the". Returns the names as recorded."""
    from core.audit import case_events as ev
    from core.identity.aliases import forms, key, name_keys, stored
    from core.review import account_names
    from core.review.device_names import keys as phone_keys
    from core.review.device_names import logged_names as phone_names

    _expert(actor)
    ident = " ".join(identifier.split())
    if not ident or not account_names.holders(conn, ident):
        raise ReviewError(f"no account in the case holds {identifier!r}")
    clean: list[str] = []
    for raw in names:
        name = " ".join(raw.split())
        if not name or len(name) > account_names.MAX_NAME:
            raise ReviewError(
                "enter each name as the document writes it"
                f" (up to {account_names.MAX_NAME} characters)"
            )
        if not key(name):
            raise ReviewError(f"{name} has no letter or digit, so the audit could not match it")
        other = account_names.holders(conn, name)
        if other and account_names.entry_key(conn, name) != account_names.entry_key(conn, ident):
            # a name that is itself another account's number or id would read as both
            raise ReviewError(f"{name} is itself a number or id in the case ({other[0]})")
        if key(name) not in {key(n) for n in clean}:
            clean.append(name)
    taken: dict[str, str] = {}
    for (pname,) in conn.execute("SELECT name FROM persons ORDER BY id"):
        taken.update(dict.fromkeys(name_keys(pname) - taken.keys(), f"the person {pname}"))
    people = dict(conn.execute("SELECT id, name FROM persons"))
    for a in stored(conn):
        who = f"the person {people.get(a.person_id, a.person_id)}"
        taken.update(dict.fromkeys(forms(a.alias) - taken.keys(), who))
    for e in ev.stored(conn):
        taken.update(dict.fromkeys(forms(e.name) - taken.keys(), f"the event {e.name}"))
    for f, what in account_names.forms(conn, but=ident).items():
        taken.setdefault(f, what)
    phones = phone_names(conn)
    for did, sid, label in conn.execute("SELECT id, source_id, label FROM devices ORDER BY id"):
        theirs = set().union(*(phone_keys(x) for x in (did, sid, label, *phones.get(did, [])) if x))
        for name in clean:
            if phone_keys(name) & theirs:
                raise ReviewError(f"{name} already names the phone {label} ({did})")
    for name in clean:
        clash = sorted(forms(name) & taken.keys())
        if clash:
            raise ReviewError(
                f"{name} would also match {taken[clash[0]]}; the audit could not tell them apart"
            )
    now = _now(clock)
    with conn:
        audit_log.append(
            conn, now, actor, account_names.ACTION, {"identifier": ident, "names": clean}
        )
    return clean


def set_aliases(
    conn: sqlite3.Connection,
    person_id: str,
    aliases: list[str],
    actor: str,
    clock: Clock | None = None,
) -> list[str]:
    """The expert records the other names the government document uses for a person
    ("SUBJECT-1", "HAL"), so the audit can tell whom a claim names. The list replaces the
    person's aliases; an empty list clears them. Each alias added or removed is its own log
    entry. It is the expert's statement, not a finding: the report lists each alias with who
    gave it and when. Refused when an alias has no letter or digit, is how the person's own
    name is already matched, or would also match another person (their whole name, their
    surname or an alias of theirs), so an alias never reaches two persons. Returns the aliases
    as recorded."""
    from core.identity.aliases import (
        ADD_ACTION,
        MAX_LEN,
        REMOVE_ACTION,
        forms,
        key,
        name_keys,
        stored,
    )

    _expert(actor)
    row = conn.execute("SELECT name FROM persons WHERE id = ?", (person_id,)).fetchone()
    if row is None:
        raise ReviewError(f"no person {person_id}")
    name = row[0]
    clean: list[str] = []
    for raw in aliases:
        alias = " ".join(raw.split())
        if not alias or len(alias) > MAX_LEN:
            raise ReviewError(
                f"enter each name as the document writes it (up to {MAX_LEN} characters)"
            )
        if not key(alias):
            raise ReviewError(f"{alias} has no letter or digit, so the audit could not match it")
        if key(alias) in name_keys(name):
            raise ReviewError(f"{alias} is already how the audit matches {name}")
        if key(alias) not in {key(a) for a in clean}:
            clean.append(alias)
    names = dict(conn.execute("SELECT id, name FROM persons"))
    theirs: dict[str, str] = {}  # a form -> the other person it already matches
    for pid, other in names.items():
        if pid != person_id:
            theirs.update(dict.fromkeys(name_keys(other) - theirs.keys(), pid))
    rows = stored(conn)
    for a in rows:
        if a.person_id != person_id:
            theirs.update(dict.fromkeys(forms(a.alias) - theirs.keys(), a.person_id))
    for alias in clean:
        clash = sorted(forms(alias) & theirs.keys())
        if clash:
            pid = theirs[clash[0]]
            raise ReviewError(
                f"{alias} would also match {names.get(pid, pid)} ({pid}); the audit could not "
                "tell them apart"
            )
    from core.review import account_names

    numbers = account_names.forms(conn)  # a number's name never also names a person
    for alias in clean:
        clash = sorted(forms(alias) & numbers.keys())
        if clash:
            raise ReviewError(
                f"{alias} would also match {numbers[clash[0]]}; the audit could not tell them apart"
            )
    have = {key(a.alias): a.alias for a in rows if a.person_id == person_id}
    keep = {key(a) for a in clean}
    now = _now(clock)
    with conn:
        for k, alias in have.items():
            if k in keep:
                continue
            conn.execute(
                "DELETE FROM person_aliases WHERE person_id = ? AND alias = ?", (person_id, alias)
            )
            audit_log.append(
                conn,
                now,
                actor,
                REMOVE_ACTION,
                {"person_id": person_id, "name": name, "alias": alias},
            )
        for alias in clean:
            if key(alias) in have:
                continue
            conn.execute(
                "INSERT INTO person_aliases (person_id, alias, created_by, created_at_utc)"
                " VALUES (?, ?, ?, ?)",
                (person_id, alias, actor, _iso(now)),
            )
            audit_log.append(
                conn, now, actor, ADD_ACTION, {"person_id": person_id, "name": name, "alias": alias}
            )
    return [a.alias for a in stored(conn) if a.person_id == person_id]


# ---------------------------------------------------------------- case events


def add_event(
    conn: sqlite3.Connection,
    name: str,
    first_day: str,
    last_day: str,
    paragraph_id: str,
    defined_as: str,
    actor: str,
    clock: Clock | None = None,
) -> str:
    """The expert records an event the government document defines and later claims are dated
    by ("the SEARCH"): its name as the document writes it, the first and last wall-clock day
    the document gives it (YYYY-MM-DD), and the paragraph and words that define it. It is the
    expert's statement, not a finding: the report lists each event with its words, who gave it
    and when. The words need not write the name: a document often defines the place (`(the
    "KEDZIE YARD")`) and then names the event ("the KEDZIE YARD theft"). Refused when the
    defining words are not the paragraph's own (compared with whitespace runs as one space), or
    state dates code reads that are not the days entered; when the name has no letter or
    digit, or would also match a person, an alias or another event. Returns the name as
    recorded."""
    from core.audit import case_events as ev
    from core.audit.assumption_filler import no_such_year
    from core.identity.aliases import forms

    _expert(actor)
    name = " ".join(name.split())
    if not name or len(name) > ev.MAX_NAME:
        raise ReviewError(
            f"enter the event's name as the document writes it (up to {ev.MAX_NAME} characters)"
        )
    if not ev.key(name):
        raise ReviewError(f"{name} has no letter or digit, so the audit could not match it")
    try:
        first, last = date.fromisoformat(first_day.strip()), date.fromisoformat(last_day.strip())
    except ValueError:
        raise ReviewError("enter each day as YYYY-MM-DD") from None
    if last < first:
        raise ReviewError("the last day is before the first day")
    for day in (first, last):
        if no_such_year(day.year):
            raise ReviewError(f"the year {day.year:04}; not read")
    row = conn.execute(
        "SELECT text FROM govdoc_paragraphs WHERE id = ?", (paragraph_id,)
    ).fetchone()
    if row is None:
        raise ReviewError(f"no paragraph {paragraph_id}")
    words = ev.plain(defined_as)
    if not words or len(words) > ev.MAX_WORDS:
        raise ReviewError(f"copy the words that define the event (up to {ev.MAX_WORDS} characters)")
    if words not in ev.plain(row[0]):
        raise ReviewError("the defining words are not in that paragraph as written")
    _days_agree(words, row[0], first, last)
    clash = sorted(forms(name) & ev.taken(conn).keys())
    if clash:
        raise ReviewError(
            f"{name} would also match {ev.taken(conn)[clash[0]]}; the audit could not tell them "
            "apart"
        )
    now = _now(clock)
    with conn:
        conn.execute(
            "INSERT INTO case_events (name, first_day, last_day, paragraph_id, defined_as,"
            " created_by, created_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, first.isoformat(), last.isoformat(), paragraph_id, words, actor, _iso(now)),
        )
        audit_log.append(
            conn,
            now,
            actor,
            ev.ADD_ACTION,
            {
                "name": name,
                "first_day": first.isoformat(),
                "last_day": last.isoformat(),
                "paragraph_id": paragraph_id,
                "defined_as": words,
            },
        )
    return name


def _days_agree(words: str, para: str, first: date, last: date) -> None:
    """Raises ReviewError when the defining words state dates code reads plainly and those
    dates are not first to last: "On Thursday, March 26, 2026, officers searched ..." entered
    as March 25 is a typo the audit would build every window on."""
    from datetime import timedelta

    from core.audit.assumption_filler import stated_windows

    read = stated_windows(words, para)
    if not read:
        return  # nothing code reads plainly ("the night of March 7 into March 8"): the expert's
    lo = min(w.start for w in read).date()
    hi = max(w.end for w in read)
    hi_day = (hi - timedelta(microseconds=1)).date()
    if (lo, hi_day) != (first, last):
        raise ReviewError(
            f"the defining words state {lo.isoformat()}"
            + (f" to {hi_day.isoformat()}" if hi_day != lo else "")
            + f", not the days entered ({first.isoformat()}"
            + (f" to {last.isoformat()}" if last != first else "")
            + ")"
        )


def remove_event(
    conn: sqlite3.Connection, name: str, actor: str, clock: Clock | None = None
) -> None:
    """The expert removes an event they entered. Logged with what it held."""
    from core.audit import case_events as ev

    _expert(actor)
    found = [x for x in ev.stored(conn) if ev.key(x.name) == ev.key(name)]
    if not found:
        raise ReviewError(f"no event {name}")
    (x,) = found
    now = _now(clock)
    with conn:
        conn.execute("DELETE FROM case_events WHERE name = ?", (x.name,))
        audit_log.append(
            conn,
            now,
            actor,
            ev.REMOVE_ACTION,
            {
                "name": x.name,
                "first_day": x.first_day.isoformat(),
                "last_day": x.last_day.isoformat(),
                "paragraph_id": x.paragraph_id,
                "defined_as": x.defined_as,
            },
        )
