"""The audit pipeline: claims -> assumptions -> checks -> retrieval -> stance -> quote check
-> AI review -> verdict rules -> invariants -> stored verdict.

Every step is a component that implements a protocol from core/contracts.py. The pipeline
only moves data between them, stores it, and refuses anything that breaks a rule:

- A stance label whose quote fails verification is dropped and never stored as evidence. The
  quote must pass Components.verify_quote and, whatever that verifier is, the product's own
  rule: verbatim and word-aligned at a place that takes in the record's own fields, not only
  Mabillon's words or a placeholder such as "(no name)" (core.audit.quotes.cites_record). The model
  calls components record (component.recorder.calls) are stored in model_calls, and the call
  behind a failed quote is stored as quote_failed. Every run records the quote check that ran
  in its config, as it records the rule version (quote_check_version).
- A label that names a different assumption or record than the one it was asked about is
  dropped.
- The AI reviewer is optional and off by default (real_components(ai_review=False)): under
  rules 0.2.0 an AI acceptance decides nothing, it only sorts evidence for the expert, and it
  costs one model call per supporting item. With no reviewer every item stays open for the
  expert.
- The AI reviewer sees supporting items only, and never sees the labeler's rationale. A
  reviewer error, or an answer other than ai_accepted or dismissed, counts as a dismissal.
  An item the reviewer cannot review (Components.reviewable, for example a quote in a script
  it cannot read) is not shown to it and stays open for the expert.
- Each evidence item is reviewed once. After an expert decision, the AI never reviews the item
  again, so a human decision always overrides the AI reviewer (evidence_reviews is append-only
  and the latest row is the status).
- A decision belongs to the claim's words it was made for. An item decided before its claim was
  reworded, or given another type, is put back to open by the audit that reads the claim as it is
  now, with the reason (core/review/reworded.py).
- The verdict comes from the rule (core/audit/rules.py). While the rules are a stub, the claim
  is stored as unproven with a reason saying no verdict was decided.
- core/audit/invariants.py re-checks every decision against the stored records. A violation
  rolls back that claim's work, marks the pipeline run failed, and stops.
- A claim that gets no core assumption is not tested: nothing is checked or searched, and
  rule 3a keeps it unproven. That happens when the assumption filler refuses every proposal
  (a value it cannot tie to the document or the case data fails closed). The claim's audit-log
  entry and the run's entry list it under `not_tested` with the refusals, and the report and
  review screen say "Not tested" instead of a plain unproven.
- A claim whose core check already failed is not sent to the stance model: rule 1a makes it
  contradicted whatever its evidence says, so labels could not change its verdict, and they
  cost model calls (about a fifth of case01's). The run's audit-log entry lists these claims
  under `unlabeled` with the reason, and the report and review screen say so. A failed count is
  the exception (rule 3g): an expert who dismisses the extra records can undo it.
  Components.label_settled turns labeling back on for them (`mabillon audit --label-all`).

Saving. Each claim is committed when it finishes, together with an audit-log entry naming
what it considered (CLAIM_ACTION), with SHA-256 digests of the model calls stored for it
(calls_digest), of the rows its verdict rests on, with the records they cite and the model runs
they name (rows_digest), and of the claim (claim_digest), and the verdict's time. Each digest
is a hash over per-item hashes (call_sha256, evidence_sha256), so a bundle that leaves an item
out can list its hash and the digest still checks (core/bundle/export.py). The run's
entry (RUN_ACTION) records a digest of its pipeline_runs row's fixed columns (run_digest).
The model work for a claim (assumptions, labels, AI review) runs before anything is written, and
the claim's rows are then written in one short transaction, so a long run never holds the
database locked while the model works: the expert can review finished claims on the screen
while the audit runs. If a run stops part way (a crash, a closed laptop, a missing model, an
invariant violation, the expert's Stop), the claims already finished keep their stored model
outputs, so the next run reuses them (core/audit/_local_model.py) instead of calling the model
again.

Which run is read. Predictions, the eval and redecide read only completed runs (last_run()).
The review screen and the report read view_run(): the latest completed run, unless a newer
full audit has not finished but has finished at least one claim. Then they show that run's
finished claims, each decided by the rules and checked by the invariants like any other, and
mark every claim it has not finished "Labeling incomplete" (core/review/status.py). A claim it
has not finished never shows a verdict, and an unfinished run is never scored.

Runs. Each run_audit call is one pipeline_runs row. Verdicts belong to a run. Assumptions,
check results and evidence items have content-derived ids (core/contracts.py), so a re-run on
the same inputs reuses the same rows and their reviews. The audit log entry for a completed run
lists, per claim, the assumption, check and evidence ids that run considered; reports and
predictions read the latest completed run through that manifest.

Plugging in a module. A real component lives in the module ARCHITECTURE.md names and exposes
`create(conn) -> <implementation>` (for checks, a list). real_components() imports them and
names anything missing. Fakes for the skeleton live in eval/pipeline_fakes.py, and any component
whose module is under eval/ marks the run as fake, which the report and the eval print plainly.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
import sqlite3
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime

from core import build, db
from core.audit import (
    challenge,
    claim_search,
    invariants,
    near_miss,
    quotes,
    rules,
    stance,
    told_or_typed,
    whole_claim,
    zone_hold,
)
from core.audit import testability as testability_mod
from core.audit._llm_json import ModelUnavailable
from core.audit.assumptions import CLAIM_ONLY_TEMPLATES, asks_the_records
from core.audit.checks import _common as checks_common
from core.audit.checks._common import Row
from core.audit.checks.count import look_alike_groups
from core.contracts import (
    CONTRACTS_VERSION,
    Assumption,
    AssumptionBuilder,
    AssumptionCoverage,
    AssumptionKind,
    AssumptionParams,
    CheckOutcome,
    CheckResult,
    Claim,
    ClaimStatus,
    ClaimType,
    DeterministicCheck,
    EvidenceItem,
    EvidenceReviewer,
    EvidenceStatus,
    ModelCall,
    ModelCallOutcome,
    ModelRun,
    PipelineRunStatus,
    Prediction,
    ProvenanceTier,
    QuoteVerifier,
    Retriever,
    ReviewDecision,
    ReviewerKind,
    SourceRef,
    Stance,
    StanceLabeler,
    Stipulation,
    StipulationKind,
    StipulationStatus,
    SupportedBasis,
    Verdict,
    VerdictDecision,
    VerdictRule,
    canonical_json,
    evidence_id,
    review_id,
    verdict_id,
)
from core.enrich.records import get_record, kind_of, side_row
from core.hypotheses import explain
from core.ingest import forwarded
from core.review import audit_log, reworded
from core.support import errors as support_errors
from core.usable_time import usable_sql

# 0.2.0 (#104): the audit log records cloud.received per hosted answer, and pipeline.claim and
# pipeline.run entries carry digests (model_calls and rows_sha256, hashes over per-item hashes;
# claim_sha256, run_sha256) and decision times; each run's row stores this version, so a case
# says which log format its runs wrote (core/bundle/verify.py). 0.2.1: pipeline.claim also
# carries progress_sha256, a hash of the claim's run_claims row. 0.2.3: an audit puts back to open
# each record decided for other words of its claim (core/review/reworded.py). 0.2.4: dropped_labels
# counts only the answers Mabillon could not use; both entries also carry questions_asked,
# irrelevant_labels (the answers that called a record irrelevant) and no_answer (the records of a
# claim with no usable answer), and an irrelevant answer that quotes no words is stored as ok, not
# quote_failed.
PIPELINE_VERSION = "0.2.4"
RUN_ACTION = "pipeline.run"
# The screen's labeled count is rewritten at most this often. Each write is a commit, and with a
# fast labeler (model-free, rules-only, tests) per-item commits cost more than the labels did.
PROGRESS_EVERY_S = 0.5
CLAIM_ACTION = "pipeline.claim"  # one per finished claim, written with the claim's rows
HALT_ACTION = "pipeline.halted"


def _stored(conn: sqlite3.Connection, table: str, where: str, params: tuple) -> list[dict]:
    cur = conn.execute(f"SELECT * FROM {table} WHERE {where}", params)  # noqa: S608 - fixed names
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur]


CALL_SQL = (
    "INSERT INTO model_calls (id, model_run_id, seq, subject_json, prompt,"
    " raw_output, outcome, error, at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


def call_row(call: ModelCall) -> tuple:
    """A model call as CALL_SQL stores it."""
    return (
        call.id,
        call.model_run_id,
        call.seq,
        canonical_json(list(call.subject_ids)),
        call.prompt,
        call.raw_output,
        call.outcome.value,
        call.error,
        iso(call.at_utc),
    )


def store_model_run(conn: sqlite3.Connection, m: ModelRun, run_id: str) -> None:
    """One model run of the audit run_id; a run already stored is left as it is."""
    conn.execute(
        "INSERT OR IGNORE INTO model_runs (id, pipeline_run_id, purpose, model_name,"
        " model_sha256, prompt_version, prompt_sha256, params_json, seed,"
        " started_at_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            m.id,
            m.pipeline_run_id or run_id,
            m.purpose,
            m.model_name,
            m.model_sha256,
            m.prompt_version,
            m.prompt_sha256,
            canonical_json(m.params),
            m.seed,
            iso(m.started_at_utc),
        ),
    )


def call_sha256(conn: sqlite3.Connection, call_id: str) -> str:
    """One SHA-256 over a model call's whole stored row (model run, seq, subject, prompt, raw
    output, outcome, error, time) and the model run it names. A bundle that leaves the call out
    lists this instead (core/bundle/export.py), so the digests that name it still check."""
    rows = _stored(conn, "model_calls", "id = ?", (call_id,))
    runs = [r for c in rows for r in _stored(conn, "model_runs", "id = ?", (c["model_run_id"],))]
    return _sha(canonical_json({"row": rows, "model_run": runs}))


def calls_digest(
    conn: sqlite3.Connection, ids: Sequence[str], known: Mapping[str, str] | None = None
) -> dict[str, object]:
    """What a claim's audit-log entry records about the model calls stored while it ran: their
    ids and one SHA-256 over each call's call_sha256, in order. core/bundle/verify.py
    recomputes it; `known` gives the call_sha256 of calls a bundle left out."""
    known = known or {}
    shas = [known[cid] if cid in known else call_sha256(conn, cid) for cid in ids]
    return {"ids": list(ids), "sha256": _sha(canonical_json(shas))}


def claim_digest(conn: sqlite3.Connection, claim_id: str) -> str:
    """One SHA-256 over the claim's stored row (text, type, status, paragraph, model run) when
    its audit-log entry is written. A later change is the expert's and is logged (claim.status),
    so core/bundle/verify.py can tell it from an edit made outside Mabillon."""
    return _sha(canonical_json(_stored(conn, "claims", "id = ?", (claim_id,))))


def progress_digest(conn: sqlite3.Connection, run_id: str, claim_id: str) -> str:
    """One SHA-256 over the claim's run_claims row (state, counts, new model calls, start and
    finish) when its audit-log entry is written; nothing changes it after. core/bundle/verify.py
    recomputes it."""
    return _sha(
        canonical_json(
            _stored(conn, "run_claims", "pipeline_run_id = ? AND claim_id = ?", (run_id, claim_id))
        )
    )


_RECORD_TABLES = {
    "message": "messages",
    "call": "calls",
    "contact": "contacts",
    "attachment": "attachments",
}


_CHECK_TABLES = {"acct": "accounts", "thr": "threads"}  # also named by check results
_LINKED = {"thread_id": "threads", "message_id": "messages"}  # and every *_account_id


def _cited(conn: sqlite3.Connection, record_id: str) -> dict[str, object]:
    """A cited record as stored (every column: body, sender, direction, times, locator), the
    rows the report shows beside it (its accounts, thread and, for an attachment, message), its
    stored service or call kind where the source gave one, and the record as the labeler and
    the report read it (text and time)."""
    table = _RECORD_TABLES.get(kind_of(record_id) or "") or _CHECK_TABLES.get(
        record_id.split(":", 1)[0]
    )
    rec = get_record(conn, record_id)
    row = _stored(conn, table, "id = ?", (record_id,)) if table else []
    linked = {
        col: _stored(conn, _LINKED.get(col, "accounts"), "id = ?", (val,))
        for r in row
        for col, val in sorted(r.items())
        if val is not None and (col in _LINKED or col.endswith("_account_id"))
    }
    out: dict[str, object] = {
        "id": record_id,
        "row": row,
        "linked": linked,
        "text": rec.text if rec else None,
        "ts_utc": rec.ts_utc if rec else None,
    }
    side = side_row(conn, record_id)
    if side is not None:
        # the message's stored service or the call's stored kind, which counts, absences and
        # the sender and time checks read (schema 0.10.0; Grok review on #289); left out when
        # the source said none, so a record without one keeps the digest it had
        out["side"] = side
    return out


def evidence_sha256(conn: sqlite3.Connection, evidence_id: str) -> str:
    """One SHA-256 over an evidence item as stored (every column: stance, quote, rationale,
    source and locator, model run), its AI reviews, the record it cites (_cited) and the model
    runs the item and its reviews name. A bundle that leaves the item out lists this instead
    (core/bundle/export.py), so its claim's rows_digest still checks."""
    row = _stored(conn, "evidence_items", "id = ?", (evidence_id,))
    reviews = _stored(
        conn,
        "evidence_reviews",
        "evidence_id = ? AND reviewer_kind = 'ai' ORDER BY seq",
        (evidence_id,),
    )
    named = {r["model_run_id"] for r in (*row, *reviews) if r.get("model_run_id")}
    return _sha(
        canonical_json(
            {
                "row": row,
                "ai_reviews": reviews,
                "records": [_cited(conn, str(r["record_id"])) for r in row],
                "model_runs": [
                    m
                    for mid in sorted(named)
                    for m in _stored(conn, "model_runs", "id = ?", (mid,))
                ],
            }
        )
    )


def claim_rows(
    conn: sqlite3.Connection,
    manifest: dict[str, list[str]],
    claim_id: str,
    known: Mapping[str, str] | None = None,
) -> dict[str, list]:
    """The rows a claim's verdict rests on, as stored: its assumptions and check results (every
    column: text, parameters, outcomes) with the records each check cites, each evidence item
    as evidence_sha256 (the item, its AI reviews, the record it cites with the accounts, thread
    and message shown beside it, and the model runs they name) and the model run the claim
    names. Model calls are bound by calls_digest, expert decisions by their own entries
    (evidence.decide). `known` gives the evidence_sha256 of items a bundle left out
    (core/bundle/export.py)."""
    known = known or {}
    checks = [
        r
        for i in manifest.get("checks", [])
        for r in _stored(conn, "check_results", "id = ?", (i,))
    ]
    claim = _stored(conn, "claims", "id = ?", (claim_id,))
    named = sorted({r["model_run_id"] for r in claim if r.get("model_run_id")})
    return {
        "assumptions": [
            r
            for i in manifest.get("assumptions", [])
            for r in _stored(conn, "assumptions", "id = ?", (i,))
        ],
        "checks": [
            {
                "row": c,
                "records": [
                    _cited(conn, str(rid)) for rid in json.loads(c["record_ids_json"] or "[]")
                ],
            }
            for c in checks
        ],
        "evidence": [
            known[eid] if eid in known else evidence_sha256(conn, eid)
            for eid in manifest.get("evidence", [])
        ],
        "model_runs": [m for mid in named for m in _stored(conn, "model_runs", "id = ?", (mid,))],
    }


def rows_digest(
    conn: sqlite3.Connection,
    manifest: dict[str, list[str]],
    claim_id: str,
    known: Mapping[str, str] | None = None,
) -> str:
    """One SHA-256 over claim_rows() when a claim's audit-log entry is written. The entry
    records it, so core/bundle/verify.py can tell a row edited later from the one the rules
    read."""
    return _sha(canonical_json(claim_rows(conn, manifest, claim_id, known)))


def run_digest(conn: sqlite3.Connection, run_id: str) -> str:
    """One SHA-256 over a pipeline run's fixed columns (start time, versions, configuration
    with build, cloud decision and quote check), which its pipeline.run entry records."""
    rows = [
        {k: r[k] for k in _RUN_FIXED} for r in _stored(conn, "pipeline_runs", "id = ?", (run_id,))
    ]
    return _sha(canonical_json(rows))


_RUN_FIXED = (
    "id",
    "started_at_utc",
    "baker_version",
    "contracts_version",
    "rule_version",
    "config_json",
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


RULES_PENDING_REASON = (
    "Verdict rules are not written yet (core/audit/rules.py is a stub). No verdict was decided; "
    "the claim stays unproven."
)

ContextBuilder = Callable[[sqlite3.Connection, Assumption, EvidenceItem], str]
Clock = Callable[[], datetime]


HOLD_COMPONENT = f"core.audit.zone_hold@{zone_hold.HOLD_VERSION}"


class ComponentsMissing(Exception):
    pass


class RunStopped(Exception):
    """Raised by a progress callback to stop a run between claims (the screen's Stop button).
    The run is stored as stopped, not failed; every finished claim keeps its work."""


def _always(item: EvidenceItem) -> bool:
    return True


@dataclass
class Components:
    assumptions: AssumptionBuilder
    retriever: Retriever
    labeler: StanceLabeler
    verify_quote: QuoteVerifier
    reviewer: EvidenceReviewer | None  # None: no AI review pass; items stay open for the expert
    context: ContextBuilder
    checks: Sequence[DeterministicCheck] = ()
    rule: VerdictRule = rules.decide_verdict  # type: ignore[assignment]
    rule_version: str = rules.RULE_VERSION
    model_runs: Sequence[ModelRun] = ()
    k: int = 20
    reviewable: Callable[[EvidenceItem], bool] = _always
    # Other model-backed parts whose recorder.calls the pipeline stores (the assumption filler).
    recorders: Sequence[object] = ()
    # Label claims a failed core check already decides (rule 1a) too. Off: their labels could
    # not change the verdict, so they are skipped to save model calls.
    label_settled: bool = False
    # The challenge step (core/audit/challenge.py): code's counter-searches on claims close to
    # SUPPORTED, storing only doubt. On by default; `mabillon audit --no-challenge` and the
    # review screen's "Skip the challenge step" turn it off for one run.
    challenge: bool = True
    # The testability step (core/audit/testability.py): the local model's second try at a claim
    # the filler left untested, checked by code against the signed sheet. Eval only, off (None).
    testability: testability_mod.Testability | None = None
    # The claim search (core/audit/claim_search.py): after the audit, the case's model looks for
    # the records each claim left UNPROVEN is about and proposes what they show, part by part.
    # It changes no verdict. Off (None): `mabillon audit` and the review screen never run it.
    claim_search: claim_search.ClaimSearch | None = None
    # The case's cloud choice (core/casework/cloud.py CloudChoice.record()), kept in the run's
    # config so the report says why this run's stance labels came from where they did.
    cloud: dict[str, object] | None = None
    # The phone-zone hold (core/audit/zone_hold.py, signed 2026-12-25): a check result read in a
    # zone only the file states waits when another zone would change it. On.
    zone_hold: bool = True

    def names(self) -> dict[str, str]:
        def name(obj: object) -> str:
            if obj is None:
                return "none"
            t = obj if callable(obj) and hasattr(obj, "__qualname__") else type(obj)
            return f"{t.__module__}.{t.__qualname__}"

        out = {
            "assumptions": name(self.assumptions),
            "retriever": name(self.retriever),
            "labeler": name(self.labeler),
            "verify_quote": name(self.verify_quote),
            "reviewer": name(self.reviewer),
            "context": name(self.context),
            "rule": name(self.rule),
        }
        for c in self.checks:
            out[f"check:{c.name}@{c.version}"] = name(c)
        # whether the phone-zone hold judged the checks, and which version of it: a re-run of the
        # verdicts over checks the hold did not judge says they are older (core/review/redecide)
        out["zone_hold"] = HOLD_COMPONENT if self.zone_hold else "none"
        if self.testability is not None:
            out["testability"] = name(self.testability)
        return out

    def fake(self) -> bool:
        return any(v.startswith("eval.") for v in self.names().values())

    def rules_pending(self) -> bool:
        return self.rule is rules.decide_verdict and rules.RULE_VERSION.endswith("-stub")


def quote_check_version(components: Components) -> str:
    """The quote check a run applies: core.audit.quotes.VERSION with the product's verifier.
    Another verifier (the eval's stand-ins) runs beside quotes.cites_record, which already
    implies quotes.verify_quote, so it can only refuse more quotes; the version names it."""
    if components.verify_quote is quotes.verify_quote:
        return quotes.VERSION
    return f"{quotes.VERSION} and {components.names()['verify_quote']}"


REAL_MODULES = {
    "assumptions": "core.audit.assumptions",
    "retriever": "core.audit.retrieval",
    "labeler": "core.audit.stance",
    "verify_quote": "core.audit.quotes",
    "reviewer": "core.audit.review",
    "context": "core.audit.context",
    "checks": "core.audit.checks",
}


def real_components(
    conn: sqlite3.Connection,
    replace: dict[str, object] | None = None,
    filler: object | None = None,
    ai_review: bool = False,
    cloud: object | None = None,
) -> Components:
    """The product's components. Each module exposes create(conn).

    ai_review adds the AI reviewer pass (core.audit.review). It is off by default: under
    rules 0.2.0 it only sorts evidence for the expert. A reviewer given in replace is used
    whatever ai_review says.

    replace supplies some components directly (the eval's hostile mode swaps in a worst-case
    labeler and reviewer); those modules are not imported. filler is handed to
    core.audit.assumptions.create(conn, filler=...): the local model's template filler, or an
    expert's (or the signed eval spec's) entries. With none given, the local model's filler
    from core.audit.assumption_filler is used; it resolves names only to persons already in
    the case, so the expert records device-owner stipulations before the audit runs.

    cloud is the case's CloudChoice (core/casework/cloud.py). When it allows cloud, every model
    part (the stance labeler, the assumption filler and the AI reviewer) runs on the cloud model
    for the whole case (CLAUDE.md: every model job runs on the case's model), each request
    logged before it is sent and a sticky failure pausing the audit (core/audit/_local_model.py
    open_cloud_run). No local model is loaded for such a case. A filler handed in (an expert's
    or the signed eval spec's entries) is used as given.
    """
    built: dict[str, object] = dict(replace or {})
    use_cloud = cloud is not None and bool(getattr(cloud, "use", False))
    cfg = getattr(cloud, "config", None) if use_cloud else None
    if use_cloud and cfg is None:  # never fall back to the local model for part of the case
        raise ComponentsMissing("the case's cloud choice has no cloud model settings")
    on_cloud: dict[str, object] = {"cloud": cfg} if use_cloud else {}
    if use_cloud and "labeler" not in built:
        from core.audit import stance as stance_mod

        built["labeler"] = stance_mod.create(conn, cloud=cfg)
    if not ai_review:
        built.setdefault("reviewer", None)
    missing: list[str] = []
    if filler is None:
        try:
            filler_mod = importlib.import_module("core.audit.assumption_filler")
        except ModuleNotFoundError:
            missing.append("core.audit.assumption_filler")
        else:
            try:
                filler = filler_mod.create(conn, **on_cloud)
            except Exception as e:  # noqa: BLE001 - e.g. the signed prompt or model is missing
                raise ComponentsMissing(f"assumption filler not ready: {e}") from e
    reviewable: Callable[[EvidenceItem], bool] = _always
    for key, module in REAL_MODULES.items():
        if key in built:
            continue
        try:
            mod = importlib.import_module(module)
        except ModuleNotFoundError:
            missing.append(module)
            continue
        create = getattr(mod, "create", None)
        if create is None:
            missing.append(f"{module}.create")
            continue
        if key == "assumptions" and filler:
            built[key] = create(conn, filler=filler)
        elif key == "reviewer":
            built[key] = create(conn, **on_cloud)
        else:
            built[key] = create(conn)
        if key == "reviewer" and hasattr(mod, "is_reviewable"):
            reviewable = mod.is_reviewable
    if missing:
        raise ComponentsMissing("not built yet: " + ", ".join(missing))
    return Components(
        assumptions=built["assumptions"],  # type: ignore[arg-type]
        retriever=built["retriever"],  # type: ignore[arg-type]
        labeler=built["labeler"],  # type: ignore[arg-type]
        verify_quote=built["verify_quote"],  # type: ignore[arg-type]
        reviewer=built["reviewer"],  # type: ignore[arg-type]
        context=built["context"],  # type: ignore[arg-type]
        checks=tuple(built["checks"]),  # type: ignore[call-overload]
        model_runs=tuple(
            r for c in (*built.values(), filler) for r in getattr(c, "model_runs", ())
        ),
        reviewable=reviewable,
        recorders=(filler,) if hasattr(filler, "recorder") else (),
        cloud=cloud.record() if cloud is not None and hasattr(cloud, "record") else None,
    )


@dataclass
class RunResult:
    run_id: str
    fake: bool
    decisions: list[VerdictDecision] = field(default_factory=list)
    dropped_labels: int = 0  # answers Mabillon could not use: none came, or one failed a check
    questions_asked: int = 0  # one asks about one record and one part of a claim; reused ones too
    irrelevant_labels: int = 0  # answers that called the record irrelevant, stored or not
    stored_items: int = 0
    reviewer_failures: int = 0
    model_outputs_reused: int = 0
    manifest: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    unlabeled: dict[str, str] = field(default_factory=dict)  # claim id -> why it was not labeled
    not_tested: dict[str, str] = field(default_factory=dict)  # claim id -> why nothing was checked
    # claim id -> the calls and messages code named in that reason (told_or_typed): a bundle holds
    # them (core/bundle/export.py)
    not_tested_records: dict[str, list[str]] = field(default_factory=dict)
    # claim id -> the records the model gave no usable answer about, in the order they were asked
    no_answer: dict[str, list[str]] = field(default_factory=dict)
    # claim id -> the challenge step's searches (core/audit/challenge.py), one audit entry each
    challenge: dict[str, list[dict[str, object]]] = field(default_factory=dict)
    # claim id -> the testability step's tries at it (core/audit/testability.py)
    testability: dict[str, testability_mod.Repair] = field(default_factory=dict)
    # claim id -> what the claim search ended with (core/audit/claim_search.py)
    claim_search: dict[str, claim_search.Outcome] = field(default_factory=dict)


# ---------------------------------------------------------------- helpers

NOT_TESTED = (
    "Not tested: Mabillon could not set up what to check for this claim, so no record was "
    "searched and the claim stays unproven."
)

# the typed words were searched and failed the claim, and a call may hold them (told_or_typed)
MAYBE_SPOKEN = (
    "Not tested: the typed words Mabillon found do not fit this claim, but the words may have been "
    "said on a call, and a call log does not show what was said on it. So the claim stays "
    "unproven."
)

# the checks ran on the records, and the claim's own words keep their answer from settling it
# (filler 45: the refusals that open with `whole_claim.NOT_SETTLED`)
UNSETTLED = (
    "Not tested: Mabillon searched the records for this claim, but its checks do not settle the "
    "claim as it is worded. So the claim stays unproven."
)

# one claim's words made Mabillon's own code fail; the kind of error follows (`_Run._errored`)
ERRORED = (
    "Not tested: Mabillon hit an error of its own while it checked this claim, so it has no answer "
    "for it and the claim stays unproven. The other claims were checked as usual."
)
# What a fault in reading one claim raises. A model that stops answering, a full disk, a locked
# database and a broken invariant are none of these: they stop the run, as before.
_CODE_ERRORS = (
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    ArithmeticError,
    RecursionError,
    re.error,
)


def not_tested_reason(refused: Sequence[str], limit: int = 4) -> str:
    """The sentence the screen and report show for a claim with no core assumption."""
    seen = list(dict.fromkeys(r.strip() for r in refused if r and r.strip()))
    if not seen:
        return NOT_TESTED
    lead, first = NOT_TESTED, []
    if spoken := [r for r in seen if r.startswith(told_or_typed.SPOKEN)]:
        lead, first = MAYBE_SPOKEN, spoken
    elif searched := [r for r in seen if whole_claim.NOT_SETTLED in r]:
        lead, first = UNSETTLED, searched
    seen = [*first, *(r for r in seen if r not in first)]  # the reason the lead gives is shown
    more = f" (and {len(seen) - limit} more)" if len(seen) > limit else ""
    return f"{lead} Refused: {'; '.join(seen[:limit])}{more}."


def iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _dt(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value.replace("Z", "+00:00"))


def _now(clock: Clock | None) -> datetime:
    return (clock or (lambda: datetime.now(UTC)))()


# ---------------------------------------------------------------- loading


def load_claims(conn: sqlite3.Connection, include_removed: bool = False) -> list[Claim]:
    rows = conn.execute(
        "SELECT id, paragraph_id, text, claim_type, status, model_run_id FROM claims ORDER BY id"
    )
    claims = [
        Claim(
            id=r[0],
            paragraph_id=r[1],
            text=r[2],
            claim_type=ClaimType(r[3]),
            status=ClaimStatus(r[4]),
            model_run_id=r[5],
        )
        for r in rows
    ]
    return [c for c in claims if include_removed or c.status != ClaimStatus.REMOVED]


def _assumption(r: tuple) -> Assumption:
    return Assumption(
        id=r[0],
        claim_id=r[1],
        kind=AssumptionKind(r[2]),
        template_id=r[3],
        template_version=r[4],
        params=AssumptionParams.model_validate_json(r[5]),
        text=r[6],
        is_core=bool(r[7]),
        tier=ProvenanceTier(r[8]),
    )


_ASSUMPTION_COLS = (
    "id, claim_id, kind, template_id, template_version, params_json, text, is_core, tier"
)


def load_assumptions(conn: sqlite3.Connection, ids: Sequence[str]) -> list[Assumption]:
    out = []
    for aid in ids:
        r = conn.execute(
            f"SELECT {_ASSUMPTION_COLS} FROM assumptions WHERE id = ?",  # noqa: S608
            (aid,),
        ).fetchone()
        if r is not None:
            out.append(_assumption(r))
    return out


def evidence_status(conn: sqlite3.Connection, eid: str) -> EvidenceStatus:
    r = conn.execute("SELECT status FROM evidence_status WHERE evidence_id = ?", (eid,)).fetchone()
    return EvidenceStatus(r[0]) if r else EvidenceStatus.OPEN


def load_evidence(conn: sqlite3.Connection, ids: Sequence[str]) -> list[EvidenceItem]:
    out = []
    for eid in ids:
        r = conn.execute(
            "SELECT e.id, e.assumption_id, e.record_id, e.source_id, e.locator, e.stance,"
            " e.quote, e.rationale, e.tier, s.status, e.model_run_id FROM evidence_items e"
            " JOIN evidence_status s ON s.evidence_id = e.id WHERE e.id = ?",
            (eid,),
        ).fetchone()
        if r is None:
            continue
        out.append(
            EvidenceItem(
                id=r[0],
                assumption_id=r[1],
                record_id=r[2],
                ref=SourceRef(source_id=r[3], locator=r[4]),
                stance=Stance(r[5]),
                quote=r[6],
                quote_verified=True,
                rationale=r[7],
                tier=ProvenanceTier(r[8]),
                status=EvidenceStatus(r[9]),
                model_run_id=r[10],
            )
        )
    return out


def expert_dismissed(conn: sqlite3.Connection, ids: Sequence[str]) -> frozenset[str]:
    """rules.decide_verdict's expert_dismissed (rule 3g): the items whose latest review is an
    expert's dismissal. The AI reviewer's dismissal is not one."""
    out = set()
    for eid in ids:
        r = conn.execute(
            "SELECT reviewer_kind, status FROM evidence_reviews WHERE evidence_id = ?"
            " ORDER BY seq DESC LIMIT 1",
            (eid,),
        ).fetchone()
        if r is not None and tuple(r) == ("expert", EvidenceStatus.DISMISSED.value):
            out.add(eid)
    return frozenset(out)


_BY_OWNER = {"outgoing": True, "incoming": False}


def counted_records(
    conn: sqlite3.Connection, checks: Sequence[CheckResult]
) -> dict[str, dict[str, rules.Counted]]:
    """rules.decide_verdict's counted (rules 2d and 3g): by count check, each record it names
    that has a time, whether the phone's owner sent it, and the first record it repeats in words
    and time (`look_alike_groups`, as the count check reads repeats). Only stored columns of the
    records named are read, which every bundle ships, so a verdict replays the same."""
    out: dict[str, dict[str, rules.Counted]] = {}
    for c in checks:
        if c.check_name != "count":
            continue
        ids = canonical_json(list(c.record_ids))
        timed = usable_sql("ts_utc", "s.imported_at_utc")
        rows = [
            Row(
                i,
                "message",
                c.id,
                "",
                sender,
                (),
                datetime.fromisoformat(ts),
                None,
                body,
                direction=d,
            )
            for i, sender, ts, body, d in conn.execute(
                "SELECT m.id, sender_account_id, ts_utc, body, direction FROM messages m"  # noqa: S608
                " JOIN sources s ON s.id = m.source_id"
                f" WHERE {timed} AND m.id IN (SELECT value FROM json_each(?)) ORDER BY m.id",
                (ids,),
            )
        ]
        calls = conn.execute(
            "SELECT c.id FROM calls c JOIN sources s ON s.id = c.source_id"  # noqa: S608
            f" WHERE {timed} AND c.id IN (SELECT value FROM json_each(?))",
            (ids,),
        )
        first = {r.id: g[0].id for g in look_alike_groups(rows) for r in g}
        ways: dict[str | None, set[str | None]] = {}
        for r in rows:
            if r.direction in _BY_OWNER:
                ways.setdefault(r.sender, set()).add(r.direction)
        known = {i: rules.Counted(None, i) for (i,) in calls}
        for r in rows:
            # one account whose messages go both ways does not say which side the owner is
            sure = r.sender is not None and len(ways.get(r.sender, ())) == 1
            by_owner = _BY_OWNER.get(r.direction or "") if sure else None
            known[r.id] = rules.Counted(by_owner, first.get(r.id, r.id))
        out[c.id] = known
    return out


def load_checks(conn: sqlite3.Connection, ids: Sequence[str]) -> list[CheckResult]:
    out = []
    for cid in ids:
        r = conn.execute(
            "SELECT id, assumption_id, check_name, check_version, outcome, searched,"
            " record_ids_json, source_ids_json, detail FROM check_results WHERE id = ?",
            (cid,),
        ).fetchone()
        if r is None:
            continue
        out.append(
            CheckResult(
                id=r[0],
                assumption_id=r[1],
                check_name=r[2],
                check_version=r[3],
                outcome=CheckOutcome(r[4]),
                searched=r[5],
                record_ids=tuple(json.loads(r[6])),
                source_ids=tuple(json.loads(r[7])),
                detail=r[8],
            )
        )
    return out


def load_stipulations(conn: sqlite3.Connection) -> list[Stipulation]:
    rows = conn.execute(
        "SELECT id, kind, subject_id, person_id, statement, status, decided_by, decided_at_utc"
        " FROM stipulations ORDER BY id"
    )
    return [
        Stipulation(
            id=r[0],
            kind=StipulationKind(r[1]),
            subject_id=r[2],
            person_id=r[3],
            statement=r[4],
            status=StipulationStatus(r[5]),
            decided_by=r[6],
            decided_at_utc=_dt(r[7]),
        )
        for r in rows
    ]


class StoredVerdictInvalid(invariants.InvariantViolation):
    """A stored verdict row the VerdictDecision contract refuses, so no page may show it.
    The screen offers a verdict re-run (core/review/redecide.py), which replaces it."""


def cited_json(d: VerdictDecision) -> str:
    """verdicts.cited_json: what the decision cites, by kind. The parts of the claim are named only
    where a verdict rests on some (rule 5, 0.12.0), so every other row is as it was."""
    parts = {"parts": list(d.cited_part_ids)} if d.cited_part_ids else {}
    return canonical_json(
        {
            "evidence": list(d.cited_evidence_ids),
            "checks": list(d.cited_check_ids),
            "stipulations": list(d.cited_stipulation_ids),
            **parts,
        }
    )


def load_verdict(conn: sqlite3.Connection, claim_id: str, run_id: str) -> VerdictDecision | None:
    r = conn.execute(
        "SELECT id, claim_id, pipeline_run_id, verdict, supported_basis, rule_version,"
        " reasons_json, coverage_json, cited_json, decided_at_utc, confirmed_by, override_note"
        " FROM verdicts WHERE claim_id = ? AND pipeline_run_id = ?",
        (claim_id, run_id),
    ).fetchone()
    if r is None:
        return None
    cited = json.loads(r[8])
    try:
        return _verdict_from_row(r, cited)
    except ValueError as err:  # pydantic's ValidationError is a ValueError
        raise StoredVerdictInvalid(
            f"the stored verdict on {claim_id} in run {run_id} breaks the verdict contract "
            f"({_first_error(err)}). An expert override to Supported could store one with no "
            "cited evidence before overrides required accepted support. Re-run the verdicts "
            "to replace it: the rules decide again from the stored evidence and your review "
            "decisions, and nothing is lost from the audit log."
        ) from err


def _first_error(err: ValueError) -> str:
    errors = getattr(err, "errors", None)
    if callable(errors):
        msgs = [str(x.get("msg", "")).removeprefix("Value error, ") for x in errors()]
        if msgs:
            return "; ".join(msgs)
    return str(err)


def _verdict_from_row(r: tuple, cited: dict) -> VerdictDecision:
    return VerdictDecision(
        id=r[0],
        claim_id=r[1],
        pipeline_run_id=r[2],
        verdict=Verdict(r[3]),
        supported_basis=SupportedBasis(r[4]) if r[4] else None,
        rule_version=r[5],
        reasons=tuple(json.loads(r[6])),
        coverage=tuple(AssumptionCoverage.model_validate(c) for c in json.loads(r[7])),
        cited_evidence_ids=tuple(cited.get("evidence", ())),
        cited_check_ids=tuple(cited.get("checks", ())),
        cited_stipulation_ids=tuple(cited.get("stipulations", ())),
        cited_part_ids=tuple(cited.get("parts", ())),
        decided_at_utc=_dt(r[9]),  # type: ignore[arg-type]
        confirmed_by=r[10],
        override_note=r[11],
    )


def last_run(conn: sqlite3.Connection) -> dict | None:
    """The latest completed run: the pipeline_runs row plus its audit-log manifest."""
    r = conn.execute(
        "SELECT id, started_at_utc, finished_at_utc, baker_version, contracts_version,"
        " rule_version, config_json FROM pipeline_runs WHERE status = 'completed'"
        " ORDER BY started_at_utc DESC, id DESC LIMIT 1"
    ).fetchone()
    if r is None:
        return None
    for (payload_json,) in conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq DESC", (RUN_ACTION,)
    ):
        payload = json.loads(payload_json)
        if payload["run_id"] == r[0]:
            break
    else:
        raise invariants.InvariantViolation(f"{r[0]} completed but has no audit-log manifest")
    return {
        **payload,
        "started_at_utc": r[1],
        "finished_at_utc": r[2],
        "baker_version": r[3],
        "contracts_version": r[4],
        "rule_version": r[5],
        "config": json.loads(r[6]),
    }


def finished_claims(conn: sqlite3.Connection, run_id: str) -> list[dict]:
    """The CLAIM_ACTION payloads of one run, in the order its claims finished."""
    out = []
    for (payload_json,) in conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (CLAIM_ACTION,)
    ):
        payload = json.loads(payload_json)
        if payload.get("run_id") == run_id:
            out.append(payload)
    return out


def latest_attempt(conn: sqlite3.Connection) -> dict | None:
    """The newest full audit that has not completed (running, stopped or failed), if it is newer
    than the latest completed run. Rules-only re-decides are never partial and never count."""
    done = conn.execute(
        "SELECT started_at_utc, id FROM pipeline_runs WHERE status = 'completed'"
        " ORDER BY started_at_utc DESC, id DESC LIMIT 1"
    ).fetchone()
    for r in conn.execute(
        "SELECT id, started_at_utc, finished_at_utc, status, baker_version, contracts_version,"
        " rule_version, config_json, note FROM pipeline_runs WHERE status != 'completed'"
        " ORDER BY started_at_utc DESC, id DESC"
    ):
        if done is not None and (r[1], r[0]) <= tuple(done):
            return None
        config = json.loads(r[7])
        if config.get("mode") == "rules_only":
            continue
        finished = finished_claims(conn, r[0])
        order = config.get("claim_order")
        last = finished[-1] if finished else {}
        return {
            "run_id": r[0],
            "partial": True,
            "status": r[3],
            "note": r[8],
            "fake": bool(config.get("fake")),
            "rules_pending": False,
            "started_at_utc": r[1],
            "finished_at_utc": r[2],
            "baker_version": r[4],
            "contracts_version": r[5],
            "rule_version": r[6],
            "config": config,
            "claim_order": list(order) if order is not None else None,
            "manifest": {p["claim_id"]: p["manifest"] for p in finished},
            "unlabeled": {p["claim_id"]: p["unlabeled"] for p in finished if p.get("unlabeled")},
            "not_tested": {p["claim_id"]: p["not_tested"] for p in finished if p.get("not_tested")},
            "not_tested_records": {
                p["claim_id"]: p["not_tested_records"]
                for p in finished
                if p.get("not_tested_records")
            },
            "components": config.get("components", {}),
            "no_answer": {p["claim_id"]: p["no_answer"] for p in finished if p.get("no_answer")},
            "stored_items": last.get("stored_items", 0),
            "dropped_labels": last.get("dropped_labels", 0),
            **{k: last[k] for k in ("irrelevant_labels",) if k in last},
            "reviewer_failures": last.get("reviewer_failures", 0),
        }
    return None


def mark_stale_runs_stopped(conn: sqlite3.Connection, clock: Clock | None = None) -> list[str]:
    """Runs still marked running when nothing in this process runs them (the app was closed or
    the computer slept through a crash) become stopped. Their finished claims keep their work.
    Call only when no audit is running on this case."""
    stale = [r[0] for r in conn.execute("SELECT id FROM pipeline_runs WHERE status = 'running'")]
    if stale:
        with conn:
            for run_id in stale:
                conn.execute(
                    "UPDATE pipeline_runs SET status = 'stopped', finished_at_utc = ?, note = ?"
                    " WHERE id = ?",
                    (iso(_now(clock)), "found still marked running when Mabillon started", run_id),
                )
                conn.execute(
                    "UPDATE run_claims SET state = 'failed', candidates_labeled = 0,"
                    " finished_at_utc = ? WHERE pipeline_run_id = ? AND state = 'labeling'",
                    (iso(_now(clock)), run_id),
                )
                audit_log.append(
                    conn,
                    _now(clock),
                    "system",
                    HALT_ACTION,
                    {"run_id": run_id, "error": "found still marked running", "stopped": True},
                )
    return stale


DEMO_LABELER = "eval.demo."


def scripted_demo(run: dict | None) -> bool:
    """True for an audit, or a verdict re-run of one, whose labels came from the demo case's
    scripted labeler (eval/demo.py) rather than a model."""
    labeler = ((run or {}).get("components") or {}).get("labeler", "")
    return isinstance(labeler, str) and labeler.startswith(DEMO_LABELER)


def view_run(conn: sqlite3.Connection) -> dict | None:
    """The run the review screen and the report show.

    The latest completed run, unless a newer full audit has not completed and has finished at
    least one claim: then that partial run (partial=True), whose manifest holds only the claims
    it finished. A newer audit with no finished claim yet is not shown; the run before it stays
    on screen. Predictions, the eval and redecide never read a partial run (last_run())."""
    attempt = latest_attempt(conn)
    if attempt is not None and attempt["manifest"]:
        return attempt
    return last_run(conn)


# ---------------------------------------------------------------- audit step


def settled_by_check(
    assumptions: Sequence[Assumption],
    checks: Sequence[CheckResult],
    waiting: frozenset[str] = frozenset(),
) -> str | None:
    """Why this claim's evidence need not be labeled, or None if it must be.

    Under rules 0.2.0, rule 1a makes a claim contradicted when a deterministic check failed on
    one of its core assumptions, and rule 1 is applied first. Evidence can only add more
    contradictions to it, never remove the failed check, so no label can change the verdict
    and labeling would only spend model calls. Redecide reuses the stored check, so expert
    review cannot change it either; a new full audit runs the checks again. The test in
    tests/test_fewer_calls.py holds this against the real rules with every stance, review
    status and tier, so a rule change that breaks it fails there.

    `waiting`: failed checks that do not decide yet, on an assumption the testability step
    proposed that no expert has confirmed the failure of (rules 0.4.0). They settle nothing:
    the claim stays unproven, and its evidence could still decide it.

    A failed count settles nothing either (rules 0.11.0, rule 3g): the claim is contradicted
    only until an expert dismisses the extra records, so they are labeled and shown for review.
    """
    core = {a.id: a for a in assumptions if a.is_core}
    for r in checks:
        if r.check_name == "count":
            continue
        if r.outcome is CheckOutcome.FAIL and r.assumption_id in core and r.id not in waiting:
            return (
                f"Evidence was not sent to the stance model: check {r.check_name} failed on the"
                f" core assumption '{core[r.assumption_id].text}', so rule 1a decides this claim"
                " (contradicted) whatever the evidence says. The check's cited records are the"
                " evidence. `mabillon audit --label-all` labels it anyway."
            )
    return None


def _new_calls(c: Components) -> int:
    """Model calls made so far in this process that were not answered from stored outputs."""
    ports = {
        id(p): p for p in (getattr(x, "model", None) for x in (c.labeler, c.reviewer, *c.recorders))
    }
    return sum(
        sum(1 for st in getattr(p, "stats", ()) if not getattr(st, "reused", False))
        for p in ports.values()
        if isinstance(getattr(p, "stats", None), list)
    )


class _Progress:
    """Keeps run_claims current while a claim works, so the screen can show it.

    Each update is its own short transaction, written only while no claim rows are pending.
    Progress is for display: a progress write that cannot get the database (the expert's
    decision is being saved at that moment) is skipped, never allowed to stop the audit. The
    claim's 'done' row is the exception: it is written in the claim's own transaction."""

    def __init__(self, conn: sqlite3.Connection, run_id: str, c: Components, clock: Clock | None):
        self.conn, self.run_id, self.c, self.clock = conn, run_id, c, clock
        self.calls_at_start = 0
        self.total = 0
        self.written = 0.0  # time.monotonic() of the last progress write

    def _update(self, claim_id: str, sql: str, params: tuple, commit: bool = True) -> None:
        self.written = time.monotonic()
        try:
            self.conn.execute(
                f"UPDATE run_claims SET {sql} WHERE pipeline_run_id = ? AND claim_id = ?",  # noqa: S608
                (*params, self.run_id, claim_id),
            )
            if commit:
                self.conn.commit()
        except db.OperationalError:
            if not commit:
                raise
            self.conn.rollback()

    def started(self, claim_id: str) -> None:
        self.calls_at_start = _new_calls(self.c)
        self.total = 0
        self._update(claim_id, "state = 'labeling', started_at_utc = ?", (iso(_now(self.clock)),))

    def retrieved(self, claim_id: str, total: int) -> None:
        self.total = total
        self._update(claim_id, "candidates_total = ?", (total,))

    def labeled(self, claim_id: str, n: int) -> None:
        if n < self.total and time.monotonic() - self.written < PROGRESS_EVERY_S:
            return  # the last label, and the claim's 'done' row, always write the full count
        calls = _new_calls(self.c) - self.calls_at_start
        self._update(claim_id, "candidates_labeled = ?, model_calls = ?", (n, calls))

    def done(self, claim_id: str) -> None:
        """Inside the claim's write transaction: the claim and its 'done' row commit together."""
        self._update(
            claim_id,
            "state = 'done', candidates_total = ?, candidates_labeled = ?, model_calls = ?,"
            " finished_at_utc = ?",
            (
                self.total,
                self.total,
                _new_calls(self.c) - self.calls_at_start,
                iso(_now(self.clock)),
            ),
            commit=False,
        )

    def failed(self, claim_id: str) -> None:
        self._update(
            claim_id,
            "state = 'failed', candidates_labeled = 0, finished_at_utc = ?",
            (iso(_now(self.clock)),),
        )


class _Run:
    """State for one pipeline run."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        c: Components,
        now: datetime,
        result: RunResult,
        clock: Clock | None = None,
    ):
        self.conn = conn
        self.c = c
        self.now = now
        self.clock = clock
        self.progress = _Progress(conn, result.run_id, c, clock)
        self.result = result
        self.run_id = result.run_id
        self.flushed: dict[int, int] = {}
        self.review_run = next((m.id for m in c.model_runs if m.purpose == "review"), None)
        # Rows a claim's model work produces wait here until the claim's model work is done,
        # so no write transaction is open while the model runs (see the module docstring).
        self.pending: list[tuple[str, tuple]] | None = None
        self.written: list[tuple[str, tuple]] = []  # what the claim's transaction began with
        self.saved = False  # whether it has begun
        self.forwarded = forwarded.affected(conn)
        # The model calls stored while the current claim ran, bound into its audit-log entry
        # (calls_digest), so a stored call edited later no longer matches.
        self.claim_calls: list[str] = []
        self.hypotheses: explain.Case | None = None  # loaded once, by the challenge step
        self.zone_hold = zone_hold.ZoneHold.build(conn) if c.zone_hold else None
        self.near_phones: dict[str, list[str]] = {}  # claim id -> near_held's phones (hold on)

    def near_held(self, claim_id: str) -> dict[str, list[str]]:
        """For the claim's audit-log entry: the phones whose near miss the phone-zone hold
        dropped on one of its assumptions (zone_hold.NEAR_HELD), or {} when none."""
        phones = self.near_phones.get(claim_id)
        return {zone_hold.NEAR_HELD: phones} if phones else {}

    def _raw_checks(self, assumptions: Sequence[Assumption]) -> list[CheckResult]:
        """The claim's own checks on these assumptions, with no hold: the phone-zone hold reads
        the near miss each zone gives from them. With the hold on, each is judged by it
        (ZoneHold.judge): run, or given by an earlier run that would go the same way."""
        out = []
        for a in assumptions:
            for chk in self.c.checks:
                applies = getattr(chk, "applies_to", None)
                if applies is None or applies(a):
                    hold = self.zone_hold
                    out.append(hold.judge(chk, a, self.conn) if hold else chk.run(a, self.conn))
        return out

    def _write(self, sql: str, params: tuple) -> None:
        if self.pending is None:
            self.conn.execute(sql, params)
        else:
            self.pending.append((sql, params))

    def _write_pending(self) -> None:
        pending, self.pending = self.pending or [], None
        self.written = pending
        for sql, params in pending:
            self.conn.execute(sql, params)

    # -- model calls

    def flush_calls(self, quote_failed: set[str] = frozenset()) -> None:  # type: ignore[assignment]
        """Store the ModelCall rows components recorded (component.recorder.calls).

        A call whose label was dropped because its quote failed is stored as quote_failed.
        """
        for comp in (self.c.labeler, self.c.reviewer, *self.c.recorders):
            recorder = getattr(comp, "recorder", None)
            calls = getattr(recorder, "calls", None)
            if calls is None:
                continue
            done = self.flushed.get(id(comp), 0)
            for call in calls[done:]:
                if call.id in quote_failed:
                    call = call.model_copy(update={"outcome": ModelCallOutcome.QUOTE_FAILED})
                self.claim_calls.append(call.id)
                self._write(CALL_SQL, call_row(call))
            self.flushed[id(comp)] = len(calls)

    # -- stance

    def _label(self, a: Assumption, cand) -> EvidenceItem | None:  # noqa: ANN001
        self.result.questions_asked += 1
        try:
            label = self.c.labeler.label(a, cand)
        except ModelUnavailable:
            raise  # no model at all stops the run; it is not a dropped label
        except Exception:  # noqa: BLE001 - bad model output is dropped, never guessed at
            self.flush_calls()
            return self._drop(a, cand)
        if label.assumption_id != a.id or label.record_id != cand.record_id:
            self.flush_calls()
            return self._drop(a, cand)
        rec = get_record(self.conn, cand.record_id)
        wordless = not any(ch.isalnum() for ch in label.quote)
        if rec is not None and label.stance is Stance.IRRELEVANT and wordless:
            # the prompt lets an irrelevant answer leave the quote empty, and a record of "?" or
            # an emoji has no words to quote: there is nothing to verify and nothing to store
            self.flush_calls()
            self.result.irrelevant_labels += 1
            return None
        text = rec.text if rec else None
        if (
            rec is None
            or text is None
            or not self.c.verify_quote(label.quote, text)
            or not quotes.cites_record(label.quote, text, rec.own)
        ):
            self.flush_calls({label.model_call_id} if label.model_call_id else set())
            return self._drop(a, cand)
        self.flush_calls()
        self.result.irrelevant_labels += label.stance is Stance.IRRELEVANT
        stance_, note = stance.subject_label(a, text, label.stance)
        rationale = note + label.rationale  # the model call log keeps the raw label
        if cand.record_id in self.forwarded and stance_ in (Stance.SUPPORTS, Stance.CONTRADICTS):
            # fail closed: forwarded words can neither support nor contradict (forwarded.py)
            rationale = f"{forwarded.STANCE_NOTE}{stance_.value}. {rationale}"
            stance_ = Stance.COMPLICATES
        return EvidenceItem(
            id=evidence_id(a.id, cand.record_id, stance_, label.quote),
            assumption_id=a.id,
            record_id=cand.record_id,
            ref=cand.ref,
            stance=stance_,
            quote=label.quote,
            quote_verified=True,
            rationale=rationale,
            tier=cand.tier,
            status=EvidenceStatus.OPEN,
            model_run_id=label.model_run_id,
        )

    def _drop(self, a: Assumption, cand) -> None:  # noqa: ANN001
        """An answer Mabillon cannot use: counted, and its record named on the claim."""
        self.result.dropped_labels += 1
        named = self.result.no_answer.setdefault(a.claim_id, [])
        if cand.record_id not in named:
            named.append(cand.record_id)
        return None

    # -- review

    def _next_seq(self, eid: str) -> int:
        return (
            self.conn.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM evidence_reviews WHERE evidence_id = ?", (eid,)
            ).fetchone()[0]
            + 1
        )

    def _insert_review(self, d: ReviewDecision) -> None:
        self._write(
            "INSERT INTO evidence_reviews (id, evidence_id, seq, reviewer_kind, reviewer, status,"
            " reason, model_run_id, model_call_id, decided_at_utc)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                d.id,
                d.evidence_id,
                d.seq,
                d.reviewer_kind.value,
                d.reviewer,
                d.status.value,
                d.reason,
                d.model_run_id,
                d.model_call_id,
                iso(d.decided_at_utc),
            ),
        )

    def _store(self, a: Assumption, item: EvidenceItem, evidence_ids: list[str]) -> None:
        self._write(
            "INSERT OR IGNORE INTO evidence_items (id, assumption_id, source_id, locator,"
            " record_id, stance, quote, rationale, tier, model_run_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item.id,
                item.assumption_id,
                item.ref.source_id,
                item.ref.locator,
                item.record_id,
                item.stance.value,
                item.quote,
                item.rationale,
                item.tier.value,
                item.model_run_id,
            ),
        )
        # The same item (assumption, record, stance, quote) from another model, as when a
        # case switches between cloud and local: the row names the model of this run.
        self._write(
            "UPDATE evidence_items SET model_run_id = ?, rationale = ?"
            " WHERE id = ? AND model_run_id IS NOT ?",
            (item.model_run_id, item.rationale, item.id, item.model_run_id),
        )
        self._review(a, item.model_copy(update={"status": evidence_status(self.conn, item.id)}))
        evidence_ids.append(item.id)
        self.result.stored_items += 1

    def _challenge(
        self,
        claim: Claim,
        assumptions: list[Assumption],
        labelled: set[tuple[str, str]],
        evidence_ids: list[str],
    ) -> list[str]:
        """The challenge step (core/audit/challenge.py): label what code's counter-searches
        find, keep only doubt. Returns the evidence ids it stored."""
        if self.hypotheses is None:
            self.hypotheses = explain.load(self.conn)
        by_id = {a.id: a for a in assumptions}
        entries: list[dict[str, object]] = []
        kept: list[str] = []
        for q in challenge.queries(self.hypotheses, assumptions):
            entry: dict[str, object] = {**q.payload(), "stored": [], "discarded": 0, "dropped": 0}
            for aid in q.assumption_ids:
                for rid in q.record_ids:
                    if (aid, rid) in labelled:
                        continue  # retrieval already sent it to the labeler
                    labelled.add((aid, rid))
                    cand = challenge.candidate(self.conn, rid)
                    unusable = self.result.dropped_labels
                    item = self._label(by_id[aid], cand) if cand is not None else None
                    if item is None and cand is not None and self.result.dropped_labels == unusable:
                        entry["discarded"] += 1  # type: ignore[operator]  # irrelevant: no doubt
                    elif item is None:
                        entry["dropped"] += 1  # type: ignore[operator]
                    elif not challenge.keep(item):
                        entry["discarded"] += 1  # type: ignore[operator]
                    elif item.id not in evidence_ids:
                        self._store(by_id[aid], item, evidence_ids)
                        entry["stored"].append(item.id)  # type: ignore[attr-defined]
                        kept.append(item.id)
            entries.append(entry)
        self.result.challenge[claim.id] = entries
        return kept

    def _review(self, a: Assumption, item: EvidenceItem) -> None:
        """One AI review per item, never after any earlier review. Fails closed."""
        if self.c.reviewer is None:
            return  # no AI review pass: the item stays open for the expert
        if item.stance != Stance.SUPPORTS or self._next_seq(item.id) > 1:
            return
        if not self.c.reviewable(item):
            return  # stays open for the expert
        seq = 1
        blind = item.model_copy(update={"rationale": ""})  # the reviewer never sees it
        try:
            d = self.c.reviewer.review(a, blind, self.c.context(self.conn, a, blind))
            self.flush_calls()
            ok = (
                isinstance(d, ReviewDecision)
                and d.evidence_id == item.id
                and d.reviewer_kind == ReviewerKind.AI
                and d.status in (EvidenceStatus.AI_ACCEPTED, EvidenceStatus.DISMISSED)
            )
            if not ok:
                raise ValueError(f"reviewer returned {d!r}")
            d = d.model_copy(update={"id": review_id(item.id, seq), "seq": seq})
        except ModelUnavailable:
            raise
        except Exception as e:  # noqa: BLE001 - any reviewer failure is a dismissal
            self.result.reviewer_failures += 1
            run = getattr(self.c.reviewer, "model_run_id", None) or self.review_run
            if run is None:
                return  # no AI run to attribute a dismissal to; the item stays open
            d = ReviewDecision(
                id=review_id(item.id, seq),
                evidence_id=item.id,
                seq=seq,
                reviewer_kind=ReviewerKind.AI,
                reviewer="ai:reviewer-error",
                status=EvidenceStatus.DISMISSED,
                reason=f"Reviewer failed, counted as a dismissal: {type(e).__name__}",
                model_run_id=run,
                decided_at_utc=self.now,
            )
        self._insert_review(d)
        self.flush_calls()

    # -- claim

    def _as_stored(self, a: Assumption) -> Assumption:
        """`a` with the text an earlier audit stored for it, if one did. An assumption is stored
        once, by what it states; its text also says when code filled it, not the model, and that
        can differ from audit to audit. The verdict's reasons quote the text, and the pages, a
        rules-only run and verify-bundle read the stored one, so the reasons quote that too."""
        r = self.conn.execute("SELECT text FROM assumptions WHERE id = ?", (a.id,)).fetchone()
        return a if r is None or r[0] == a.text else a.model_copy(update={"text": r[0]})

    def claim(self, claim: Claim, stipulations: list[Stipulation]) -> VerdictDecision:
        """The claim's verdict. A claim that makes Mabillon's own code fail ends not tested, with
        the error's kind, and never stops the claims after it."""
        stored = self.result.stored_items
        self.saved = False
        try:
            return self._claim(claim, stipulations)
        except _CODE_ERRORS as e:
            support_errors.note("audit", e)  # its kind and place, for a bug report; no case text
            self.result.stored_items = stored
            return self._errored(claim, stipulations, e)

    def _errored(
        self, claim: Claim, stipulations: list[Stipulation], error: Exception
    ) -> VerdictDecision:
        """Stores the claim as not tested: nothing it wrote is kept but the model calls it made."""
        if self.saved:
            self.conn.execute("ROLLBACK TO claim_rows")
        calls = [w for w in self.pending or self.written if "INTO model_calls" in w[0]]
        self.pending = None
        for sql, params in calls:
            self.conn.execute(sql, params)
        self.flush_calls()
        r = self.result
        for kept in (r.unlabeled, r.testability, r.challenge, r.not_tested_records, r.manifest):
            kept.pop(claim.id, None)
        self.near_phones.pop(claim.id, None)
        r.not_tested[claim.id] = f"{ERRORED} Refused: the code stopped with {type(error).__name__}."
        if self.c.rules_pending():
            decision = self._rules_pending(claim)
        else:
            decision = self.c.rule(claim, [], [], [], stipulations, self.run_id)
        return self._save_verdict(claim, [], [], [], stipulations, decision)

    def _claim(self, claim: Claim, stipulations: list[Stipulation]) -> VerdictDecision:
        conn, c = self.conn, self.c
        self.progress.started(claim.id)
        self.pending, self.written = [], []  # nothing is written until its model work is done
        assumptions = list(c.assumptions.build(claim))
        if not asks_the_records(assumptions):
            refused = getattr(c.assumptions, "refused", None)
            why = refused(claim.id) if callable(refused) else []
            if c.testability is not None:  # only an examiner's acceptance puts its repair here
                repair = c.testability.repair(claim, why)
                self.result.testability[claim.id] = repair
                if repair.assumptions:
                    dates = [a for a in assumptions if a.template_id in CLAIM_ONLY_TEMPLATES]
                    assumptions = [*repair.assumptions, *dates]
            if not asks_the_records(assumptions):
                self.result.not_tested[claim.id] = not_tested_reason(why)
                named = getattr(c.assumptions, "named_records", None)
                if callable(named) and (records := named(claim.id)):
                    self.result.not_tested_records[claim.id] = records
        assumptions = [self._as_stored(a) for a in assumptions]
        for a in assumptions:
            if a.claim_id != claim.id:
                raise invariants.InvariantViolation(f"assumption {a.id} built for {a.claim_id}")
            self._write(
                f"INSERT OR IGNORE INTO assumptions ({_ASSUMPTION_COLS})"  # noqa: S608
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    a.id,
                    a.claim_id,
                    a.kind.value,
                    a.template_id,
                    a.template_version,
                    canonical_json(a.params),
                    a.text,
                    int(a.is_core),
                    a.tier.value,
                ),
            )

        checks: list[CheckResult] = []
        evidence_ids: list[str] = []

        def keep(r: CheckResult) -> None:
            self._write(
                "INSERT OR REPLACE INTO check_results (id, assumption_id, check_name,"
                " check_version, outcome, searched, record_ids_json, source_ids_json, detail)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    r.id,
                    r.assumption_id,
                    r.check_name,
                    r.check_version,
                    r.outcome.value,
                    r.searched,
                    canonical_json(list(r.record_ids)),
                    canonical_json(list(r.source_ids)),
                    r.detail,
                ),
            )
            checks.append(r)

        # With the phone-zone hold on, the claim's checks read the case once (each rerun in
        # another zone reads it from memory: reads_kept); nothing they read is written meanwhile.
        with checks_common.reads_kept(conn) if self.zone_hold else nullcontext():
            for a in assumptions:
                for chk in c.checks:
                    applies = getattr(chk, "applies_to", None)
                    if applies is not None and not applies(a):
                        continue
                    r = self.zone_hold.check(chk, a, conn) if self.zone_hold else chk.run(a, conn)
                    if r.assumption_id != a.id:
                        raise invariants.InvariantViolation(
                            f"check {r.id} answered {r.assumption_id}"
                        )
                    keep(r)
            # Rules 0.9.0, rule 1c: the nearest record is read once the claim's own checks have
            # run, since it is given only where every one of them stayed open.
            own = {a.id for a in assumptions}
            for chk in c.checks:
                after = getattr(chk, "after", None)
                if after is None:
                    continue
                near = (
                    self.zone_hold.after(chk, assumptions, tuple(checks), conn, self._raw_checks)
                    if self.zone_hold
                    else after(assumptions, tuple(checks), conn)
                )
                for r in near:
                    if r.assumption_id not in own or r.outcome is not CheckOutcome.INCONCLUSIVE:
                        raise invariants.InvariantViolation(f"check {r.id} is not a near miss")
                    keep(r)
            if self.zone_hold:
                dropped = {d for a in own for d in self.zone_hold.near_held.get(a, ())}
                if dropped:
                    self.near_phones[claim.id] = sorted(dropped)

        # Rules 0.4.0: a failed check on an assumption the testability step proposed waits
        # for the expert's confirm, so it neither decides the verdict nor settles the claim.
        repair = self.result.testability.get(claim.id)
        used = (
            {claim.id: ([a.id for a in repair.assumptions], repair.claim_sha256)}
            if repair is not None and repair.assumptions
            else {}
        )
        agent = testability_mod.verdict_inputs(conn, used, claim.id, checks)
        waiting = frozenset(
            r.id
            for r in checks
            if r.outcome is CheckOutcome.FAIL
            and r.assumption_id in agent.get("agent_proposed", ())
            and r.id not in agent.get("confirmed_fails", ())
        )
        settled = None
        if c.rule is rules.decide_verdict and not (c.label_settled or c.rules_pending()):
            settled = settled_by_check(assumptions, checks, waiting)
        if settled is not None:
            self.result.unlabeled[claim.id] = settled
        # Retrieval first (no model), so the screen knows how many candidates there are.
        todo: list[tuple[Assumption, object]] = []
        for a in assumptions if settled is None else ():
            if a.template_id in CLAIM_ONLY_TEMPLATES:
                continue
            seen: set[str] = set()
            for cand in c.retriever.retrieve(a, conn, c.k):
                if cand.record_id not in seen:
                    seen.add(cand.record_id)
                    todo.append((a, cand))
        self.progress.retrieved(claim.id, len(todo))
        stored: list[EvidenceItem] = []
        for n, (a, cand) in enumerate(todo, 1):
            item = self._label(a, cand)
            if item is not None and item.id not in evidence_ids:
                self._store(a, item, evidence_ids)
                stored.append(item)
            self.progress.labeled(claim.id, n)
        challenged: list[str] = []
        if (
            c.challenge
            and settled is None
            and challenge.near_supported(assumptions, checks, stored)
        ):
            labelled = {(a.id, cand.record_id) for a, cand in todo}
            challenged = self._challenge(claim, assumptions, labelled, evidence_ids)

        self.flush_calls()  # calls a component made after the last label (the filler's)
        conn.execute("SAVEPOINT claim_rows")
        self.saved = True
        self._write_pending()  # the claim's write transaction starts here
        reworded.ask_again(conn, claim, evidence_ids, self.now)
        evidence = load_evidence(conn, evidence_ids)
        invariants.check_challenge([e for e in evidence if e.id in set(challenged)])
        if c.rules_pending():
            decision = self._rules_pending(claim)
        else:
            # rule 1c: the near misses an expert confirmed; a rule given none decides without it
            confirmed = near_miss.confirmed(conn, claim.id, assumptions, checks)
            near = {"confirmed_near": confirmed} if confirmed else {}
            dismissed = expert_dismissed(conn, evidence_ids)
            if any(c.check_name == "count" for c in checks):  # rules 2d and 3g
                counted = counted_records(conn, checks)
                agent = {**agent, "expert_dismissed": dismissed, "counted": counted}
            decision = c.rule(  # type: ignore[call-arg]
                claim, assumptions, evidence, checks, stipulations, self.run_id, **agent, **near
            )
        return self._save_verdict(
            claim, assumptions, evidence, checks, stipulations, decision, evidence_ids
        )

    def _rules_pending(self, claim: Claim) -> VerdictDecision:
        return VerdictDecision(
            id=verdict_id(claim.id, self.run_id),
            claim_id=claim.id,
            pipeline_run_id=self.run_id,
            verdict=Verdict.UNPROVEN,
            rule_version=self.c.rule_version,
            reasons=(RULES_PENDING_REASON,),
            decided_at_utc=self.now,
        )

    def _save_verdict(
        self,
        claim: Claim,
        assumptions: list[Assumption],
        evidence: list[EvidenceItem],
        checks: list[CheckResult],
        stipulations: list[Stipulation],
        decision: VerdictDecision,
        evidence_ids: Sequence[str] = (),
    ) -> VerdictDecision:
        conn = self.conn
        if not self.c.rules_pending():
            # rules.py stamps the wall clock; the run's clock decides, so a run is repeatable.
            decision = decision.model_copy(update={"decided_at_utc": _now(self.clock)})
        invariants.check_decision(
            conn, claim, assumptions, evidence, checks, stipulations, decision, self.run_id
        )
        conn.execute(
            "INSERT INTO verdicts (id, claim_id, pipeline_run_id, verdict, supported_basis,"
            " rule_version, reasons_json, coverage_json, cited_json, decided_at_utc,"
            " confirmed_by, override_note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
            (
                decision.id,
                decision.claim_id,
                decision.pipeline_run_id,
                decision.verdict.value,
                decision.supported_basis.value if decision.supported_basis else None,
                decision.rule_version,
                canonical_json(list(decision.reasons)),
                canonical_json([cv.model_dump(mode="json") for cv in decision.coverage]),
                cited_json(decision),
                iso(decision.decided_at_utc),
            ),
        )
        self.progress.done(claim.id)
        self.result.manifest[claim.id] = {
            "assumptions": [a.id for a in assumptions],
            "checks": [r.id for r in checks],
            "evidence": list(evidence_ids),
        }
        return decision


def _reused(c: Components) -> int:
    """Calls answered from stored outputs (core/audit/_local_model.py) in this run."""
    ports = {
        id(p): p for p in (getattr(x, "model", None) for x in (c.labeler, c.reviewer, *c.recorders))
    }
    counts = (getattr(p, "reused", 0) for p in ports.values())
    return sum(n for n in counts if isinstance(n, int))


def _new_run_id(conn: sqlite3.Connection, now: datetime) -> str:
    base = "run:" + now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id, n = base, 1
    while conn.execute("SELECT 1 FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone():
        n += 1
        run_id = f"{base}-{n}"
    return run_id


Progress = Callable[[int, int, VerdictDecision], None]
Searching = Callable[[int, int], None]


def run_audit(
    conn: sqlite3.Connection,
    components: Components,
    clock: Clock | None = None,
    claim_ids: Sequence[str] | None = None,
    config: dict[str, str | int | float | bool | None] | None = None,
    progress: Progress | None = None,
    searching: Searching | None = None,
) -> RunResult:
    """Audit every claim that is not removed, in claim id order, or just claim_ids, in the
    order given (the expert's order on the screen).

    Each claim is committed when it finishes, with a CLAIM_ACTION audit-log entry, so a stopped
    run keeps the model outputs of the claims it finished and the next run reuses them. The run
    is scored only once it completes; until then only the screen and the report show its
    finished claims (view_run()). progress(done, total, decision) is called after each claim is
    saved; an exception it raises stops the run there (the screen's Stop button).

    With the claim search on, searching(done, total) is called before each claim's search, once
    the run is complete. An exception it raises stops the search there: the claims searched so
    far keep their answers and the run stays complete, with every verdict it stored."""
    now = _now(clock)
    result = RunResult(run_id=_new_run_id(conn, now), fake=components.fake())
    claims = load_claims(conn)
    if claim_ids is not None:
        by_id = {cl.id: cl for cl in claims}
        claims = [by_id[i] for i in dict.fromkeys(claim_ids) if i in by_id]
    cfg = {
        "k": components.k,
        "fake": result.fake,
        "label_settled": components.label_settled,
        **({"challenge": challenge.VERSION} if components.challenge else {}),
        **({"testability": testability_mod.VERSION} if components.testability else {}),
        **({"claim_search": claim_search.VERSION} if components.claim_search else {}),
        "claim_order": [cl.id for cl in claims],
        "components": components.names(),
        **({"cloud": components.cloud} if components.cloud is not None else {}),
        **(config or {}),
        "quote_check": quote_check_version(components),  # a caller's config cannot restate it
        "subject_stance": stance.SUBJECT_VERSION,  # how code rewrites a label on another record
        "build": build.build_info(),  # release and git commit; nor this
    }
    db.upgrade_verdicts(conn)  # a case made before 0.8.0 cannot store a checked verdict
    db.ensure_side_tables(conn)  # nor, before 0.10.0, export the service and kind tables
    with conn:
        conn.execute(
            "INSERT INTO pipeline_runs (id, started_at_utc, finished_at_utc, status, baker_version,"
            " contracts_version, rule_version, config_json, note)"
            " VALUES (?, ?, NULL, ?, ?, ?, ?, ?, NULL)",
            (
                result.run_id,
                iso(now),
                PipelineRunStatus.RUNNING.value,
                PIPELINE_VERSION,
                CONTRACTS_VERSION,
                components.rule_version,
                canonical_json(cfg),
            ),
        )
        conn.executemany(
            "INSERT INTO run_claims (pipeline_run_id, claim_id, position, state)"
            " VALUES (?, ?, ?, 'queued')",
            [(result.run_id, cl.id, n) for n, cl in enumerate(claims, 1)],
        )
    current: str | None = None
    try:
        with conn:
            for m in components.model_runs:
                store_model_run(conn, m, result.run_id)
        # The stipulations every verdict reads, with the audit-log position they stand at,
        # read in one transaction so no expert action lands between the two.
        conn.execute("BEGIN")
        try:
            stipulations = load_stipulations(conn)
            stip_seq = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM audit_log").fetchone()[0]
        finally:
            conn.commit()
        run = _Run(conn, components, now, result, clock)
        reused_before = _reused(components)
        for n, claim in enumerate(claims, 1):
            current = claim.id
            run.claim_calls = []
            with conn:  # one claim per transaction: a stop keeps every finished claim's work
                decision = run.claim(claim, stipulations)
                repair = result.testability.get(claim.id)
                for entry in repair.entries() if repair is not None else ():  # one per try
                    audit_log.append(
                        conn,
                        _now(clock),
                        "system",
                        testability_mod.REPAIR_ACTION,
                        {"run_id": result.run_id, **entry},
                    )
                accepted = repair.accept_entry() if repair is not None else None
                if repair is not None and accepted is not None:
                    audit_log.append(  # the examiner's, so the report can say who accepted it
                        conn,
                        _now(clock),
                        str(repair.accepted_by),
                        testability_mod.ACCEPT_ACTION,
                        {"run_id": result.run_id, **accepted},
                    )
                audit_log.append(  # inside the claim's write transaction, after its rows
                    conn,
                    _now(clock),
                    "system",
                    CLAIM_ACTION,
                    {
                        "run_id": result.run_id,
                        "claim_id": claim.id,
                        "done": n,
                        "total": len(claims),
                        "verdict_id": decision.id,
                        "manifest": result.manifest[claim.id],
                        "unlabeled": result.unlabeled.get(claim.id),
                        "not_tested": result.not_tested.get(claim.id),
                        "not_tested_records": result.not_tested_records.get(claim.id, []),
                        "no_answer": result.no_answer.get(claim.id, []),
                        # running totals, so an unfinished run's report can print them
                        "stored_items": result.stored_items,
                        "dropped_labels": result.dropped_labels,
                        "irrelevant_labels": result.irrelevant_labels,
                        "questions_asked": result.questions_asked,
                        "reviewer_failures": result.reviewer_failures,
                        "model_calls": calls_digest(conn, run.claim_calls),
                        "rows_sha256": rows_digest(conn, result.manifest[claim.id], claim.id),
                        "decided_at_utc": iso(decision.decided_at_utc),
                        "claim_sha256": claim_digest(conn, claim.id),
                        "progress_sha256": progress_digest(conn, result.run_id, claim.id),
                        **run.near_held(claim.id),
                    },
                )
                for entry in result.challenge.get(claim.id, []):  # one entry per search
                    audit_log.append(
                        conn,
                        _now(clock),
                        "system",
                        challenge.QUERY_ACTION,
                        {
                            "run_id": result.run_id,
                            "claim_id": claim.id,
                            "challenge": challenge.VERSION,
                            "explain": explain.VERSION,
                            **entry,
                        },
                    )
            current = None
            result.decisions.append(decision)
            if progress is not None:
                progress(n, len(claims), decision)
        result.model_outputs_reused = _reused(components) - reused_before
        with conn:
            # The UPDATE opens the write transaction before the log reads its last entry, so a
            # decision the expert records at the same moment cannot take the same log seq.
            finished = iso(_now(clock))
            conn.execute(
                "UPDATE pipeline_runs SET status = ?, finished_at_utc = ? WHERE id = ?",
                (PipelineRunStatus.COMPLETED.value, finished, result.run_id),
            )
            audit_log.append(
                conn,
                now,
                "system",
                RUN_ACTION,
                {
                    "run_id": result.run_id,
                    "run_sha256": run_digest(conn, result.run_id),
                    "finished_at_utc": finished,
                    "stipulations_seq": stip_seq,
                    "fake": result.fake,
                    "rules_pending": components.rules_pending(),
                    "components": components.names(),
                    "manifest": result.manifest,
                    "dropped_labels": result.dropped_labels,
                    "irrelevant_labels": result.irrelevant_labels,
                    "questions_asked": result.questions_asked,
                    "no_answer": result.no_answer,
                    "stored_items": result.stored_items,
                    "reviewer_failures": result.reviewer_failures,
                    "model_outputs_reused": result.model_outputs_reused,
                    "unlabeled": result.unlabeled,
                    "not_tested": result.not_tested,
                    "not_tested_records": result.not_tested_records,
                    "rejected_assumptions": [
                        {"template_id": r.proposal.template_id, "reason": r.reason}
                        for r in getattr(components.assumptions, "rejected", ())
                    ],
                },
            )
    except Exception as e:
        conn.rollback()
        stopped = isinstance(e, RunStopped)
        status = PipelineRunStatus.STOPPED if stopped else PipelineRunStatus.FAILED
        with conn:
            conn.execute(
                "UPDATE pipeline_runs SET status = ?, finished_at_utc = ?, note = ? WHERE id = ?",
                (status.value, iso(_now(clock)), str(e)[:2000], result.run_id),
            )
            if current is not None:  # its work was rolled back
                conn.execute(
                    "UPDATE run_claims SET state = 'failed', candidates_labeled = 0,"
                    " finished_at_utc = ? WHERE pipeline_run_id = ? AND claim_id = ?",
                    (iso(_now(clock)), result.run_id, current),
                )
            audit_log.append(
                conn,
                now,
                "system",
                HALT_ACTION,
                {"run_id": result.run_id, "error": str(e), "stopped": stopped},
            )
        raise
    finally:
        release = getattr(components.retriever, "release", None)
        if release is not None:  # no case text is kept in memory once the audit is over
            release()
        importlib.import_module("core.audit.assumption_filler").forget_names()
    if components.claim_search is not None:
        # The run is complete and its verdicts are stored: nothing here can change them, and a
        # model that stops answering now leaves them as they are.
        unproven = {d.claim_id for d in result.decisions if d.verdict is Verdict.UNPROVEN}
        todo = [cl for cl in claims if cl.id in unproven]

        def one_by_one() -> Iterator[Claim]:
            """The claims to search; `run` takes the next one only when the last is logged."""
            for n, cl in enumerate(todo):
                if searching is not None:
                    searching(n, len(todo))
                yield cl

        if todo:
            try:
                result.claim_search = components.claim_search.run(
                    conn,
                    result.run_id,
                    one_by_one(),
                    clock,  # type: ignore[arg-type]
                )
            finally:  # the search reads by the case's names too
                importlib.import_module("core.audit.assumption_filler").forget_names()
    return result


# ---------------------------------------------------------------- outputs


def predictions(conn: sqlite3.Connection) -> list[Prediction]:
    """One Prediction per claim in the latest completed run."""
    run = last_run(conn)
    if run is None:
        return []
    out = []
    for claim_id, items in sorted(run["manifest"].items()):
        v = load_verdict(conn, claim_id, run["run_id"])
        if v is None:
            continue
        cited = sorted(
            {
                e.record_id
                for e in load_evidence(conn, items["evidence"])
                if e.stance != Stance.IRRELEVANT and e.status != EvidenceStatus.DISMISSED
            }
        )
        out.append(
            Prediction(
                claim_id=claim_id,
                verdict=v.verdict,
                supported_basis=v.supported_basis,
                cited_record_ids=tuple(cited),
            )
        )
    return out
