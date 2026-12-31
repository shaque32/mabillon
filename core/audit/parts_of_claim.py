"""The parts of a claim's claim-search answer as rule 5 of core/audit/rules.py reads them
(core/contracts.ClaimPart), built by code from the case. No model.

A verdict re-run (core/review/redecide.py) gives the rules, for each claim the audit's claim
search (core/audit/claim_search.py) answered, the parts of that answer with:

- each search run again on the case as it stands, and every cited record hashed as stored;
- `problems`: why code refuses the answer now. The searches the model read are run again, and
  code's checks of the answer with them. A claim or a cited record that changed since is one too;
- `untied_people` and `zones_unknown`: whom and what the part still waits for
  (core/audit/part_people.py, core/audit/part_zones.py);
- what holds the one thing a "confirm" part waits for: the identity link an expert confirmed,
  or the log entry where an expert gave the phone's zone. Neither is ever set by a decision on
  the part;
- what experts decided on it, from the audit log.

A part's id hashes what the examiner saw (contracts.claim_part_id), so a decision never carries
over to a part that changed. The names the case gives an account are not in it: to confirm whose
an account is changes no record.

A re-run logs the parts it gave the rules (PARTS_ACTION), so `verify-bundle` decides
from exactly those, and builds them again when the bundle holds the records they were read from.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from typing import Any

from core import zones
from core.audit import claim_answer, claim_search, part_people, part_zones, zone_hold
from core.audit.claim_answer import AnswerCheck, CitedRecord, ClaimAnswer, Part, ToConfirm
from core.audit.record_search import RecordSearch, _ident_key, _line_number
from core.contracts import (
    Claim,
    ClaimPart,
    PartAction,
    PartConfirm,
    PartDecision,
    PartFinding,
    PartRecord,
    PartSearch,
    ProvenanceTier,
    ReviewerKind,
    SameEvent,
    VerdictDecision,
    canonical_json,
    claim_part_id,
    text_sha256,
)
from core.enrich.records import get_record

VERSION = "0.1.0"
OVERRULE_ACTION = "claim_search.overrule"
REOPEN_ACTION = "claim_search.reopen"
SAME_EVENT_ACTION = "claim_search.same_event"
PARTS_ACTION = "claim_search.parts"  # what a verdict re-run gave the rules
DECISIONS = frozenset(
    {claim_search.ACCEPT_ACTION, claim_search.REJECT_ACTION, OVERRULE_ACTION, REOPEN_ACTION}
)
CHANGED = "the claim or a record this part cites changed after the claim search read it"

ACTIONS = {
    claim_search.ACCEPT_ACTION: PartAction.ACCEPT,
    claim_search.REJECT_ACTION: PartAction.REJECT,
    OVERRULE_ACTION: PartAction.OVERRULE,
    REOPEN_ACTION: PartAction.REOPEN,
}


def versions() -> dict[str, str]:
    """The code the parts are built with: verify-bundle builds them again only on the same."""
    return {
        **claim_search.versions(),
        "parts_of_claim": VERSION,
        "part_people": part_people.VERSION,
        "part_zones": part_zones.VERSION,
        "zone_hold": zone_hold.HOLD_VERSION,
    }


# ---------------------------------------------------------------- what the log holds


@dataclass(frozen=True)
class Logged:
    """What the audit log holds of one claim's search and of the decisions on it."""

    answer: Mapping[str, Any] | None = None  # the claim's answer entry in the audit, if it ended
    rounds: tuple[Mapping[str, Any], ...] = ()
    decisions: tuple[tuple[PartDecision, Mapping[str, Any]], ...] = ()  # each with its entry
    same_event: tuple[SameEvent, ...] = ()

    @property
    def answered(self) -> bool:
        return self.answer is not None and bool(self.answer.get("parts"))

    def on(self, p: ClaimPart) -> list[tuple[PartDecision, Mapping[str, Any]]]:
        """The decisions on exactly this part, with their entries."""
        return [(d, e) for d, e in self.decisions if d.part_id == p.id]

    def about(self, p: ClaimPart) -> tuple[PartDecision, ...]:
        """Those, and the ones on an earlier version of the same words, which do not count: the
        rules' reasons say so."""
        return tuple(d for d, e in self.decisions if d.part_id == p.id or e.get("words") == p.words)


def logged(
    conn: sqlite3.Connection, run: Mapping[str, Any] | None, before: int | None = None
) -> dict[str, Logged]:
    """Claim id -> what the log holds of its search in the audit `run` took its evidence from.
    before: only the decisions logged before this entry count."""
    if not run or "run_id" not in run:
        return {}
    source = str(run.get("evidence_from_run", run["run_id"]))
    rounds: dict[str, list[Mapping[str, Any]]] = {}
    answers: dict[str, Mapping[str, Any]] = {}
    decided: dict[str, list[tuple[PartDecision, Mapping[str, Any]]]] = {}
    same: dict[str, list[SameEvent]] = {}
    for seq, at, actor, action, raw in conn.execute(
        "SELECT seq, at_utc, actor, action, payload_json FROM audit_log WHERE action LIKE"
        " 'claim_search.%' ORDER BY seq"
    ):
        p = json.loads(raw)
        cid = str(p.get("claim_id"))
        if action in claim_search.PROPOSALS:
            if p.get("run_id") != source:
                continue
            if action == claim_search.ROUND_ACTION:
                rounds.setdefault(cid, []).append(p)
            else:
                answers[cid] = p
        elif action == PARTS_ACTION or (before is not None and seq >= before):
            continue
        else:
            try:
                if action == SAME_EVENT_ACTION:
                    same.setdefault(cid, []).append(_same_event(actor, at, p))
                elif action in DECISIONS:
                    decided.setdefault(cid, []).append((_decision(actor, at, action, p), p))
            except (KeyError, ValueError):
                continue  # not a named expert's, or not whole: it decides nothing
    return {
        cid: Logged(
            answers.get(cid),
            tuple(rounds.get(cid, ())),
            tuple(decided.get(cid, ())),
            tuple(same.get(cid, ())),
        )
        for cid in {*rounds, *answers, *decided, *same}
    }


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _same_event(actor: str, at: str, p: Mapping[str, Any]) -> SameEvent:
    """A logged answer to rule 5's question. The contract refuses one by anybody but an expert."""
    return SameEvent(
        claim_id=str(p["claim_id"]),
        part_ids=tuple(p["part_ids"]),
        same=p["same"],
        reviewer=actor,
        reason=p.get("reason") or "",
        decided_at_utc=_dt(at),
    )


def _decision(actor: str, at: str, action: str, p: Mapping[str, Any]) -> PartDecision:
    """A logged decision. The contract refuses one by anybody but a named expert."""
    return PartDecision(
        part_id=str(p["part_id"]),
        reviewer_kind=ReviewerKind.EXPERT,
        reviewer=actor,
        action=ACTIONS[action],
        finding=PartFinding(p["says"]) if p.get("says") else None,
        reason=p.get("reason") or "",
        decided_at_utc=_dt(at),
    )


# ---------------------------------------------------------------- the parts


@dataclass
class Reader:
    """The case as the parts are read from it. Built once for a page or a verdict re-run."""

    conn: sqlite3.Connection
    search: RecordSearch = field(init=False)
    hold: zone_hold.ZoneHold = field(init=False)

    def __post_init__(self) -> None:
        self.search = RecordSearch(self.conn)
        self.hold = zone_hold.ZoneHold.build(self.conn)

    def parts(self, claim: Claim, log: Logged) -> tuple[ClaimPart, ...]:
        """The parts of the claim's answer as they stand now, with the decisions on them; ()
        when its search ended with no answer."""
        if not log.answered or log.answer is None:
            return ()
        answer = ClaimAnswer(parts=[Part.model_validate(p) for p in log.answer["parts"]])
        wrong = self._problems(claim, answer, log)
        out = []
        for n, p in enumerate(answer.parts):
            bare = self._part(claim, p)
            on = self._with_the_experts(p, log.on(bare))
            out.append(
                bare.model_copy(
                    update={
                        "problems": tuple(wrong.get(n, ())),
                        "untied_people": self._untied(on),
                        "zones_unknown": self._zones_unknown(claim.text, on),
                        "decisions": log.about(bare),
                    }
                )
            )
        return tuple(out)

    @staticmethod
    def _with_the_experts(p: Part, mine: Sequence[tuple[PartDecision, Mapping[str, Any]]]) -> Part:
        """The part with the record an expert who overruled it named: whom it is tied to and
        what clock it was read on are then asked of that record too."""
        last, entry = mine[-1] if mine else (None, {})
        rid = entry.get("on_record")
        if last is None or last.action is not PartAction.OVERRULE or not rid:
            return p
        return p.model_copy(update={"records": [*p.records, CitedRecord(id=str(rid))]})

    def _part(self, claim: Claim, p: Part) -> ClaimPart:
        records = tuple(
            # messages, calls and contacts are observed; a missing record is a problem already
            PartRecord(
                record_id=r.id,
                quote=r.quote,
                tier=ProvenanceTier.OBSERVED,
                sha256=self.record_sha256(r.id),
            )
            for r in p.records
        )
        searches = []
        for s in p.searches:
            try:
                f = self.search.run(s.search, s.filters)
            except ValueError:
                continue  # a problem already
            searches.append(
                PartSearch(
                    search=s.search,
                    filters=tuple(sorted((k, str(v)) for k, v in s.filters.items())),
                    found=f.total,
                    least=f.least,
                    record_ids=tuple(sorted(f.ids)),
                    can_carry=f.total > 0 or not f.absence_gaps,
                )
            )
        finding = PartFinding(p.finding)
        confirm = self._confirm(p) if p.confirm else None
        if (finding is PartFinding.CONFIRM) != (confirm is not None):
            finding, confirm = PartFinding.OPEN, None  # a problem already
        sha = text_sha256(claim.text)
        seen = (claim.id, sha, p.words, finding, records, tuple(searches), confirm)
        return ClaimPart(
            id=claim_part_id(*seen),
            claim_id=claim.id,
            claim_sha256=sha,
            words=p.words,
            finding=finding,
            records=records,
            searches=tuple(searches),
            confirm=confirm,
        )

    def record_sha256(self, rid: str) -> str:
        """The record as stored, without the names the case gives its accounts."""
        r, rec = self.search.row(rid), get_record(self.conn, rid)
        seen: list[Any] = [rid, rec.text if rec else None]
        if r is not None:
            seen += [r.device_id, r.app, str(r.ts), r.ts_raw, r.sides, r.direction, r.duration_s]
        return hashlib.sha256(canonical_json(seen).encode()).hexdigest()

    # ------------------------------------------------------------ why an answer does not stand

    def _problems(self, claim: Claim, answer: ClaimAnswer, log: Logged) -> dict[int, list[str]]:
        """The part's place in the answer -> why code refuses it now. What is wrong with the
        whole answer stands on its first part."""
        from core.audit.testability import row_sha256

        entry = log.answer or {}
        out: dict[int, list[str]] = {}
        sha = row_sha256(claim)
        for n, (raw, want) in enumerate(
            zip(entry["parts"], entry["part_sha256"], strict=True), start=1
        ):
            if (
                sha != entry["claim_sha256"]
                or claim_search.part_sha256(self.conn, claim.id, sha, n, raw) != want
            ):
                out[n - 1] = [CHANGED]
        check = AnswerCheck(self.conn, self.search)
        check.who.document = document = claim_search.document_words(self.conn, claim)
        printed = [document, self.search.overview()]
        for r in log.rounds:
            printed += [
                claim_search.run_search(
                    self.search, a["n"], a["search"], a["filters"], str(r["marker"])
                ).text
                for a in r["asked"]
            ]
        why = claim_search._refusals(check, claim.text, self._zones_given(answer), printed)
        if why:
            out.setdefault(0, []).extend(claim_search.loggable(why, claim.text, answer))
        return out

    def _zones_given(self, answer: ClaimAnswer) -> ClaimAnswer:
        """The answer as code reads it once an expert gave a phone the zone that a part waited
        for: the part is then shown, or refused, by its time in that zone."""
        parts = [
            p.model_copy(update={"finding": "shown", "confirm": None})
            if p.confirm and p.confirm.phone and self._zone_confirm(p.confirm).held_by
            else p
            for p in answer.parts
        ]
        return answer.model_copy(update={"parts": parts})

    # ------------------------------------------------------------ what a "confirm" part waits for

    def _confirm(self, p: Part) -> PartConfirm:
        c = p.confirm or ToConfirm(because="")
        return self._zone_confirm(c) if c.phone else self._account_confirm(p, c)

    def _zone_confirm(self, c: ToConfirm) -> PartConfirm:
        try:
            did = self.search._device(c.phone)
        except ValueError:
            did = None
        held = None
        if did and (zones.given_zones(self.conn).get(did) or ("",))[0] == c.zone:
            held = self._given_at.get(did)
        return PartConfirm(subject=did or str(c.phone), value=str(c.zone), held_by=held)

    @cached_property
    def _given_at(self) -> dict[str, str]:
        """Phone -> the log entry where an expert last gave its zone."""
        return {
            str(json.loads(raw).get("device_id")): f"audit log entry {seq}"
            for seq, raw in self.conn.execute(
                "SELECT seq, payload_json FROM audit_log WHERE action = ? ORDER BY seq",
                (zones.GIVEN_ACTION,),
            )
        }

    def _account_confirm(self, p: Part, c: ToConfirm) -> PartConfirm:
        """The account and the person, as the case holds them. Where the case has no such person
        yet, or the records leave open which account is meant, the words stand as they are and
        nothing holds them: the part keeps waiting."""
        found = self._accounts_meant(p, str(c.account))
        people = {pid for _, pid, _ in part_people.named(self.conn, str(c.person)) if pid}
        pid = next(iter(people)) if len(people) == 1 else None
        held = [self._link(a, pid) for a in found] if pid else []
        return PartConfirm(
            subject=found[0] if found else str(c.account),
            value=pid or str(c.person),
            held_by=", ".join(dict.fromkeys(x for x in held if x)) if held and all(held) else None,
        )

    def _accounts_meant(self, p: Part, account: str) -> list[str]:
        """The accounts on the records a part rests on that a printed account stands for: one
        number or handle, which the phone and an app may each hold; [] when it could be two."""
        said, digits = f" {claim_answer._words(account)} ", re.sub(r"\D", "", account)[-10:]
        known = self.search.names.account_names
        on = sorted(a for a in self._sides(p) if a in known)

        def written(a: str) -> bool:
            if len(digits) >= 7 and self.search.holds_number(a, digits):
                return True
            own = claim_answer._words(known[a].identifier)
            return bool(own) and f" {own} " in said

        def named(a: str) -> bool:
            names = {claim_answer._words(n) for n in self.search.shown_as(a)}
            return any(f" {n} " in said for n in names if n)

        found = [a for a in on if written(a)] or [a for a in on if named(a)]
        same = {
            re.sub(r"\D", "", known[a].identifier)[-10:] if len(digits) >= 7
            else _ident_key(known[a].identifier)
            for a in found
        }  # fmt: skip
        return found if len(same) == 1 else []

    def _link(self, aid: str, pid: str) -> str | None:
        """The confirmed identity link that ties an account to a person: its own, or one on the
        same phone line written another way (RecordSearch.tied)."""
        if pid not in self.search.tied(aid)[0]:
            return None
        known = self.search.names.account_names
        mine = known[aid]
        line = _line_number(mine.app, mine.identifier)
        for lid, other in self.conn.execute(
            "SELECT id, account_id FROM identity_links WHERE person_id = ? AND status ="
            " 'confirmed' ORDER BY id",
            (pid,),
        ):
            x = known.get(other)
            if x and (x.key == mine.key or (line and _line_number(x.app, x.identifier) == line)):
                return str(lid)
        return None

    # ------------------------------------------------------------ whom and what a part waits for

    def _rows(self, p: Part) -> list[Any]:
        """Every message and call a part rests on: those it cites and those its searches found."""
        ids = [r.id for r in p.records]
        for s in p.searches:
            try:
                ids += sorted(self.search.run(s.search, s.filters).ids)
            except ValueError:
                continue  # a problem already
        return [r for i in dict.fromkeys(ids) if (r := self.search.row(i)) is not None]

    def _saved(self, p: Part) -> list[tuple[str, str]]:
        """The phone and the number of each contact a part cites."""
        return [
            (did, ident)
            for r in p.records
            for did, ident in self.conn.execute(
                "SELECT device_id, identifier FROM contacts WHERE id = ?", (r.id,)
            )
        ]

    def _sides(self, p: Part) -> set[str]:
        """The accounts on the records a part rests on: who sent and got them, who is in their
        chats, and the number a contact saves."""
        rows = self._rows(p)
        sides = {a for r in rows for a in (r.sides[0], *r.sides[1]) if a}
        sides |= {a for g in {r.group for r in rows if r.group} for a in self.search._chat_sides(g)}
        saved = {_ident_key(ident) for _, ident in self._saved(p)}
        sides |= {
            a
            for a, acc in self.search.names.account_names.items()
            if saved and _ident_key(acc.identifier) in saved
        }
        return sides

    def _untied(self, p: Part) -> tuple[str, ...]:
        """The people and roles the part names that nothing an expert recorded ties to a record
        it rests on (core/audit/part_people.py)."""
        sides = self._sides(p)
        phones = {r.device_id for r in self._rows(p)} | {did for did, _ in self._saved(p)}
        tied = {pid for a in sides for pid in self.search.tied(a)[0]}
        tied |= {pid for pid, own in self.search.names.users.items() if phones & set(own)}
        return part_people.untied_people(self.conn, p.words, tied, sides)

    def _zones_unknown(self, claim: str, p: Part) -> tuple[str, ...]:
        """core/audit/part_zones.py, given what the part rests on: every record it cites or its
        searches found, and each phone a search with a first or a last day looked on, with those
        two moments."""
        looked = []
        for s in p.searches:
            if not (s.filters.get("after") or s.filters.get("before")):
                continue
            try:
                on = self.search._device(s.filters.get("phone"))
                looked += [
                    (d, self._moment(s, "after", d), self._moment(s, "before", d))
                    for d in ([on] if on else self.search._zones)
                ]
            except ValueError:
                continue  # a problem already
        records = [(r.device_id, r.ts) for r in self._rows(p) if r.ts]
        return part_zones.zones_unknown(self.hold, claim, p.words, records, looked)

    def _moment(self, s: claim_answer.SearchUsed, end: str, did: str) -> datetime | None:
        v = s.filters.get(end)
        return self.search._when(str(v), self.search.zone(did), end == "before") if v else None


# ---------------------------------------------------------------- the entry a re-run logs


def entry(run_id: str, claim_id: str, parts: Iterable[ClaimPart]) -> dict[str, Any]:
    """The PARTS_ACTION entry: the parts a re-run gave the rules, without the decisions, which
    have entries of their own."""
    return {
        "run_id": run_id,
        "claim_id": claim_id,
        "versions": versions(),
        "parts": [p.model_dump(mode="json", exclude={"decisions"}) for p in parts],
    }


def standing(
    conn: sqlite3.Connection, run: Mapping[str, Any]
) -> tuple[dict[str, int], frozenset[str]]:
    """What the claim list says of the claim search, from the log alone, since to build the parts
    of every claim runs every search again: how many parts of each claim no decision names, and
    the claims whose verdict the decisions may change once the rules read them: the last one after
    the run does ("moves_verdict"), or a new audit asked the search again and kept decisions that
    settle the claim, which only a verdict re-run gives the rules."""
    if not run.get("started_at_utc"):  # no audit yet
        return {}, frozenset()
    waiting: dict[str, int] = {}
    moved: dict[str, bool] = {}
    for cid, log in logged(conn, run).items():
        last = {str(e["part_sha256"]): d.action for d, e in log.decisions}
        ends = {str(e["part_sha256"]): _found(d, e) for d, e in log.decisions}
        shas = log.answer["part_sha256"] if log.answer else ()
        waiting[cid] = sum(last.get(s, PartAction.REOPEN) is PartAction.REOPEN for s in shas)
        if run.get("evidence_from_run", run.get("run_id")) == run.get("run_id"):
            moved[cid] = _settled([ends.get(s) for s in shas])
    for action, raw in conn.execute(
        "SELECT action, payload_json FROM audit_log WHERE action LIKE 'claim_search.%'"
        " AND at_utc > ? ORDER BY seq",
        (run["started_at_utc"],),
    ):
        if action in DECISIONS or action == SAME_EVENT_ACTION:
            p = json.loads(raw)
            moved[str(p.get("claim_id"))] = bool(p.get("moves_verdict"))
    return waiting, frozenset(c for c, yes in moved.items() if yes)


def _found(d: PartDecision, entry: Mapping[str, Any]) -> str | None:
    """What a decision says the records do to a part, if it settles that."""
    if d.action is PartAction.ACCEPT:
        return entry.get("finding")
    return entry.get("says") if d.action is PartAction.OVERRULE else None


def _settled(found: Sequence[str | None]) -> bool:
    """Whether what stands on every part of a claim may give it a verdict (rule 5)."""
    shown = {PartFinding.SHOWN, PartFinding.CONFIRM}
    return PartFinding.DIFFERS in found or bool(found) and all(f in shown for f in found)


def given(conn: sqlite3.Connection, run_id: str) -> dict[str, tuple[ClaimPart, ...]]:
    """Claim id -> the parts a verdict re-run gave the rules, with the decisions as they stood
    then: what a verdict that cites parts rests on, for the report and the claim page."""
    entries = [
        (seq, p)
        for seq, raw in conn.execute(
            "SELECT seq, payload_json FROM audit_log WHERE action = ? ORDER BY seq",
            (PARTS_ACTION,),
        )
        if (p := json.loads(raw)).get("run_id") == run_id
    ]
    if not entries:
        return {}
    logs = logged(conn, {"run_id": run_id}, before=entries[0][0])
    return {
        str(p["claim_id"]): from_entry(p, logs.get(p["claim_id"], Logged())) for _, p in entries
    }


def named_record(
    conn: sqlite3.Connection, decision: VerdictDecision, ruled: PartDecision | None
) -> str | None:
    """The record an expert named under their own finding on a part, for the report. The rules rest
    such a part on the expert's word and are not given it."""
    if ruled is None or ruled.action is not PartAction.OVERRULE:
        return None
    log = logged(conn, {"run_id": decision.pipeline_run_id}).get(decision.claim_id, Logged())
    rid = next((x.get("on_record") for d, x in log.decisions if d == ruled), None)
    return str(rid) if rid else None


def tally(conn: sqlite3.Connection, run_id: str) -> dict[str, int]:
    """How many claims have their parts in the re-run `run_id`, and how the decisions stand on
    those parts now, by the last on each: what a bundle of the run ships whether anybody decided
    it or not (core/bundle/export.py). `other_decisions`: decision entries on parts the re-run
    did not read, which no verdict rests on. Empty when the log holds neither."""
    parts = {
        str(x["id"]): str(p.get("claim_id"))
        for (raw,) in conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (PARTS_ACTION,)
        )
        if (p := json.loads(raw)).get("run_id") == run_id
        for x in p["parts"]
    }
    last: dict[str, PartAction] = {}
    other = 0
    for log in logged(conn, {"run_id": run_id}).values():
        for d, _entry in log.decisions:
            if d.part_id in parts:
                last[d.part_id] = d.action
            else:
                other += 1
    if not parts and not other:
        return {}
    n = Counter(last.values())
    done = n[PartAction.ACCEPT] + n[PartAction.REJECT] + n[PartAction.OVERRULE]
    return {
        "claims": len(set(parts.values())),
        "accepted": n[PartAction.ACCEPT],
        "rejected": n[PartAction.REJECT],
        "own_finding": n[PartAction.OVERRULE],
        "not_decided": len(parts) - done,
        "other_decisions": other,
    }


def from_entry(p: Mapping[str, Any], log: Logged) -> tuple[ClaimPart, ...]:
    """The parts of a PARTS_ACTION entry with the decisions the log holds on them, as a re-run
    gave them to the rules. The contract refuses a part whose id is not the hash of what it says."""
    read = (ClaimPart.model_validate(raw) for raw in p["parts"])
    return tuple(x.model_copy(update={"decisions": log.about(x)}) for x in read)
