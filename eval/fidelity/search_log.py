"""What the claim search answered of each claim, part by part, and what an examiner decided on
each part: read from the audit log's own entries, never off a page.

Part of the citation tracer; imports nothing from core/ or ui/ on purpose. The search copies a
claim into parts and says of each what the records show; its answer decides nothing. An examiner
accepts a part, rejects it or gives a finding of their own, and the verdict rules read that.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

ACTIONS = {
    "claim_search.accept": "accept",
    "claim_search.reject": "reject",
    "claim_search.overrule": "own",
    "claim_search.reopen": "back",
}
_IN_QUOTES = re.compile(r"[\"“]([^\"“”]+)[\"”]")
type Entry = tuple[int, str, str, str, str, str]


def asked_for(x: Mapping) -> str:
    """A search as a verdict's reason names it: what it searched, and by what filters."""
    by = ", ".join(f"{k} {v}" for k, v in (x.get("filters") or {}).items())
    return f"{x.get('search')} ({by or 'no filter'})"


@dataclass(frozen=True)
class Decision:
    seq: int
    at: str
    by: str  # "expert:Dana Reyes"
    did: str  # accept, reject, own, back
    part: str  # the id of the part it is on
    sha: str  # the hash of the part as the search gave it
    says: str  # an examiner's own finding
    reason: str
    record: str  # the record their own finding rests on
    finding: str  # what the search had found
    moves: bool  # the log says that it gives the claim another verdict


@dataclass(frozen=True)
class Same:
    """An answer to "Are these records about the same event?"."""

    seq: int
    by: str
    parts: tuple[str, ...]
    yes: bool
    reason: str


@dataclass(eq=False)
class Part:
    n: int
    words: str
    finding: str  # shown, differs, open, confirm
    why: str
    confirm: dict | None
    records: list[tuple[str, str]]  # id, the words quoted from it
    searches: list[dict]
    sha: str = ""
    ids: set[str] = field(default_factory=set)  # what a decision on exactly this part names
    said: list[Decision] = field(default_factory=list)
    # one was made before the case came to hold, or lost, the person the part waits for
    outdated: bool = False
    was: set[str] = field(default_factory=set)  # its ids before that, which no form names now

    @property
    def stands(self) -> Decision | None:
        """The examiner's last word on it, unless they took it back."""
        last = self.said[-1] if self.said else None
        return last if last is not None and last.did != "back" else None

    @property
    def found(self) -> str:
        """What the records do to it by the word that stands on it; "" while nobody decided."""
        d = self.stands
        if d is None or d.did == "reject":
            return ""
        return d.says if d.did == "own" else self.finding


@dataclass(eq=False)
class Search:
    """One claim's search in the audit on screen."""

    claim: str
    outcome: str = "unfinished"
    asked: list[dict] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)
    same: list[Same] = field(default_factory=list)
    refused: bool = False  # an entry of the log says that code no longer takes its answer
    checks: dict[str, str] = field(default_factory=dict)  # the versions that took its answer
    unread: bool = False  # the verdict was reached before a decision that may change it

    @property
    def waiting(self) -> int:
        """The parts no examiner has decided."""
        return sum(p.stands is None for p in self.parts)

    @property
    def cited(self) -> list[str]:
        return list(dict.fromkeys(i for p in self.parts for i, _ in p.records))


@dataclass(frozen=True)
class Given:
    """A part as the verdict rules were given it when they decided a claim."""

    id: str
    part: Part
    held: str  # what confirms, by the case, the thing it waited for


def _part(n: int, p: dict, sha: str = "") -> Part:
    return Part(
        n,
        p["words"],
        p["finding"],
        p.get("why") or "",
        p.get("confirm"),
        [(r["id"], r.get("quote") or "") for r in p.get("records") or ()],
        list(p.get("searches") or ()),
        sha,
    )


class SearchLog:
    def __init__(self, c: sqlite3.Connection, log: list[Entry], run: tuple | None) -> None:
        self.claims: dict[str, Search] = {}
        self.given: dict[str, list[Given]] = {}
        self.model = self.where = ""  # the model that searched, cloud or local, and its run
        self.model_run: str | None = None
        entries = [x for x in log if x[3].startswith("claim_search.")]
        self.people = [
            (x[0], {" ".join(str(v).casefold().split()) for v in json.loads(x[4]).values()})
            for x in log
            if x[3].startswith("person.")
        ]
        if run is None or not entries:
            return
        config = json.loads(run[5] or "{}")
        self.audit = str(config.get("evidence_from_run") or run[0])
        row = c.execute(
            "SELECT id, model_name, model_sha256 FROM model_runs WHERE pipeline_run_id = ? AND"
            " purpose = 'claim_search'",
            (self.audit,),
        ).fetchone()
        if row:
            self.model_run, self.model = row[:2]
            self.where = "cloud" if str(row[2]).startswith("api:") else "local"
        self.decided: dict[str, list[Decision]] = defaultdict(list)
        given_at: dict[str, int] = {}  # the entry that gave the rules a claim's parts
        now: dict[str, dict] = {}  # each claim's parts as last given to the rules
        before = 0  # where the run's own verdicts were given the parts
        for seq, at, by, action, payload, _ in entries:
            p = json.loads(payload)
            cid = str(p.get("claim_id"))
            if action in ("claim_search.round", "claim_search.answer"):
                if p.get("run_id") != self.audit:
                    continue
                s = self.claims.setdefault(cid, Search(cid))
                if action == "claim_search.round":
                    s.asked += p.get("asked") or []
                    continue
                s.outcome, s.checks = p["outcome"], dict(p.get("versions") or {})
                pairs = zip(p["parts"], p["part_sha256"], strict=True)
                s.parts = [_part(n, x, sha) for n, (x, sha) in enumerate(pairs, 1)]
            elif action == "claim_search.parts":
                now[cid], given_at[cid] = p, seq
                if p.get("run_id") == run[0]:
                    before = before or seq
            elif not by.startswith("expert:"):
                continue  # no other word on a part counts
            elif action == "claim_search.same_event":
                s = self.claims.setdefault(cid, Search(cid))
                s.same.append(
                    Same(seq, by, tuple(sorted(p["part_ids"])), p["same"], p.get("reason") or "")
                )
            elif action in ACTIONS:
                self.decided[cid].append(self._decision(seq, at, by, ACTIONS[action], p))
        self.before = before
        self._join(now, given_at, run[0], before)
        self._unread(entries, run)

    @classmethod
    def of_case(cls, c: sqlite3.Connection) -> SearchLog:
        """Read from a case alone: the audit on screen is the last one that finished."""
        log = c.execute(
            "SELECT seq, at_utc, actor, action, payload_json, hash FROM audit_log ORDER BY seq"
        ).fetchall()
        run = c.execute(
            "SELECT id, started_at_utc, baker_version, contracts_version, rule_version,"
            " config_json FROM pipeline_runs WHERE status = 'completed'"
            " ORDER BY started_at_utc DESC, id DESC LIMIT 1"
        ).fetchone()
        return cls(c, log, run)

    def cited(self) -> set[str]:
        """What a page marks as cited text of a search and is no text of a record: the words of
        each part, what the model quotes and names, and what each search looked for. Each stands
        where read_search.py holds it."""
        out: set[str] = set()
        for s in self.claims.values():
            for x in [*s.asked, *(y for p in s.parts for y in p.searches)]:
                out |= {str(v) for v in (x.get("filters") or {}).values()}
                out |= {str(k) for k in x.get("filters") or {}}
                out.add(asked_for(x))
            for p in s.parts:
                out |= {p.words, *map(str, (p.confirm or {}).values())}
                for text in (p.why, (p.confirm or {}).get("because") or ""):
                    out |= set(_IN_QUOTES.findall(text))
        return out

    @staticmethod
    def _decision(seq: int, at: str, by: str, did: str, p: dict) -> Decision:
        return Decision(
            seq,
            at,
            by,
            did,
            str(p.get("part_id")),
            str(p.get("part_sha256")),
            p.get("says") or "",
            p.get("reason") or "",
            p.get("on_record") or "",
            p.get("finding") or "",
            bool(p.get("moves_verdict")),
        )

    def _turned(self, x: Part) -> int:
        """Where the log last adds or removes the person a part waits to be told of, or a name of
        theirs: a decision made before that was on a part that said something else."""
        who = " ".join(str((x.confirm or {}).get("person") or "").casefold().split())
        return max((n for n, said in self.people if who in said), default=0)

    def _join(self, now: dict[str, dict], given_at: dict[str, int], run: str, before: int) -> None:
        """Each decision with the part it is on: the part the search gave, by its hash, or the one
        the rules were given, by its id."""
        for cid, s in self.claims.items():
            every = self.decided.get(cid, [])
            for x in s.parts:
                turned = self._turned(x)
                own = [(d.seq, d.part) for d in every if d.sha == x.sha]
                for g in (now.get(cid) or {}).get("parts") or ():
                    if self._same(x, g):
                        own.append((given_at.get(cid, 0), g["id"]))
                    s.refused = s.refused or bool(g.get("problems"))
                x.ids = {i for n, i in own if n > turned}
                x.was = {i for _, i in own} - x.ids
                said = [d for d in every if d.part in x.ids | x.was or d.sha == x.sha]
                x.said = [d for d in said if d.seq > turned]
                x.outdated = x.stands is None and len(x.said) < len(said)
        for cid, p in now.items():
            if p.get("run_id") != run:
                continue
            every = [d for d in self.decided.get(cid, ()) if d.seq < before]
            out = []
            for n, g in enumerate(p["parts"], 1):
                raw = {**g, "records": [{"id": r["record_id"], **r} for r in g["records"]]}
                x = replace(_part(n, raw), said=[d for d in every if d.part == g["id"]])
                x.searches = [{**y, "filters": dict(y["filters"])} for y in g["searches"]]
                out.append(Given(g["id"], x, (g.get("confirm") or {}).get("held_by") or ""))
            self.given[cid] = out

    def notes(self, claim: str) -> list[str]:
        """What a verdict's reasons say of an examiner's own findings, and of their answer that
        records nothing links are about one event: with who said it and why, as they gave it."""

        def because(why: str) -> str:
            return f' The expert\'s reason: "{" ".join(why.split())}"' if why.strip() else ""

        def name(by: str) -> str:
            return by.removeprefix("expert:")

        given, out = self.given.get(claim, []), []
        for g in given:
            d, x = g.part.stands, g.part
            if d is None or d.did != "own":
                continue
            if x.finding == d.says:
                did = f"says on their own word that {x.words!r} is {d.says}."
            else:
                did = (
                    f"overruled the claim search on {x.words!r}: it said {x.finding}, the expert"
                    f" says {d.says}."
                )
            out.append(f"an expert ({name(d.by)}) {did}{because(d.reason)}")
        last = self.answered(claim)
        if last is not None and last.yes:
            on = sorted(
                {
                    i
                    for g in given
                    for i, _ in g.part.records
                    if (d := g.part.stands) is None or d.did != "own"
                }
            )
            out.append(
                f"the parts rest on separate records ({', '.join(on) or 'searches alone'}). That"
                " they are about the same event is the decision of an expert"
                f" ({name(last.by)}), who was asked; no record says it."
                f"{because(last.reason)}"
            )
        return out

    def answered(self, claim: str) -> Same | None:
        """The last answer, before the verdict, that the parts are about one event or are not."""
        s, these = self.claims.get(claim), tuple(sorted(g.id for g in self.given.get(claim, ())))
        last = [a for a in s.same if a.parts == these and a.seq < self.before] if s else []
        return last[-1] if last else None

    def holds(self, claim: str, no: str, said: str) -> bool:
        """Whether a reason of rule 5 agrees with the log, where it says who decided what: that
        every part was accepted, that an expert said so on their own word, or that they were asked
        whether the records are about one event. Any other reason is held to its own words."""
        given = self.given.get(claim, [])
        if no == "5b" and said.startswith("every part of the claim "):
            return bool(given) and all(g.part.found in ("shown", "confirm") for g in given)
        if no == "5" and (
            said.startswith("an expert (") or " is the decision of an expert (" in said
        ):
            return said in self.notes(claim)
        asked = re.search(
            r"An expert \((.*)\) was asked, and said that they are (not )?about", said
        )
        if asked is None:
            return True
        last = self.answered(claim)
        return (
            last is not None
            and last.yes is (asked[2] is None)
            and last.by.removeprefix("expert:") == asked[1]
        )

    @staticmethod
    def _same(x: Part, g: dict) -> bool:
        """A part the rules were given is this one of the search's answer."""
        return (
            g["words"] == x.words
            and g["finding"] == x.finding
            and [(r["record_id"], r["quote"]) for r in g["records"]] == x.records
            and [(y["search"], dict(y["filters"]), y["found"]) for y in g["searches"]]
            == [
                (y["search"], {k: str(v) for k, v in y["filters"].items()}, y["found"])
                for y in x.searches
            ]
        )

    def _unread(self, entries: Iterable[Entry], run: tuple) -> None:
        """Which verdicts were reached without what stands on the claim's parts: the log says of
        each decision whether it gives another verdict, and a new audit that kept decisions gives
        the rules none of them."""
        moved: dict[str, bool] = {}
        if self.audit == run[0]:
            for cid, s in self.claims.items():
                found = [x.found for x in s.parts]
                moved[cid] = "differs" in found or (
                    bool(found) and all(f in ("shown", "confirm") for f in found)
                )
        for _, at, _, action, payload, _ in entries:
            if at > run[1] and (action in ACTIONS or action == "claim_search.same_event"):
                p = json.loads(payload)
                moved[str(p.get("claim_id"))] = bool(p.get("moves_verdict"))
        for cid, yes in moved.items():
            if cid in self.claims:
                self.claims[cid].unread = yes


__all__ = ["Decision", "Given", "Part", "Same", "Search", "SearchLog"]
