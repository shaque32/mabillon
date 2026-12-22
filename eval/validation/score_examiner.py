"""The examiner step of validation v6 (plan amendment 2): how accurate the verdicts are once
someone has reviewed them. score_hickman runs it with --plan v6; nothing here is a bar.

A. Accept everything: the rubber-stamp expert (eval/simulated_expert.py) accepts every labeled
   item of the run on a private copy, then the rules decide again. Twice: with no proposed
   identity link confirmed, and with every one confirmed. It needs no key and no person, so it
   is a bound on the worst reviewer, never an accuracy.
B. A blind examiner on a fixed sample: they review the run's own case in the app and hand back
   the case database. The sample is drawn from the claim ids alone (examiner_sample), so nobody
   chooses it. The rules decide again on a private copy of what they hand back, and only the
   sample's claims are scored, beside the same claims before the review.

What a reviewed case must be, or it is refused: the case the scored results.zip holds (same
build, and the audit log it was handed over with is the start of the one that came back), with
no claim, record, assumption, check, label or model call added or changed. A review can change
only what the app's review actions write (REVIEW_WRITES); a change to any other table (a person,
a stipulation, a name) is outside the plan's instructions, so it is listed beside the result.
The verdicts scored are the rules' own: an examiner's override is listed, never scored.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.contracts import GoldClaim, SupportedBasis, Verdict
from eval.validation.card import build_card, rate
from eval.validation.hickman_run import SQLITE_SIDECARS, stamped_build

# Amendment 2: sort the claim ids by SHA-256 of "<prefix>:<id>" and take the first 30.
SAMPLE_PREFIX = "v6-examiner-2026-12-15"
SAMPLE_SIZE = 30
# The tables the plan's review actions write: accept or dismiss an item, confirm or reject a
# link, and the runs, verdicts and log entries the app makes when it decides again.
REVIEW_WRITES = frozenset(
    {
        "evidence_reviews",
        "identity_links",
        "pipeline_runs",
        "run_claims",
        "verdicts",
        "audit_log",
    }
)
# What the run found and what the model said. A review never writes these, so a difference means
# the case is not the one that was handed over.
FIXED = frozenset(
    {
        "sources",
        "source_coverage",
        "threads",
        "messages",
        "message_recipients",
        "message_services",
        "attachments",
        "calls",
        "call_kinds",
        "contacts",
        "locations",
        "govdocs",
        "govdoc_paragraphs",
        "claims",
        "model_runs",
        "model_calls",
        "assumptions",
        "evidence_items",
        "check_results",
    }
)
SCORER = "expert:eval-examiner-score"


def examiner_sample(claim_ids: list[str], size: int = SAMPLE_SIZE) -> list[str]:
    """The first `size` claim ids in the amendment's hash order. A larger sample only adds to a
    smaller one."""
    if len(set(claim_ids)) != len(claim_ids):
        raise SystemExit("examiner sample: a claim id is repeated")
    if not 0 < size <= len(claim_ids):
        raise SystemExit(f"examiner sample: {size} of {len(claim_ids)} claims cannot be drawn")
    return sorted(
        claim_ids, key=lambda c: hashlib.sha256(f"{SAMPLE_PREFIX}:{c}".encode()).hexdigest()
    )[:size]


def _copy(case: Path, to: Path) -> Path:
    """A private copy with the journals SQLite would need to read the case whole."""
    for s in SQLITE_SIDECARS:
        to.with_name(to.name + s).unlink(missing_ok=True)
    shutil.copyfile(case, to)
    for s in SQLITE_SIDECARS:
        side = case.with_name(case.name + s)
        if side.exists():
            shutil.copyfile(side, to.with_name(to.name + s))
    return to


def accept_everything(case: Path, mapped: list[GoldClaim], work: Path) -> dict[str, Any]:
    """Measure A, both ways, on copies of the audited case."""
    from core import pipeline
    from core.db import connect
    from core.review.redecide import redecide
    from eval.simulated_expert import RUBBER_STAMP, rubber_stamp_review

    now = datetime.now(UTC)
    out: dict[str, Any] = {}
    for name, links in (("no_links", False), ("all_links", True)):
        db = _copy(case, work / f"accept_{name}.db")
        with closing(connect(db)) as conn:
            run = pipeline.last_run(conn)
            if run is None:
                raise SystemExit("examiner step: the case holds no completed audit")
            decided = rubber_stamp_review(conn, run["manifest"], lambda: now, confirm_links=links)
            redecide(conn, RUBBER_STAMP, lambda: now)
            card = build_card(mapped, pipeline.predictions(conn))
        out[name] = {"review": decided.summary(), "card": card}
    return out


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }


def _digest(conn: sqlite3.Connection, table: str) -> str | None:
    """A hash of a table's columns and rows in any order; None for a table with no rows, so an
    empty table the app adds on opening is no change."""
    cur = conn.execute(f'SELECT * FROM "{table}"')  # noqa: S608  # a name from sqlite_master
    names = repr([d[0] for d in cur.description])
    rows = sorted(repr(r) for r in cur)
    return hashlib.sha256("\n".join([names, *rows]).encode()).hexdigest() if rows else None


def _changed_tables(before: sqlite3.Connection, after: sqlite3.Connection) -> list[str]:
    a, b = _tables(before), _tables(after)
    return sorted(
        t
        for t in (a | b) - REVIEW_WRITES
        if (_digest(before, t) if t in a else None) != (_digest(after, t) if t in b else None)
    )


def _log(conn: sqlite3.Connection) -> list[tuple]:
    return conn.execute("SELECT * FROM audit_log ORDER BY seq").fetchall()


def _same_case(before: sqlite3.Connection, after: sqlite3.Connection, name: str) -> list[str]:
    """Refuse a returned case that is not the audited one, reviewed. Returns the other tables
    that changed, for the score to list."""
    if stamped_build(before) != stamped_build(after):
        raise SystemExit(f"{name}: not the case the scored run published (another build)")
    first, second = _log(before), _log(after)
    if second[: len(first)] != first:
        raise SystemExit(f"{name}: its audit log does not continue the scored run's")
    changed = _changed_tables(before, after)
    fixed = [t for t in changed if t in FIXED]
    if fixed:
        raise SystemExit(
            f"{name}: the run's own records, labels or checks differ from the scored run's"
            f" ({', '.join(fixed)}), so this is not that run, reviewed"
        )
    return changed


def _reviewers(conn: sqlite3.Connection, before: sqlite3.Connection) -> list[str]:
    was = {r[0] for r in before.execute("SELECT id FROM evidence_reviews")}
    return sorted(
        {
            who  # "expert:<name>", "counsel:<name>" or "ai:<model>"
            for rid, who in conn.execute("SELECT id, reviewer FROM evidence_reviews")
            if rid not in was
        }
    )


@dataclass(frozen=True)
class _Final:
    """One claim after the review, with what build_card reads of a Prediction."""

    claim_id: str
    verdict: Verdict
    supported_basis: SupportedBasis | None


def _overridden(before: sqlite3.Connection, after: sqlite3.Connection) -> set[str]:
    """The claims the examiner overrode. Read from the log: an override to Supported lapses when
    the rules decide again, so the new verdicts alone would not show it."""
    start = len(_log(before))
    ids = [
        json.loads(payload).get("verdict_id")
        for (payload,) in after.execute(
            "SELECT payload_json FROM audit_log WHERE action = 'verdict.override' AND seq > ?",
            (start,),
        )
    ]
    claim_of = dict(after.execute("SELECT id, claim_id FROM verdicts"))
    return {claim_of[i] for i in ids if i in claim_of}


def examiner_step(
    case: Path,
    reviewed: Path,
    mapped: list[GoldClaim],
    work: Path,
    size: int = SAMPLE_SIZE,
) -> dict[str, Any]:
    """Measure B: `case` is the audited case as the run published it, `reviewed` the one the
    examiner handed back. Neither is written to."""
    from core import pipeline
    from core.db import connect
    from core.review.redecide import _priors, redecide
    from core.review.status import claim_states

    sample = examiner_sample([g.claim_id for g in mapped], size)
    gold = [g for g in mapped if g.claim_id in set(sample)]
    with (
        closing(connect(_copy(case, work / "before.db"))) as before,
        closing(connect(_copy(reviewed, work / "after.db"))) as after,
    ):
        run = pipeline.last_run(before)
        if run is None:
            raise SystemExit("examiner step: the scored run holds no completed audit")
        other = _same_case(before, after, reviewed.name)
        reviewers = _reviewers(after, before)
        # what the tool put to the examiner, before any review
        shown = {s.claim.id for s in claim_states(before, run=run) if s.awaiting_expert} & set(
            sample
        )
        first = [p for p in pipeline.predictions(before) if p.claim_id in set(sample)]

        now = datetime.now(UTC)
        again = redecide(after, SCORER, lambda: now)
        missing = [c for c in sample if c in again.skipped]
        if missing:
            raise SystemExit(
                f"{reviewed.name}: the rules skip {', '.join(missing)}"
                f" ({again.skipped[missing[0]]})"
            )
        states = {s.claim.id: s for s in claim_states(after)}
        priors = _priors(after, again.run_id)
        overridden = sorted(_overridden(before, after) & set(sample))
        final = []
        for c in sample:
            p = priors[c]
            # an override replaced the stored basis, so the rules' own is not known for it
            basis = p.basis if p.verdict == p.rules_verdict else None
            final.append(
                _Final(c, Verdict(p.rules_verdict), SupportedBasis(basis) if basis else None)
            )
        undecided = [c for c in sample if _to_review(states[c]) and states[c].expert_decided == 0]
    got = {p.claim_id: p.verdict for p in final}
    wrong = {g.claim_id for g in gold if g.gold_verdict is not Verdict.SUPPORTED}
    accepted = sorted(c for c in shown & wrong if got[c] is Verdict.SUPPORTED)
    return {
        "sample": sample,
        "reviewed_sha256": hashlib.sha256(reviewed.read_bytes()).hexdigest(),
        "reviewers": reviewers,
        "after_review": build_card(gold, final),  # type: ignore[arg-type]
        "before_review": build_card(gold, first),
        # claims shown as support found whose key verdict is not Supported, and those of them
        # the review made Supported
        "wrong_support_accepted": rate(len(accepted), len(shown & wrong)) | {"claims": accepted},
        "never_reviewed": undecided,  # had items to decide, and none was decided
        "overridden": overridden,  # scored by the rules' verdict, not the override
        "other_tables_changed": other,
    }


def _to_review(state: Any) -> bool:  # noqa: ANN401  # core.review.status.ClaimState
    return bool(state.expert_decided or state.open_support or state.ai_accepted
                or state.open_contradicts or state.open_against)  # fmt: skip


# ---------------------------------------------------------------- the score's lines


def _r(r: dict[str, Any]) -> str:
    if not r["n"]:
        return "0 of 0"
    lo, hi = r["ci95"]
    return f"{r['k']} of {r['n']} ({r['rate']:.1%}; 95% CI {lo:.1%} to {hi:.1%})"


ROWS = (
    ("Verdict accuracy", "accuracy"),
    ("Always-Unproven baseline", "unproven_baseline"),
    ("Decided recall", "decided_recall"),
    ("False Supported", "false_supported"),
    ("False Contradicted", "false_contradicted"),
)


def _table(columns: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [
        "| Measure | " + " | ".join(name for name, _ in columns) + " |",
        "| --- |" + " --- |" * len(columns),
        *(
            f"| {label} | " + " | ".join(_r(card[key]) for _, card in columns) + " |"
            for label, key in ROWS
        ),
    ]


def render_lines(accept_everything: dict[str, Any], examiner: dict[str, Any] | None) -> list[str]:
    accept = accept_everything
    links = accept["all_links"]["review"]["links_confirmed"]
    lines = [
        "## After a review (plan amendment 2; reported, never a bar)",
        "",
        "### A. Accept everything: a bound, not an accuracy",
        "",
        "A reviewer who accepts every labeled item, whatever it says. The rules decide again;"
        f" no check is re-run. Proposed identity links in the case: {links}.",
        "",
        *_table(
            [
                ("No link confirmed", accept["no_links"]["card"]),
                ("Every link confirmed", accept["all_links"]["card"]),
            ]
        ),
        "",
        "### B. A blind examiner on the fixed sample",
        "",
    ]
    if examiner is None:
        return [*lines, "Not scored: no reviewed case was given (--examiner-case).", ""]
    e = examiner
    named = (
        ("Claims with items to review and none decided", e["never_reviewed"]),
        ("Claims the examiner overrode (scored by the rules' verdict)", e["overridden"]),
        ("Other tables changed, outside the plan's review actions", e["other_tables_changed"]),
    )
    return [
        *lines,
        f"{len(e['sample'])} claims, drawn from the claim ids alone. Reviewed case SHA-256"
        f" `{e['reviewed_sha256']}`. Reviewed by: {', '.join(e['reviewers']) or 'nobody'}.",
        "",
        *_table(
            [
                ("After the examiner", e["after_review"]),
                ("Before any review", e["before_review"]),
            ]
        ),
        "",
        'Wrong "support found" suggestions the review made Supported:'
        f" {_r(e['wrong_support_accepted'])}.",
        "",
        *(f"{label}: {', '.join(ids) or 'none'}." for label, ids in named),
        "",
    ]
