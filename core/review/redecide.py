"""Re-run the verdict rules after expert review, without calling any model.

Under rules 0.2.0 a claim becomes supported only after the expert accepts its key evidence, so
the expert's decisions must reach the verdicts. A full audit re-labels every candidate with the
local model, which takes hours on a laptop. Nothing the model produced changes when the expert
reviews evidence, so this re-decides instead:

- It starts a new pipeline run (config mode 'rules_only') that reuses the latest completed run's
  assumptions, check results and evidence items, exactly as stored.
- Each item's status is read again (the latest evidence_reviews row), so expert decisions made
  since the run count, and so do the expert's confirms of a failed check on an assumption the
  testability step proposed (rules 0.4.0, core/audit/testability.py): such a failure counts once
  confirmed. A decision an older version's audit kept for a claim that had been reworded is asked
  again first (core/review/reworded.py); since pipeline 0.2.3 the audit itself does that.
- Nothing else the audit read may have changed since it ran: who used a phone, a person, a name,
  an account's link, a phone's time zone, an event or the phone reports in the case
  (core/review/status.py changed_since_audit). The filler, the searches and the checks read all of
  these, so a re-run that reuses what they gave could decide a claim on a check that no longer
  holds. It is refused then, and says that only a full audit brings the verdicts up to date.
- What the audit's claim search answered on a claim is built again from the case
  (core/audit/parts_of_claim.py), with what experts decided on its parts, for rule 5 of the rules
  (0.12.0). The parts as the rules read them are logged. A claim it did not answer has none, and
  the claim search is off by default.
- core/audit/rules.py decides every verdict and core/audit/invariants.py re-checks each one,
  exactly as in a full run. A violation rolls back and marks the run failed.
- A run audited under rules older than one in INPUTS_CHANGED_AT is refused: its assumptions
  were built the old way, so only a full audit can give a verdict under the current rules.
- Claims removed since the run are skipped. Claims whose text or type the expert changed since
  the run, and claims added since, are left out with a reason: their assumptions were built from
  another text or type, or never built, so only a full audit can check them.
- An expert's confirmation or override of a claim's verdict carries to the new run when the
  rules give that claim exactly the verdict they gave before (same verdict, reasons, coverage
  and cited records): nothing the expert signed off on changed. It is logged as verdict.carry,
  naming the verdict it came from. When anything changed, it lapses and the claim waits for
  the expert again (result.lapsed lists them). An override to Supported always lapses: it
  cites the support the expert accepted on the old run, which the expert checks again.
- The run's audit-log entry has the same shape as a full run's, plus mode, from_run,
  evidence_from_run and requested_by, so reports and predictions read it the same way. A run
  re-decided from a test run with stand-in components stays marked as a test run.

No model is called, nothing is retrieved and no AI review happens here.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from core import build, db, pipeline
from core.audit import checks, invariants, near_miss, parts_of_claim, rules, testability
from core.audit._local_model import CODE_VERSION_PARAM
from core.audit.assumption_filler import FILLER_VERSION
from core.contracts import (
    CONTRACTS_VERSION,
    Claim,
    ClaimPart,
    PipelineRunStatus,
    SameEvent,
    Stipulation,
    SupportedBasis,
    Verdict,
    VerdictDecision,
    canonical_json,
)
from core.review import audit_log, reworded
from core.review.actions import ReviewError, _expert
from core.review.status import changes_said, edited_after, type_changed_after

Clock = Callable[[], datetime]
MODE = "rules_only"
# Rule versions that changed how assumptions are built, not only how verdicts are decided:
# a run audited before one of these must be audited again, since its stored assumptions were
# built the old way. 0.2.2: "after X" starts the day after X, offset and wrong-weekday ranges
# are refused (core/audit/assumption_filler.py).
INPUTS_CHANGED_AT = ("0.2.2",)


def _version(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("-")[0].split("."))


def inputs_stale(from_version: str, to_version: str = rules.RULE_VERSION) -> str | None:
    """The version, between a run's rules and the current rules, that changed how assumptions
    are built, or None. An unreadable version counts as stale."""
    try:
        old, new = _version(from_version), _version(to_version)
        return next((v for v in INPUTS_CHANGED_AT if old < _version(v) <= new), None)
    except ValueError:
        return from_version


RULE_COMPONENT = f"{rules.decide_verdict.__module__}.{rules.decide_verdict.__qualname__}"


@dataclass
class RedecideResult:
    run_id: str
    from_run: str
    fake: bool
    decisions: list[VerdictDecision] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # claim id -> why
    carried: list[str] = field(default_factory=list)  # expert verdict decisions kept
    lapsed: list[str] = field(default_factory=list)  # ...and those whose verdict changed
    older_checks: str = ""  # said when the reused checks were made under older rules


CARRY_ACTION = "verdict.carry"


@dataclass(frozen=True)
class _Prior:
    """The source run's stored verdict for one claim, with what the rules had given it."""

    id: str
    verdict: str
    basis: str | None
    reasons: str
    coverage: str
    cited: str
    confirmed_by: str | None
    note: str | None
    rules_verdict: str  # before any expert override


def _priors(conn: sqlite3.Connection, run_id: str) -> dict[str, _Prior]:
    was: dict[str, str] = {}
    for (payload_json,) in conn.execute(
        "SELECT payload_json FROM audit_log WHERE action IN ('verdict.override', ?) ORDER BY seq",
        (CARRY_ACTION,),
    ):
        p = json.loads(payload_json)
        vid, first = p.get("verdict_id"), p.get("was")
        if isinstance(vid, str) and isinstance(first, str):
            was.setdefault(vid, first)  # the first override names the rules' own verdict
    out: dict[str, _Prior] = {}
    for row in conn.execute(
        "SELECT id, claim_id, verdict, supported_basis, reasons_json, coverage_json, cited_json,"
        " confirmed_by, override_note FROM verdicts WHERE pipeline_run_id = ?",
        (run_id,),
    ):
        vid, claim_id, verdict = row[0], row[1], row[2]
        out[claim_id] = _Prior(
            vid, verdict, row[3], row[4], row[5], row[6], row[7], row[8], was.get(vid, verdict)
        )
    return out


def _same_decision(prior: _Prior, d: VerdictDecision) -> bool:
    """The rules decided the claim exactly as before, so an expert's sign-off still applies."""
    if d.verdict.value != prior.rules_verdict:
        return False
    if prior.verdict == Verdict.SUPPORTED.value and prior.rules_verdict != prior.verdict:
        # An override to Supported cites the support the expert had accepted on the old run
        # (core/review/actions.py override_verdict). Carrying it would keep Supported on review
        # state the rules' reasons need not reflect, or store Supported citing nothing, so it
        # lapses: the expert overrides again on the new run if it still holds.
        return False
    if prior.verdict == prior.rules_verdict:  # not overridden: the basis must match too
        if (d.supported_basis.value if d.supported_basis else None) != prior.basis:
            return False
    return (
        canonical_json(list(d.reasons)) == prior.reasons
        and canonical_json([cv.model_dump(mode="json") for cv in d.coverage]) == prior.coverage
        and pipeline.cited_json(d) == prior.cited
    )


def _carry(
    conn: sqlite3.Connection, prior: _Prior, d: VerdictDecision, now: datetime, by: str
) -> VerdictDecision:
    """Keep the expert's confirmation or override on the new run's verdict, and log it.
    Returns the decision as stored, so the result counts the verdicts the run holds."""
    conn.execute(
        "UPDATE verdicts SET verdict = ?, supported_basis = ?, confirmed_by = ?,"
        " override_note = ? WHERE id = ?",
        (prior.verdict, prior.basis, prior.confirmed_by, prior.note, d.id),
    )
    payload = {
        "verdict_id": d.id,
        "from_verdict_id": prior.id,
        "verdict": prior.verdict,
        "confirmed_by": prior.confirmed_by,
        "note": prior.note,
    }
    if prior.verdict != prior.rules_verdict:
        payload["was"] = prior.rules_verdict  # as an override entry names it
    audit_log.append(conn, now, by, CARRY_ACTION, payload)
    return d.model_copy(
        update={
            "verdict": Verdict(prior.verdict),
            "supported_basis": SupportedBasis(prior.basis) if prior.basis else None,
            "confirmed_by": prior.confirmed_by,
            "override_note": prior.note,
        }
    )


def _readable(conn: sqlite3.Connection, run: dict) -> bool:
    """Every verdict of the run can be shown. One that cannot (pipeline.StoredVerdictInvalid)
    keeps every page of the case closed until a re-run takes it out, so that re-run is always
    made; after a change it leaves every claim to the full audit."""
    try:
        for claim_id in run["manifest"]:
            pipeline.load_verdict(conn, claim_id, run["run_id"])
    except pipeline.StoredVerdictInvalid:
        return False
    return True


def _new_run_id(conn: sqlite3.Connection, now: datetime) -> str:
    base = "run:" + now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id, n = base, 1
    while conn.execute("SELECT 1 FROM pipeline_runs WHERE id = ?", (run_id,)).fetchone():
        n += 1
        run_id = f"{base}-{n}"
    return run_id


def _older_versions(
    conn: sqlite3.Connection, evidence_from: str, manifest: dict, components: dict | None = None
) -> bool:
    """True when a check the audit stored, or its assumption filler, has another version now, or
    the phone-zone hold did not judge its checks (an audit before the hold, or with it off)."""
    if components is not None and components.get("zone_hold") != pipeline.HOLD_COMPONENT:
        return True
    now = {c.name: c.version for c in checks.create(conn)}
    stored = pipeline.load_checks(conn, [i for m in manifest.values() for i in m["checks"]])
    if any(now.get(c.check_name, c.check_version) != c.check_version for c in stored):
        return True
    return any(
        json.loads(params or "{}").get(CODE_VERSION_PARAM, FILLER_VERSION) != FILLER_VERSION
        for (params,) in conn.execute(
            "SELECT params_json FROM model_runs WHERE pipeline_run_id = ? AND purpose ="
            " 'assumptions'",
            (evidence_from,),
        )
    )


def refused(conn: sqlite3.Connection, run: Mapping[str, object]) -> bool:
    """Whether a re-run of the rules on this finished audit is refused (`redecide`), so that only
    a full audit brings its verdicts up to date. For the pages and the report, which name one of
    the two."""
    old = inputs_stale(str(run.get("rule_version") or "")) is not None
    return old or bool(changes_said(conn, run))


def redecide(
    conn: sqlite3.Connection, requested_by: str, clock: Clock | None = None
) -> RedecideResult:
    """Re-decide every audited claim from stored evidence and current reviews. All or nothing."""
    _expert(requested_by)
    if rules.RULE_VERSION.endswith("-stub"):
        raise ReviewError("the verdict rules are not written yet")
    if pipeline.view_run(conn) != pipeline.last_run(conn):
        raise ReviewError(
            "the latest audit has not finished; resume it before re-running the verdicts"
        )
    src = pipeline.last_run(conn)
    if src is None:
        raise ReviewError("no completed audit to re-decide; run the audit first")
    stale = inputs_stale(str(src.get("rule_version") or ""))
    if stale is not None:
        raise ReviewError(
            f"this audit ran under rules {src.get('rule_version')}; rules {stale} build "
            "assumptions differently, so run the full audit instead of re-running the verdicts"
        )
    changed = changes_said(conn, src)
    if changed and _readable(conn, src):
        raise ReviewError(
            f"{changed} after the audit, and its checks read that; run the full audit to bring "
            "the verdicts up to date"
        )
    now = (clock or (lambda: datetime.now(UTC)))()
    result = RedecideResult(
        run_id=_new_run_id(conn, now), from_run=src["run_id"], fake=bool(src.get("fake"))
    )
    evidence_from = src.get("evidence_from_run", src["run_id"])
    made = conn.execute(
        "SELECT rule_version FROM pipeline_runs WHERE id = ?", (evidence_from,)
    ).fetchone()
    if made is not None and made[0] != rules.RULE_VERSION:
        result.older_checks = (
            f"The checks are those of the audit made under rules {made[0]}. A check added since "
            f"has not run: only the full audit runs it."
        )
    elif _older_versions(conn, evidence_from, src["manifest"], src.get("components") or {}):
        result.older_checks = (
            "The assumptions and checks were made by an older version of the code. Only the full "
            "audit makes them again."
        )
    cfg = {
        "mode": MODE,
        "from_run": src["run_id"],
        "evidence_from_run": evidence_from,
        "fake": result.fake,
        "requested_by": requested_by,
        # The labels re-used here were kept or dropped by the evidence run's quote check.
        "quote_check": src["config"].get("quote_check"),
        "build": build.build_info(),  # the build that re-ran the rules
        # ...and the one that made the reused assumptions, checks and labels (Codex on #91).
        "evidence_build": src["config"].get("evidence_build", src["config"].get("build")),
    }
    if isinstance(src["config"].get("cloud"), dict):
        cfg["cloud"] = src["config"]["cloud"]  # the reused labels' cloud decision, for the report
    db.upgrade_verdicts(conn)  # a case made before 0.8.0 cannot store a checked verdict
    db.ensure_side_tables(conn)  # nor, before 0.10.0, export the service and kind tables
    with conn:
        conn.execute(
            "INSERT INTO pipeline_runs (id, started_at_utc, finished_at_utc, status, baker_version,"
            " contracts_version, rule_version, config_json, note)"
            " VALUES (?, ?, NULL, ?, ?, ?, ?, ?, NULL)",
            (
                result.run_id,
                pipeline.iso(now),
                PipelineRunStatus.RUNNING.value,
                pipeline.PIPELINE_VERSION,
                CONTRACTS_VERSION,
                rules.RULE_VERSION,
                canonical_json(cfg),
            ),
        )
    manifest_in: dict[str, dict[str, list[str]]] = src["manifest"]
    edited = edited_after(conn, src["started_at_utc"])
    retyped = type_changed_after(conn, src["started_at_utc"])
    manifest: dict[str, dict[str, list[str]]] = {}
    accepted = testability.accepted_in(conn, src)  # the step's proposals the audit used
    priors = _priors(conn, src["run_id"])
    try:
        with conn:
            # an answer given while this runs waits for it, so no claim is decided on the answers
            # before it and stored after it
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            stipulations = pipeline.load_stipulations(conn)
            logged = parts_of_claim.logged(conn, src)  # rule 5: what the claim search proposed
            reader = (
                parts_of_claim.Reader(conn) if any(x.answered for x in logged.values()) else None
            )
            for claim in pipeline.load_claims(conn):
                items = manifest_in.get(claim.id)
                if items is None:
                    result.skipped[claim.id] = "added after the audit; run the full audit"
                    continue
                if changed:  # here only to take out a stored verdict that no page can show
                    result.skipped[claim.id] = f"{changed} after the audit; run the full audit"
                    continue
                if claim.id in edited:
                    result.skipped[claim.id] = "text edited after the audit; run the full audit"
                    continue
                if claim.id in retyped:  # another type asks for other assumptions
                    result.skipped[claim.id] = "type changed after the audit; run the full audit"
                    continue
                reworded.ask_again(conn, claim, items["evidence"], now)
                found = logged.get(claim.id)
                parts = reader.parts(claim, found) if reader and found else ()
                if parts:  # what the rules read, for core/bundle/verify.py
                    audit_log.append(
                        conn,
                        now,
                        "system",
                        parts_of_claim.PARTS_ACTION,
                        parts_of_claim.entry(result.run_id, claim.id, parts),
                    )
                decision = _decide(
                    conn,
                    claim,
                    items,
                    accepted,
                    stipulations,
                    result.run_id,
                    parts,
                    found.same_event if found else (),
                ).model_copy(update={"decided_at_utc": now})  # the run's clock, not rules.py's
                _store(conn, decision)
                prior = priors.get(claim.id)
                if prior is not None and prior.confirmed_by is not None:
                    if _same_decision(prior, decision):
                        decision = _carry(conn, prior, decision, now, requested_by)
                        result.carried.append(claim.id)
                    else:
                        result.lapsed.append(claim.id)
                manifest[claim.id] = items
                result.decisions.append(decision)
            components = {**src["components"], "rule": RULE_COMPONENT}
            audit_log.append(
                conn,
                now,
                "system",
                pipeline.RUN_ACTION,
                {
                    "run_id": result.run_id,
                    "run_sha256": pipeline.run_digest(conn, result.run_id),
                    "finished_at_utc": pipeline.iso(now),
                    "decided_at_utc": pipeline.iso(now),
                    "fake": result.fake,
                    "rules_pending": False,
                    "components": components,
                    "manifest": manifest,
                    "dropped_labels": 0,
                    "irrelevant_labels": 0,
                    "questions_asked": 0,
                    "stored_items": 0,
                    "reviewer_failures": 0,
                    "mode": MODE,
                    "from_run": src["run_id"],
                    "evidence_from_run": evidence_from,
                    "requested_by": requested_by,
                    "skipped": result.skipped,
                    "unlabeled": {
                        k: v for k, v in src.get("unlabeled", {}).items() if k in manifest
                    },
                    "not_tested": {
                        k: v for k, v in src.get("not_tested", {}).items() if k in manifest
                    },
                    "no_answer": {
                        k: v for k, v in src.get("no_answer", {}).items() if k in manifest
                    },
                    "not_tested_records": {
                        k: v for k, v in src.get("not_tested_records", {}).items() if k in manifest
                    },
                },
            )
            conn.execute(
                "UPDATE pipeline_runs SET status = ?, finished_at_utc = ? WHERE id = ?",
                (PipelineRunStatus.COMPLETED.value, pipeline.iso(now), result.run_id),
            )
    except Exception as e:
        with conn:
            conn.execute(
                "UPDATE pipeline_runs SET status = ?, finished_at_utc = ?, note = ? WHERE id = ?",
                (PipelineRunStatus.FAILED.value, pipeline.iso(now), str(e)[:2000], result.run_id),
            )
            audit_log.append(
                conn,
                now,
                "system",
                pipeline.HALT_ACTION,
                {"run_id": result.run_id, "error": str(e)},
            )
        raise
    return result


def _decide(
    conn: sqlite3.Connection,
    claim: Claim,
    items: Mapping[str, list[str]],
    accepted: Mapping[str, tuple[list[str], str]],
    stipulations: list[Stipulation],
    run_id: str,
    parts: Sequence[ClaimPart],
    same_event: Sequence[SameEvent],
) -> VerdictDecision:
    """One claim's verdict from what the audit stored, the reviews as they stand and the parts of
    its claim-search answer, checked by core/audit/invariants.py."""
    assumptions = pipeline.load_assumptions(conn, items["assumptions"])
    checks = pipeline.load_checks(conn, items["checks"])
    evidence = pipeline.load_evidence(conn, items["evidence"])
    decision = rules.decide_verdict(
        claim,
        assumptions,
        evidence,
        checks,
        stipulations,
        run_id,
        **testability.verdict_inputs(conn, accepted, claim.id, checks),
        confirmed_near=near_miss.confirmed(conn, claim.id, assumptions, checks),
        expert_dismissed=pipeline.expert_dismissed(conn, items["evidence"]),
        counted=pipeline.counted_records(conn, checks),
        claim_parts=parts,
        same_event=same_event,
    )
    invariants.check_decision(
        conn, claim, assumptions, evidence, checks, stipulations, decision, run_id, parts
    )
    return decision


def preview(
    conn: sqlite3.Connection,
    run: dict,
    claim: Claim,
    parts: Sequence[ClaimPart],
    same_event: Sequence[SameEvent],
) -> VerdictDecision | None:
    """What a re-run would give one claim now. Writes nothing, and no page shows it as a verdict:
    the claim page asks the one question of rule 5 by it, and the app re-runs the verdicts when a
    decision on a part changes one. None for a claim a re-run leaves out."""
    items = run["manifest"].get(claim.id)
    if items is None or claim.id in edited_after(conn, run["started_at_utc"]):
        return None
    return _decide(
        conn,
        claim,
        items,
        testability.accepted_in(conn, run),
        pipeline.load_stipulations(conn),
        run["run_id"],
        parts,
        same_event,
    )


def _store(conn: sqlite3.Connection, d: VerdictDecision) -> None:
    """The same verdicts row a full run writes (core/pipeline.py, _Run.claim)."""
    conn.execute(
        "INSERT INTO verdicts (id, claim_id, pipeline_run_id, verdict, supported_basis,"
        " rule_version, reasons_json, coverage_json, cited_json, decided_at_utc,"
        " confirmed_by, override_note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
        (
            d.id,
            d.claim_id,
            d.pipeline_run_id,
            d.verdict.value,
            d.supported_basis.value if d.supported_basis else None,
            d.rule_version,
            canonical_json(list(d.reasons)),
            canonical_json([cv.model_dump(mode="json") for cv in d.coverage]),
            pipeline.cited_json(d),
            pipeline.iso(d.decided_at_utc),
        ),
    )
