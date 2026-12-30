"""What the claim page's card reads of a claim search (core/audit/claim_search.py): the parts it
proposed, what an examiner decided on each, every search it asked and what the files hold.

An examiner's Accept or Reject on a part (decide_claim_part in core/review/actions.py) is logged
against a hash of the part and the records it cites, so it does not carry over to a changed
answer, and it does not change the verdict.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from core.audit import claim_answer
from core.audit.claim_search import (
    ACCEPT_ACTION,
    ANSWER_ACTION,
    AROUND,
    PURPOSE,
    REJECT_ACTION,
    ROUND_ACTION,
    part_sha256,
)
from core.audit.record_search import FILTERS, PAGE


@dataclass(frozen=True)
class Decided:
    accepted: bool
    actor: str
    at_utc: str
    reason: str


@dataclass(frozen=True)
class ShownPart:
    n: int
    sha256: str
    part: claim_answer.Part
    current: bool  # the claim and the cited records are as they were when code checked the part
    decided: Decided | None  # an expert's latest decision on exactly this part


@dataclass(frozen=True)
class Shown:
    """The end of one claim's search, as the claim page's card shows it."""

    claim_id: str
    run_id: str
    model: str  # the model that proposed it
    outcome: str
    parts: tuple[ShownPart, ...]
    searches: tuple[Mapping[str, Any], ...]  # every search asked, from the round entries
    files: tuple[tuple[str, str], ...]  # (source id, what its file can and cannot hold)

    @property
    def undecided(self) -> int:
        return sum(p.current and p.decided is None for p in self.parts)


def _entries(conn: sqlite3.Connection, action: str, claim_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (action,)
    )
    return [p for (raw,) in rows if (p := json.loads(raw)).get("claim_id") == claim_id]


def decisions(conn: sqlite3.Connection, claim_id: str) -> dict[str, Decided]:
    """Part hash -> an expert's latest decision on it."""
    out: dict[str, Decided] = {}
    for at, actor, action, raw in conn.execute(
        "SELECT at_utc, actor, action, payload_json FROM audit_log WHERE action IN (?, ?)"
        " ORDER BY seq",
        (ACCEPT_ACTION, REJECT_ACTION),
    ):
        p = json.loads(raw)
        if p.get("claim_id") == claim_id and actor.startswith("expert:"):
            out[str(p.get("part_sha256"))] = Decided(
                action == ACCEPT_ACTION, actor, at, str(p.get("reason") or "")
            )
    return out


def shown(conn: sqlite3.Connection, run: Mapping[str, Any] | None, claim_id: str) -> Shown | None:
    """What the search in the audit `run` shows (a verdict re-run: the audit it took its evidence
    from) proposed for a claim; None when that audit did not search it."""
    from core.audit.testability import claim_sha256

    if not run or "run_id" not in run:
        return None
    source = str(run.get("evidence_from_run", run["run_id"]))
    ended = [p for p in _entries(conn, ANSWER_ACTION, claim_id) if p.get("run_id") == source]
    rounds = [p for p in _entries(conn, ROUND_ACTION, claim_id) if p.get("run_id") == source]
    if not ended and not rounds:
        return None
    stopped = {"outcome": "unfinished", "parts": [], "part_sha256": [], "claim_sha256": ""}
    last = ended[-1] if ended else stopped
    sha = claim_sha256(conn, claim_id)
    made = decisions(conn, claim_id)
    parts = []
    for n, (p, want) in enumerate(zip(last["parts"], last["part_sha256"], strict=True), 1):
        same = sha == last["claim_sha256"] and part_sha256(conn, claim_id, sha, n, p) == want
        parts.append(ShownPart(n, want, claim_answer.Part.model_validate(p), same, made.get(want)))
    model = conn.execute(
        "SELECT model_name FROM model_runs WHERE pipeline_run_id = ? AND purpose = ?",
        (source, PURPOSE),
    ).fetchone()
    return Shown(
        claim_id,
        source,
        model[0] if model else "",
        last["outcome"],
        tuple(parts),
        tuple(a for p in rounds for a in p.get("asked", ())),
        files_searched(conn),
    )


def files_searched(conn: sqlite3.Connection) -> tuple[tuple[str, str], ...]:
    """Each phone's file and how much of the phone it can hold, so an empty search is read
    against it."""
    out = []
    for sid, fidelity, payload in conn.execute(
        "SELECT s.id, s.fidelity, c.payload_json FROM sources s"
        " LEFT JOIN source_coverage c ON c.source_id = s.id"
        " WHERE s.id IN (SELECT source_id FROM devices) ORDER BY s.id"
    ):
        said = {
            "full_extraction": "a full extraction of the apps it parsed. Other apps on the phone"
            " are not in it",
            "curated_report": "a report whose maker chose what it holds, so records may be missing"
            " from it",
        }.get(fidelity, "how much of the phone it holds is not known")
        whole = json.loads(payload).get("apps_read_in_full") if payload else None
        if whole is not None:
            said += f". Apps read in full: {', '.join(sorted(whole)) or 'none'}"
        out.append((str(sid), said))
    return tuple(out)


def search_words(asked: Mapping[str, Any], cite: Callable[[str], str] = str) -> str:
    """A search in plain words, with what it found: "messages with ORLOV, after 2026-03-05: 12
    found". What the model asked for goes through `cite`; the rest, and the count, is code's."""
    f = {k: str(v) for k, v in dict(asked.get("filters") or {}).items() if str(v)}
    page = f.pop("page", "1")
    kind = str(asked.get("search"))
    if kind == AROUND:
        return f"the messages around {cite(f.get('record', ''))}"
    if kind not in FILTERS:
        return "a search that code did not run"
    said = []
    order = list(FILTERS[kind])
    for k, v in sorted(f.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99):
        if k in ("files", "newest"):
            said.append({"files": "with files", "newest": "newest first"}[k])
        elif k not in order:  # its name is the model's own words as well
            said.append(f"a filter this search does not have, {cite(f'{k} {v}')}")
        else:
            said.append(f"{ {'text': 'the words'}.get(k, k.replace('_', ' ')) } {cite(v)}".strip())
    out = f"{kind}: {', '.join(said) or 'all'}"
    if asked.get("ok") is False:
        return f"{out}: code could not run it"
    total = asked.get("total", asked.get("found"))
    out += f": {total} found"
    if isinstance(total, int) and total > PAGE and "ok" in asked:
        out += f", page {cite(page)} of {-(-total // PAGE)} read"
    return out
