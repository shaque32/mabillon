"""What the claim page's card reads of a claim search (core/audit/claim_search.py): the parts it
proposed as they stand now (core/audit/parts_of_claim.py), what an expert decided on each, every
search it asked and what the files hold.

An expert's decision on a part (decide_claim_part in core/review/actions.py) is logged against the
hash of the part as the card showed it: its words and finding, the records it cites and what its
searches return. It does not carry over to a part that changed. Rule 5 of core/audit/rules.py
reads it at the next verdict re-run.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from core.audit import claim_answer, parts_of_claim, rules
from core.audit.claim_search import AROUND, PURPOSE
from core.audit.record_search import FILTERS, PAGE
from core.contracts import Claim, ClaimPart, PartDecision, SameEvent, VerdictDecision


@dataclass(frozen=True)
class ShownPart:
    n: int
    sha256: str  # claim_search.part_sha256 of the part as the search logged it
    part: claim_answer.Part
    read: ClaimPart  # as the rules read it now
    decided: PartDecision | None  # the decision that stands on exactly this part

    @property
    def outdated(self) -> bool:
        """Whether the part was decided, and what it rests on or waits for changed since: that
        decision no longer counts, and none was made on the part as it is now."""
        return self.decided is None and rules._ruling(self.read)[1] > 0


# What rules.py says when only the link between the parts' records is missing (rule 5a, 5b). The
# card asks its one question then, and at no other time (tests/test_parts_of_claim.py pins both).
_ASKS = (
    "They are linked when a part cites both, or when an expert says that they are about the same "
    "event.",
    "It counts once an expert says that they are about the same event",
)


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
    stopped: tuple[str, ...] = ()  # why the answer no longer counts
    same_event: SameEvent | None = None  # the expert's last answer about exactly these parts
    would_be: VerdictDecision | None = None  # what a verdict re-run would give the claim now

    @property
    def undecided(self) -> int:
        return 0 if self.stopped else sum(p.decided is None for p in self.parts)

    @property
    def asks_same_event(self) -> bool:
        """Whether an answer to "Are these records about the same event?" is what the rules wait
        for, or was given and may be changed."""
        said = " ".join(self.would_be.reasons) if self.would_be else ""
        return not self.stopped and (self.same_event is not None or any(x in said for x in _ASKS))


def shown(conn: sqlite3.Connection, run: dict[str, Any] | None, claim_id: str) -> Shown | None:
    """What the search in the audit `run` shows (a verdict re-run: the audit it took its evidence
    from) proposed for a claim; None when that audit did not search it."""
    from core import pipeline
    from core.review import redecide

    log = parts_of_claim.logged(conn, run).get(claim_id)
    if not run or log is None or not (log.rounds or log.answer):
        return None
    source = str(run.get("evidence_from_run", run["run_id"]))
    entry = log.answer or {"outcome": "unfinished", "parts": [], "part_sha256": []}
    claim: Claim | None = next(
        (c for c in pipeline.load_claims(conn, include_removed=True) if c.id == claim_id), None
    )
    read = parts_of_claim.Reader(conn).parts(claim, log) if claim and log.answered else ()
    ids = sorted(p.id for p in read)
    same = next((s for s in reversed(log.same_event) if sorted(s.part_ids) == ids), None)
    model = conn.execute(
        "SELECT model_name FROM model_runs WHERE pipeline_run_id = ? AND purpose = ?",
        (source, PURPOSE),
    ).fetchone()
    return Shown(
        claim_id,
        source,
        model[0] if model else "",
        entry["outcome"],
        tuple(
            ShownPart(n, sha, claim_answer.Part.model_validate(p), x, rules._ruling(x)[0])
            for n, (p, sha, x) in enumerate(
                zip(entry["parts"], entry["part_sha256"], read, strict=True), start=1
            )
        ),
        tuple(a for p in log.rounds for a in p.get("asked", ())),
        files_searched(conn),
        tuple(dict.fromkeys(why for p in read for why in p.problems)),
        same,
        redecide.preview(conn, run, claim, read, log.same_event) if claim and read else None,
    )


def moves_verdict(
    conn: sqlite3.Connection,
    run: dict[str, Any],
    claim_id: str,
    decision: tuple[PartDecision, Mapping[str, Any]] | None = None,
    same_event: SameEvent | None = None,
) -> bool:
    """Whether the verdict on screen would be another one with this decision too, or would rest on
    other parts or another reason where it rests on parts: it cites them and prints who decided
    them. False while an expert's override stands on it: that has the last word until they re-run
    the verdicts."""
    from core import pipeline
    from core.review import redecide

    claim = next(c for c in pipeline.load_claims(conn, include_removed=True) if c.id == claim_id)
    log = parts_of_claim.logged(conn, run)[claim_id]
    log = replace(
        log,
        decisions=(*log.decisions, decision) if decision else log.decisions,
        same_event=(*log.same_event, same_event) if same_event else log.same_event,
    )
    read = parts_of_claim.Reader(conn).parts(claim, log)
    now = redecide.preview(conn, run, claim, read, log.same_event)
    was = pipeline.load_verdict(conn, claim_id, run["run_id"])
    if now is None or was is None or was.override_note is not None:
        return False
    if (now.verdict, now.supported_basis) != (was.verdict, was.supported_basis):
        return True
    return bool(was.cited_part_ids) and (
        (now.cited_part_ids, now.reasons) != (was.cited_part_ids, was.reasons)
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
