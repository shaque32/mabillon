"""The examiner step of validation v6 (plan amendment 2): how accurate the verdicts are once
someone has reviewed them. score_hickman runs it with --plan v6; nothing here is a bar.

A. Accept everything: the rubber-stamp expert (eval/simulated_expert.py) accepts every labeled
   item of the run on a private copy, then the rules decide again. It needs no key and no person,
   so it shows the worst a reviewer who approves everything could do, never an accuracy. It is not
   a ceiling on false Supported: accepting a contradicting item can stop a claim from being
   Supported, and a reviewer who dismisses it would not be stopped. Identity links are left alone:
   re-deciding reads the stored checks and never the links, so confirming one cannot change a
   verdict until the audit runs again.
B. A blind examiner on a fixed sample: they review the run's own case in the app and hand back
   the case database. The claims are taken in a hash order of their ids until SAMPLE_SIZE of them
   have an item the run labeled (examiner_sample), so nobody chooses them. The examiner reviews
   those; the claims passed on the way have nothing to accept or dismiss and keep the run's
   verdict. Their logged accepts and dismissals are entered again on a private copy of the run's own
   case and the rules decide there, so nothing else in the returned file (a trigger, a view, a row
   of another table) can move a verdict. The sample is scored whole, beside the same claims before
   the review, and again over the reviewable claims only.

`python -m eval.validation.score_examiner results.zip` prints the claims to review. It reads no key.

What a reviewed case must be, or it is refused: the case the scored results.zip holds (same
build, and the audit log it was handed over with is the start of the one that came back), with
no claim, record, assumption, check, label or model call added or changed. A review can change
only what the app's review actions write (REVIEW_WRITES); a change to any other table (a person,
a stipulation, a name) is outside the plan's instructions, so it is listed beside the result, and
so is every logged action the plan does not name. The returned audit log must verify, and must
agree with the stored decisions, as when the app opens a case. A run audited under other rules
than this checkout's is refused: its verdicts would change with no review at all.
The verdicts scored are the rules' own: an examiner's override is listed, never scored.

Readiness marks (plan amendment 7), beside the bars and never one of them:
- M1 is measure A.
- M2 is a reviewer who accepts the supporting items and dismisses every other one, the app's
  doubts included.
- M3 is the key-guided expert (score_hickman's R2), a ceiling and never an accuracy.
The careless reviewer (fallible_review at CARELESS_RATES) is reported and is no mark. Marks M4 to
M6 and the claim search's parts are not scored here yet.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.audit import rules, testability
from core.bundle import verify
from core.contracts import EvidenceStatus, GoldClaim, Stance, Verdict
from core.pipeline import RUN_ACTION
from core.review import actions, audit_log
from core.review.redecide import CARRY_ACTION
from eval.validation.card import build_card, rate, wilson
from eval.validation.hickman_run import SQLITE_SIDECARS, stamped_build

if TYPE_CHECKING:
    from eval.simulated_expert import ExpertReview

# Amendment 2: sort the claim ids by SHA-256 of "<prefix>:<id>", and take them in that order until
# 30 of them have an item to review.
SAMPLE_PREFIX = "v6-examiner-2026-12-15"
SAMPLE_SIZE = 30

# Amendment 7's marks. M1 and M2: at most this many claims wrongly Supported or Contradicted.
MAX_WRONG = 1
# M3: the share of answerable claims (keyed Supported or Contradicted) the key-guided expert gets
# right, and the lower end of its 95% interval.
CEILING_PERCENT, CEILING_LOW_PERCENT = 70, 60
# The careless reviewer: the share of its decisions that are wrong, each drawn under every seed.
CARELESS_RATES = (0.05, 0.10)
CARELESS_SEEDS = (0, 1, 2)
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
# What the log may hold after a review: the plan's own actions, and the entries the app writes for
# itself. An override is listed on its own; anything else is listed as outside the plan.
PLAN_ACTIONS = frozenset({"evidence.decide", "identity.decide", "verdict.override"})
APP_ACTIONS = frozenset({"view", RUN_ACTION, CARRY_ACTION})
SCORER = "expert:eval-examiner-score"


@dataclass(frozen=True)
class Sample:
    """The claims scored, in hash order, and those of them the examiner reviews."""

    claims: list[str]
    review: list[str]


def examiner_sample(claim_ids: list[str], reviewable: set[str], size: int = SAMPLE_SIZE) -> Sample:
    """The claim ids in the amendment's hash order, up to and including the `size`-th one with an
    item to review; every claim when fewer than that have one. A larger sample only adds to a
    smaller one."""
    if len(set(claim_ids)) != len(claim_ids):
        raise SystemExit("examiner sample: a claim id is repeated")
    if size < 1:
        raise SystemExit("examiner sample: draw at least one claim")
    order = sorted(
        claim_ids, key=lambda c: hashlib.sha256(f"{SAMPLE_PREFIX}:{c}".encode()).hexdigest()
    )
    review = [c for c in order if c in reviewable][:size]
    if not review:
        raise SystemExit("examiner sample: no claim has an item to review")
    end = order.index(review[-1]) + 1 if len(review) == size else len(order)
    return Sample(order[:end], review)


def _reviewable(states: list[Any]) -> set[str]:
    """The claims with an item an examiner can accept or dismiss that a verdict can rest on."""
    return {s.claim.id for s in states if _to_review(s)}


def _this_rules(run: dict[str, Any]) -> None:
    """Refuse a run audited under other rules: re-deciding would mix their change with the
    review's."""
    if run.get("rule_version") != rules.RULE_VERSION:
        raise SystemExit(
            f"examiner step: the run was audited under rules {run.get('rule_version')} and this"
            f" checkout decides under {rules.RULE_VERSION}; score it from the commit it ran on"
        )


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


def _journals(case: Path) -> dict[str, str]:
    """The hash of each journal that came back with the case, which holds part of what is scored
    (-shm is only an index of -wal)."""
    return {
        s: hashlib.sha256(side.read_bytes()).hexdigest()
        for s in SQLITE_SIDECARS
        if s != "-shm" and (side := case.with_name(case.name + s)).exists()
    }


def _wrong(mapped: list[GoldClaim], predictions: list[Any]) -> dict[str, list[str]]:
    """The claims decided against the key, by the verdict they were given."""
    got = {p.claim_id: p.verdict for p in predictions}
    return {
        v.value: [
            g.claim_id for g in mapped if got.get(g.claim_id) is v and g.gold_verdict is not v
        ]
        for v in (Verdict.SUPPORTED, Verdict.CONTRADICTED)
    }


def _reviewed_by(
    case: Path,
    mapped: list[GoldClaim],
    work: Path,
    actor: str,
    reviewer: Callable[[sqlite3.Connection, dict[str, Any], Callable[[], datetime]], ExpertReview],
) -> dict[str, Any]:
    """One simulated reviewer on a copy of the audited case, and the rules deciding again."""
    from core import pipeline
    from core.db import connect
    from core.review.redecide import redecide

    now = datetime.now(UTC)
    with closing(connect(_copy(case, work / "accept.db"))) as conn:
        run = pipeline.last_run(conn)
        if run is None:
            raise SystemExit("examiner step: the case holds no completed audit")
        _this_rules(run)
        links = conn.execute(
            "SELECT COUNT(*) FROM identity_links WHERE status = 'proposed'"
        ).fetchone()[0]
        decided = reviewer(conn, run["manifest"], lambda: now)
        redecide(conn, actor, lambda: now)
        predictions = pipeline.predictions(conn)
    return {
        "review": decided.summary(),
        "card": build_card(mapped, predictions),
        "wrong": _wrong(mapped, predictions),
        "links_proposed": links,
    }


def accept_everything(
    case: Path, mapped: list[GoldClaim], work: Path, only: Stance | None = None
) -> dict[str, Any]:
    """Measure A, on a copy of the audited case. With `only`, the reviewer
    accepts the items of that label and dismisses the rest."""
    from eval.simulated_expert import RUBBER_STAMP, rubber_stamp_review

    return _reviewed_by(
        case, mapped, work, RUBBER_STAMP, lambda c, m, t: rubber_stamp_review(c, m, t, only)
    )


def careless(case: Path, mapped: list[GoldClaim], work: Path) -> list[dict[str, Any]]:
    """The key-guided expert with a share of its decisions wrong, once per rate and seed."""
    from eval.simulated_expert import FALLIBLE, GoldKey, fallible_review

    gold = GoldKey(mapped)
    return [
        {"rate": rate_, "seed": seed}
        | _reviewed_by(
            case,
            mapped,
            work,
            FALLIBLE,
            lambda c, m, t, r=rate_, s=seed: fallible_review(c, gold, m, t, r, s),
        )
        for rate_ in CARELESS_RATES
        for seed in CARELESS_SEEDS
    ]


def marks(
    everything: dict[str, Any], support_only: dict[str, Any], ceiling: dict[str, Any]
) -> list[dict[str, Any]]:
    """Amendment 7's marks M1 to M3. A claim the run gave no verdict fails all three: a missing
    verdict is never a right one, and never a proof that nothing went wrong."""
    out = []
    for mark, name, r in (
        ("M1", "Accept everything", everything),
        ("M2", "Accept the support, dismiss the rest", support_only),
    ):
        ids = r["wrong"][Verdict.SUPPORTED.value] + r["wrong"][Verdict.CONTRADICTED.value]
        whole = not r["card"]["not_predicted"]
        out.append(
            {
                "mark": mark,
                "name": name,
                "wrong": r["wrong"],
                "result": rate(len(ids), r["card"]["claims"]),
                "pass": whole and len(ids) <= MAX_WRONG,
            }
        )
    right = ceiling["decided_recall"]
    # from the counts, never the rounded rate: 69.996% is not 70%
    met = (
        right["n"] > 0
        and 100 * right["k"] >= CEILING_PERCENT * right["n"]
        and 100 * wilson(right["k"], right["n"])[0] >= CEILING_LOW_PERCENT
        and not ceiling["not_predicted"]
    )
    out.append({"mark": "M3", "name": "A perfect review", "result": right, "pass": bool(met)})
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


def _other_actions(before: sqlite3.Connection, after: sqlite3.Connection) -> dict[str, int]:
    """The logged actions of the review that the plan does not name, with their counts."""
    done = Counter(
        action
        for (action,) in after.execute(
            "SELECT action FROM audit_log WHERE seq > ?", (len(_log(before)),)
        )
    )
    return {a: done[a] for a in sorted(done) if a not in PLAN_ACTIONS | APP_ACTIONS}


def _same_case(before: sqlite3.Connection, after: sqlite3.Connection, name: str) -> list[str]:
    """Refuse a returned case that is not the audited one, reviewed. Returns the other tables
    that changed, for the score to list."""
    try:
        audit_log.require_intact(after)  # its chain, and each stored decision against the log
    except audit_log.ChainBroken as e:
        raise SystemExit(f"{name}: {e}") from None
    if stamped_build(before) != stamped_build(after):
        raise SystemExit(f"{name}: not the case the scored run published (another build)")
    first, second = _log(before), _log(after)
    if second[: len(first)] != first:
        raise SystemExit(f"{name}: its audit log does not continue the scored run's")
    changed = _changed_tables(before, after)
    # require_intact ties only an expert's decisions to the log, and the plan has no other reviewer
    was, now = _reviews(before), _reviews(after)
    if any(now.get(k) != row for k, row in was.items()):
        raise SystemExit(f"{name}: a review the scored run holds was changed or removed")
    tied = verify._Out()  # require_intact reads an entry's status and reason; this reads the rest
    verify._expert_reviews(after, tied)
    if tied.failed():
        raise SystemExit(f"{name}: a decision's item, examiner or time is not the one it logged")
    if any(kind != "expert" for k, (kind, *_) in now.items() if k not in was):
        raise SystemExit(f"{name}: it holds a new review that is not an examiner's own decision")
    fixed = [t for t in changed if t in FIXED]
    if fixed:
        raise SystemExit(
            f"{name}: the run's own records, labels or checks differ from the scored run's"
            f" ({', '.join(fixed)}), so this is not that run, reviewed"
        )
    return changed


def _reviews(conn: sqlite3.Connection) -> dict[str, tuple]:
    return {
        r[0]: r[1:]
        for r in conn.execute(
            "SELECT id, reviewer_kind, evidence_id, seq, reviewer, status, reason, model_run_id,"
            " model_call_id, decided_at_utc FROM evidence_reviews"
        )
    }


def _reviewers(conn: sqlite3.Connection, before: sqlite3.Connection) -> list[str]:
    was = {r[0] for r in before.execute("SELECT id FROM evidence_reviews")}
    return sorted(
        {
            who  # "expert:<name>", "counsel:<name>" or "ai:<model>"
            for rid, who in conn.execute("SELECT id, reviewer FROM evidence_reviews")
            if rid not in was
        }
    )


def _enter_decisions(before: sqlite3.Connection, after: sqlite3.Connection, name: str) -> None:
    """Enter the examiner's logged accepts and dismissals on `before`, a private copy of the
    scored run's case, as the app stores them. Only the returned log is read for them, and the
    result must be the decisions the returned case shows."""
    entries = after.execute(
        "SELECT at_utc, actor, payload_json FROM audit_log"
        " WHERE action = 'evidence.decide' AND seq > ? ORDER BY seq",
        (len(_log(before)),),
    ).fetchall()
    for at, actor, payload in entries:
        p = json.loads(payload)
        when = datetime.fromisoformat(at)
        try:
            actions.decide_evidence(
                before,
                p["evidence_id"],
                EvidenceStatus(p["status"]),
                actor,
                p["reason"],
                lambda when=when: when,
            )
        except (actions.ReviewError, KeyError, ValueError) as e:
            raise SystemExit(f"{name}: a logged decision cannot be entered again ({e})") from None
    if _reviews(before) != _reviews(after):
        raise SystemExit(f"{name}: its decisions are not the ones its log gives")


def _overridden(before: sqlite3.Connection, after: sqlite3.Connection) -> set[str]:
    """The claims the examiner overrode, from the returned log. They are only listed: the scored
    verdicts are decided on the run's own case, which holds no override."""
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
    from core.review.redecide import redecide
    from core.review.status import AWAITING_EXPERT, claim_states

    returned = _copy(reviewed, work / "after.db")
    # of the copy, before it is opened: what is scored, even if the app still writes the original
    returned_sha = hashlib.sha256(returned.read_bytes()).hexdigest()
    returned_journals = _journals(returned)
    with (
        closing(connect(_copy(case, work / "before.db"))) as before,
        closing(connect(_copy(case, work / "scored.db"))) as scored,
        closing(connect(returned)) as after,
    ):
        run = pipeline.last_run(before)
        if run is None:
            raise SystemExit("examiner step: the scored run holds no completed audit")
        _this_rules(run)
        if testability.accepted_in(before, run):  # a later confirm there would move a verdict
            raise SystemExit(
                "examiner step: the scored run used an agent's proposal, which the plan has none of"
            )
        other = _same_case(before, after, reviewed.name)
        outside = _other_actions(before, after)
        reviewers = _reviewers(after, before)
        _enter_decisions(scored, after, reviewed.name)
        first_states = claim_states(before, run=run)
        drawn = examiner_sample([g.claim_id for g in mapped], _reviewable(first_states), size)
        sample = drawn.claims
        gold = [g for g in mapped if g.claim_id in set(sample)]
        # what the app showed as support found, before any review
        shown = {s.claim.id for s in first_states if s.label == AWAITING_EXPERT} & set(sample)
        first = [p for p in pipeline.predictions(before) if p.claim_id in set(sample)]

        now = datetime.now(UTC)
        again = redecide(scored, SCORER, lambda: now)
        missing = [c for c in sample if c in again.skipped]
        if missing:
            raise SystemExit(
                f"{reviewed.name}: the rules skip {', '.join(missing)}"
                f" ({again.skipped[missing[0]]})"
            )
        states = {s.claim.id: s for s in claim_states(scored)}
        final = [p for p in pipeline.predictions(scored) if p.claim_id in set(sample)]
        overridden = sorted(_overridden(before, after) & set(sample))
        undecided = [c for c in drawn.review if states[c].expert_decided == 0]
    got = {p.claim_id: p.verdict for p in final}
    wrong = {g.claim_id for g in gold if g.gold_verdict is not Verdict.SUPPORTED}
    accepted = sorted(c for c in shown & wrong if got[c] is Verdict.SUPPORTED)
    asked = [g for g in gold if g.claim_id in set(drawn.review)]
    return {
        "sample": sample,
        "to_review": drawn.review,
        "reviewed_sha256": returned_sha,
        "reviewed_journals_sha256": returned_journals,
        "reviewers": reviewers,
        "after_review": build_card(gold, final),
        "before_review": build_card(gold, first),
        "after_review_asked": build_card(asked, final),
        "before_review_asked": build_card(asked, first),
        # claims shown as support found whose key verdict is not Supported, and those of them
        # the review made Supported
        "wrong_support_accepted": rate(len(accepted), len(shown & wrong)) | {"claims": accepted},
        "never_reviewed": undecided,  # asked to review, and no item was decided
        "overridden": overridden,  # scored by the rules' verdict, not the override
        "other_tables_changed": other,
        "other_actions": outside,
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


def _ids(ids: list[str]) -> str:
    return ", ".join(ids) or "none"


def mark_lines(marks: list[dict[str, Any]], careless: list[dict[str, Any]]) -> list[str]:
    """The marks' table, and the careless reviewer under it."""
    lines = [
        "## Readiness marks (plan amendment 7; beside the bars, never one of them)",
        "",
        "Labeled items only: the claim search's parts and marks M4 to M6 are not scored here.",
        "",
        "| # | Mark | Pass if | Result | |",
        "| --- | --- | --- | --- | --- |",
    ]
    for m in marks:
        if m["mark"] == "M3":
            what, needs = (
                "right of the answerable claims",
                (
                    f"at least {CEILING_PERCENT}%, and its 95% lower end at least"
                    f" {CEILING_LOW_PERCENT}%"
                ),
            )
        else:
            what, needs = "claims wrongly decided", f"at most {MAX_WRONG}"
        lines.append(
            f"| {m['mark']} | {m['name']}: {what} | {needs} | {_r(m['result'])} |"
            f" {'pass' if m['pass'] else 'FAIL'} |"
        )
    lines.append("")
    for m in marks:
        if "wrong" in m:
            s, c = (m["wrong"][v.value] for v in (Verdict.SUPPORTED, Verdict.CONTRADICTED))
            lines.append(
                f"{m['mark']}, wrongly Supported: {_ids(s)}. Wrongly Contradicted: {_ids(c)}."
            )
    lines += [
        "",
        "M3 is a ceiling, never an accuracy: its reviewer knows the key. It says the right records"
        " were in front of an examiner, not that an examiner would choose them.",
        "",
        "A careless reviewer, no mark: the same reviewer with a share of its decisions wrong.",
        "",
        "| Decisions wrong | Seed | Decided recall | False Supported | False Contradicted |",
        "| --- | --- | --- | --- | --- |",
        *(
            f"| {c['rate']:.0%} | {c['seed']} | {_r(c['card']['decided_recall'])} |"
            f" {_r(c['card']['false_supported'])} | {_r(c['card']['false_contradicted'])} |"
            for c in careless
        ),
        "",
    ]
    return lines


def render_lines(accept_everything: dict[str, Any], examiner: dict[str, Any] | None) -> list[str]:
    accept = accept_everything
    lines = [
        "## After a review (plan amendment 2; reported, never a bar)",
        "",
        "### A. Accept everything: a reviewer who approves it all, not an accuracy",
        "",
        "A reviewer who accepts every labeled item, whatever it says, contradicting items included."
        " So this is not the most false Supported a reviewer could cause: one who accepts the"
        " support and dismisses the rest could cause more. The rules decide again; no"
        " check is re-run, so an identity link cannot change these verdicts. Proposed links in the"
        f" case: {accept['links_proposed']}.",
        "",
        *_table([("Every item accepted", accept["card"])]),
        "",
        "### B. A blind examiner on the fixed sample",
        "",
    ]
    if examiner is None:
        return [*lines, "Not scored: no reviewed case was given (--examiner-case).", ""]
    e = examiner
    actions = [f"{a} ({n})" for a, n in e["other_actions"].items()]
    named = (
        ("Claims to review with no item decided", e["never_reviewed"]),
        ("Claims the examiner overrode (scored by the rules' verdict)", e["overridden"]),
        ("Actions outside the plan", actions),
        ("Other tables changed, outside the plan's review actions", e["other_tables_changed"]),
    )
    return [
        *lines,
        f"{len(e['sample'])} claims in the amendment's hash order. {len(e['to_review'])} of them"
        " had an item to review and went to the examiner; the rest had none and keep the run's"
        " verdict."
        f" Reviewed case SHA-256 `{e['reviewed_sha256']}`"
        + "".join(f", its {s} file `{h}`" for s, h in e["reviewed_journals_sha256"].items())
        + "."
        f" Reviewed by: {', '.join(e['reviewers']) or 'nobody'}.",
        "",
        *_table(
            [
                ("After the examiner", e["after_review"]),
                ("Before any review", e["before_review"]),
                ("After, claims reviewed only", e["after_review_asked"]),
                ("Before, claims reviewed only", e["before_review_asked"]),
            ]
        ),
        "",
        'Wrong "support found" suggestions the review made Supported:'
        f" {_r(e['wrong_support_accepted'])}.",
        "",
        *(f"{label}: {', '.join(ids) or 'none'}." for label, ids in named),
        "",
    ]


def main(argv: list[str] | None = None) -> int:
    """Print the claims the examiner reviews, in order, from the run's results.zip."""
    from core import pipeline
    from core.db import connect
    from core.review.status import claim_states

    ap = argparse.ArgumentParser(description="The claims v6's blind examiner reviews.")
    ap.add_argument("results", type=Path, help="the results.zip pass 1 published")
    a = ap.parse_args(argv)
    with tempfile.TemporaryDirectory() as work:
        db = Path(work) / "case.db"
        with zipfile.ZipFile(a.results) as z:
            db.write_bytes(z.read("case.db"))
        with closing(connect(db)) as conn:
            run = pipeline.last_run(conn)
            if run is None:
                raise SystemExit("examiner step: the case holds no completed audit")
            states = claim_states(conn, run=run)
            drawn = examiner_sample([s.claim.id for s in states], _reviewable(states))
    print("\n".join(drawn.review))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
