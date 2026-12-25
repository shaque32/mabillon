"""An expert's word on a named near miss (rule 1c, rules 0.9.0, Arsh, 2026-12-24).

Two checks can name a near miss: `nearest_record` (core/audit/checks/nearest.py), one record that
says nearly what the claim says, and `claim_weekday` (core/audit/checks/claim_date.py), a date
the claim writes with the wrong day of the week. Neither decides anything. The claim page shows
each one and asks the expert whether the claim is about it and wrong about it. Only a yes makes
the claim contradicted, from the next verdict run on.

An answer is an audit log entry, `near_miss.confirm` or `near_miss.leave_open`, by an expert. It
holds a hash of exactly what the page showed: the check's result and the claim's text. If a
later audit finds something else, or the claim is edited, the answer no longer counts and the
page asks again. The latest answer is the one in force, so "leave open" takes a yes back.

The audit, a verdict re-run and verify-bundle all read `confirmed`, so they give the rules the
same ids. Counsel's and the AI reviewer's answers never count, and neither can be recorded.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from core.audit import rules
from core.audit.assumptions import CLAIM_ONLY_TEMPLATES
from core.audit.checks.claim_date import wrong_weekday
from core.audit.testability import check_sha256
from core.contracts import Assumption, CheckOutcome, CheckResult, Claim, canonical_json

CONFIRM_ACTION = "near_miss.confirm"
OPEN_ACTION = "near_miss.leave_open"


@dataclass(frozen=True)
class Answer:
    """An expert's latest answer on one near miss, as it stands now."""

    confirmed: bool
    by: str  # "expert:<name>"
    reason: str


@dataclass(frozen=True)
class NearMiss:
    """One near miss as the claim page shows it."""

    check: CheckResult
    assumption: Assumption
    seen: str  # this result and the claim's text, hashed (`seen_sha256`)
    answer: Answer | None

    @property
    def is_date(self) -> bool:
        """The claim's own date, by the calendar; otherwise a record."""
        return self.assumption.template_id in CLAIM_ONLY_TEMPLATES


def named(assumptions: Iterable[Assumption], checks: Iterable[CheckResult]) -> list[CheckResult]:
    """The near misses among a claim's checks that an expert may confirm: on a core assumption,
    and naming what differs. A date the calendar check could not read, or one whose weekday is
    right, names nothing."""
    core = {a.id: a for a in assumptions if a.is_core}
    out = []
    for c in checks:
        a = core.get(c.assumption_id)
        if (
            a is None
            or c.check_name not in rules._NEAR_MISS
            or c.outcome is not CheckOutcome.INCONCLUSIVE
        ):
            continue
        w = a.params.window
        if c.record_ids or (
            a.template_id in CLAIM_ONLY_TEMPLATES and w is not None and wrong_weekday(w.raw)
        ):
            out.append(c)
    return sorted(out, key=lambda c: c.id)


def claim_sha256(conn: sqlite3.Connection, claim_id: str) -> str:
    """The claim as the page words it, hashed. Not its status: taking a claim out and putting it
    back changes nothing an expert answered about."""
    row = conn.execute(
        "SELECT id, paragraph_id, text, claim_type FROM claims WHERE id = ?", (claim_id,)
    ).fetchone()
    return _claim_sha(list(row) if row else None)


def row_sha256(claim: Claim) -> str:
    """claim_sha256 of a claim as given, not as stored, for verify-bundle."""
    return _claim_sha([claim.id, claim.paragraph_id, claim.text, claim.claim_type.value])


def _claim_sha(row: list[object] | None) -> str:
    return hashlib.sha256(json.dumps(row).encode("utf-8")).hexdigest()


def seen_sha256(claim_sha: str, check: CheckResult) -> str:
    """What the page showed, hashed: the check's result and the claim's text."""
    shown = {"check": check_sha256(check), "claim": claim_sha}
    return hashlib.sha256(canonical_json(shown).encode("utf-8")).hexdigest()


def answers(
    conn: sqlite3.Connection,
    claim_id: str,
    claim_sha: str,
    checks: Iterable[CheckResult],
    before: int | None = None,
) -> dict[str, Answer]:
    """Check id -> the expert's latest answer on that exact result, for the claim as it reads.
    With before, only log entries before that seq count: what was in force at a run."""
    now = {c.id: seen_sha256(claim_sha, c) for c in checks}
    out: dict[str, Answer] = {}
    for actor, action, payload_json in conn.execute(
        "SELECT actor, action, payload_json FROM audit_log WHERE action IN (?, ?) AND seq < ?"
        " ORDER BY seq",
        (CONFIRM_ACTION, OPEN_ACTION, before if before is not None else 2**62),
    ):
        p = json.loads(payload_json)
        cid = str(p.get("check_id"))
        if (
            actor.startswith("expert:")
            and p.get("claim_id") == claim_id
            and cid in now
            and p.get("seen_sha256") == now[cid]
        ):
            out[cid] = Answer(action == CONFIRM_ACTION, actor, str(p.get("reason", "")))
    return out


def confirmed(
    conn: sqlite3.Connection,
    claim_id: str,
    assumptions: Iterable[Assumption],
    checks: Iterable[CheckResult],
    claim_sha: str | None = None,
    before: int | None = None,
) -> frozenset[str]:
    """rules.decide_verdict's confirmed_near for one claim: the near misses an expert said the
    claim is about and wrong about. claim_sha: the claim as the run read it (`row_sha256`; the
    stored one when not given)."""
    found = named(assumptions, checks)
    if not found:
        return frozenset()
    sha = claim_sha if claim_sha is not None else claim_sha256(conn, claim_id)
    got = answers(conn, claim_id, sha, found, before)
    return frozenset(cid for cid, a in got.items() if a.confirmed)


def shown(
    conn: sqlite3.Connection,
    claim_id: str,
    assumptions: Iterable[Assumption],
    checks: Iterable[CheckResult],
) -> list[NearMiss]:
    """The claim's near misses with the expert's answer on each, for the page and the report."""
    by_id = {a.id: a for a in assumptions}
    found = named(by_id.values(), checks)
    if not found:
        return []
    sha = claim_sha256(conn, claim_id)
    got = answers(conn, claim_id, sha, found)
    return [NearMiss(c, by_id[c.assumption_id], seen_sha256(sha, c), got.get(c.id)) for c in found]


def groups(found: Iterable[NearMiss]) -> list[list[NearMiss]]:
    """The near misses that name one thing the same way: a message quoted by two of the claim's
    assumptions is shown, and answered, once."""
    out: dict[tuple[tuple[str, ...], str], list[NearMiss]] = {}
    for n in found:
        out.setdefault((n.check.record_ids, n.check.detail), []).append(n)
    return list(out.values())


def group_seen(group: Iterable[NearMiss]) -> str:
    """What the page showed for one of `groups`, hashed: what its form carries."""
    return hashlib.sha256(canonical_json([n.seen for n in group]).encode("utf-8")).hexdigest()


def answered_after(conn: sqlite3.Connection, run: Mapping[str, object] | None) -> frozenset[str]:
    """The claims an answer after the run may change: a confirm, or a "leave open" that takes
    one back."""
    if not run:
        return frozenset()
    standing: dict[tuple[str, str, str], bool] = {}
    out: set[str] = set()
    for action, at, payload_json in conn.execute(
        "SELECT action, at_utc, payload_json FROM audit_log WHERE action IN (?, ?) ORDER BY seq",
        (CONFIRM_ACTION, OPEN_ACTION),
    ):
        p = json.loads(payload_json)
        key = (str(p.get("claim_id")), str(p.get("check_id")), str(p.get("seen_sha256")))
        yes = action == CONFIRM_ACTION
        if yes != standing.get(key, False) and at > str(run["started_at_utc"]):
            out.add(key[0])
        standing[key] = yes
    return frozenset(out)


def record_texts(conn: sqlite3.Connection, checks: Iterable[CheckResult]) -> list[str]:
    """The messages the near misses quote from: their words are the record's, cited, wherever a
    check's result is printed."""
    ids = [r for c in checks if c.check_name in rules._NEAR_MISS for r in c.record_ids]
    return [
        text
        for rid in ids
        for (text,) in conn.execute("SELECT body FROM messages WHERE id = ?", (rid,))
        if text
    ]
