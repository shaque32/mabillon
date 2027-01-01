"""The words the case stores and a page repeats: the document's paragraphs and claims, the
assumptions, the checks, the model's labels, the verdicts' reasons and what an examiner entered.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import ast
import json
import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property

from eval.fidelity.case_log import Again, CaseLog, SignOff
from eval.fidelity.page_tree import fold
from eval.fidelity.search_log import SearchLog

# what a page says for the count operators a stored text holds ("holds ge 3 messages")
_OPERATOR = re.compile(r"(?<=\bholds )(eq|ge|le|gt|lt) (?=\d)")
IN_WORDS = {
    "eq": "exactly",
    "ge": "at least",
    "le": "at most",
    "gt": "more than",
    "lt": "fewer than",
}
AGAINST = ("contradicts", "complicates")


def shown(text: str) -> str:
    """A stored text as a page words it, its ids left as ids."""
    return fold(_OPERATOR.sub(lambda m: IN_WORDS[m[1]] + " ", text))


# the rules write a claim's words as Python does: an apostrophe in words that also hold a
# quotation mark gets a backslash, which no document has
_ESCAPED = re.compile(r"(?=('(?:[^'\\\n]|\\.)*'))")


def as_written(reason: str, claim: str) -> str:
    """A stored reason with the claim's words in it as the claim has them."""
    for m in _ESCAPED.finditer(reason) if "\\" in reason else ():
        try:
            own = str(ast.literal_eval(m[1]))
        except (SyntaxError, ValueError):  # a backslash of the reason's own
            continue
        if m[1][1:-1] not in claim and own in claim:
            reason = reason.replace(m[1], f"'{own}'")
    return reason


@dataclass(eq=False)
class Assumption:
    id: str
    kind: str
    text: str
    core: bool
    tier: str
    params: dict
    template: str = ""


@dataclass(eq=False)
class Check:
    id: str
    assumption: str
    name: str
    version: str
    outcome: str
    searched: str
    records: list[str]
    sources: list[str]
    detail: str


@dataclass(eq=False)
class Item:
    id: str
    assumption: str
    source: str
    locator: str
    record: str
    stance: str
    quote: str
    rationale: str
    tier: str
    run: str | None
    reviews: list[tuple[str, str, str, str, str]] = field(default_factory=list)
    asked: set[int] = field(default_factory=set)  # those of them that an audit wrote, by place
    again: Again | None = None  # the last is an audit's, and why it asks again

    @property
    def settled(self) -> str | None:
        """An examiner's own last word on it: accepted, dismissed, or none (never asked, or
        opened again)."""
        kind, _, status = self.reviews[-1][:3] if self.reviews else ("", "", "")
        return status if kind == "expert" and status in ("accepted", "dismissed") else None

    @property
    def bears(self) -> bool:
        """A record the verdict rules read."""
        return self.stance != "irrelevant"

    @property
    def asks(self) -> bool:
        """It waits for the examiner."""
        return self.bears and self.settled is None

    @property
    def shown_tier(self) -> str:
        return "confirmed" if self.settled == "accepted" else self.tier


@dataclass
class Verdict:
    verdict: str
    basis: str | None
    rules: str
    reasons: list[str]
    coverage: dict[str, tuple[bool, str | None]]
    cited: dict[str, list[str]]
    confirmed_by: str | None
    note: str | None
    at: str = ""
    cites: dict[str, list[str]] = field(default_factory=dict)  # what each part's cover rests on
    signed: SignOff | None = None  # as the log has it


@dataclass(eq=False)
class Claim:
    id: str
    paragraph: str
    text: str
    kind: str
    status: str
    proposed: bool  # a model proposed it
    assumptions: list[Assumption] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    verdict: Verdict | None = None


@dataclass
class Paragraph:
    id: str
    doc: str
    page: int
    number: int
    label: str | None
    text: str  # this part, as stored
    whole: str = ""  # with its parts on the next pages
    pages: tuple[int, ...] = ()


def by_name(claim_id: str) -> tuple[object, ...]:
    """Claims in reading order: "V9" before "V10"."""
    return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", claim_id))


def _rows(c: sqlite3.Connection, table: str) -> list[dict]:
    q = c.execute(f"SELECT * FROM {table} ORDER BY id")  # noqa: S608 - a name of ours
    names = [d[0] for d in q.description]
    return [dict(zip(names, r, strict=True)) for r in q]


class CaseWords:
    def __init__(self, c: sqlite3.Connection) -> None:
        self.docs = dict(c.execute("SELECT id, title FROM govdocs"))
        self.titles = {r[0]: r[1:] for r in c.execute("SELECT id, title, doc_kind FROM govdocs")}
        self.stipulations = _rows(c, "stipulations")
        self.links = _rows(c, "identity_links")
        self.added_by = dict(c.execute("SELECT id, created_by FROM persons"))
        self.imported = dict(c.execute("SELECT id, imported_at_utc FROM sources"))
        # how long the log was whenever the Case page was opened: opening it is an entry too
        self.entries = {
            s - 1
            for s, p in c.execute("SELECT seq, payload_json FROM audit_log WHERE action = 'view'")
            if json.loads(p).get("page") == "/"
        } | {c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]}
        self.read_people: dict[str, set[str]] = {}
        for subject, raw in c.execute(
            "SELECT k.subject_json, k.raw_output FROM model_calls k JOIN model_runs r"
            " ON r.id = k.model_run_id WHERE r.purpose = 'assumptions' AND k.outcome = 'ok'"
        ):
            try:
                said = {str(p) for a in json.loads(raw)["assumptions"] for p in a["people"]}
            except (ValueError, KeyError, TypeError):
                continue
            for i in json.loads(subject)[:1]:
                self.read_people.setdefault(i, set()).update(said)
        # every entry of the log, and how long the log was whenever the report was made
        self.log: list[tuple[int, str, str, str, str, str]] = c.execute(
            "SELECT seq, at_utc, actor, action, payload_json, hash FROM audit_log ORDER BY seq"
        ).fetchall()
        self.reported = {
            k
            for k, x in enumerate(self.log)
            if x[3] == "view" and json.loads(x[4]).get("page") in ("/report", "/report/read")
        } | {len(self.log)}
        self.run_logs: dict[str, dict] = {}
        for x in self.log:
            if x[3] == "pipeline.run":
                d = json.loads(x[4])
                self.run_logs[d.get("run_id", "")] = d
        self.coverage: dict[str, dict] = {
            s: json.loads(p)
            for s, p in c.execute("SELECT source_id, payload_json FROM source_coverage")
        }
        self.settings = {"tolerance_min": 5, "gap_hours": 72}  # until the expert changes them
        for (p,) in c.execute(
            "SELECT payload_json FROM audit_log WHERE action = 'timeline.settings' ORDER BY seq"
        ):
            self.settings.update({k: v[-1] for k, v in json.loads(p).items()})
        self.flags = 0  # a flag is an entry of the log
        for (p,) in c.execute("SELECT payload_json FROM audit_log WHERE action LIKE 'flag.%'"):
            self.flags += 1 if p else 0
        self.paragraphs: dict[str, Paragraph] = {}
        parts: dict[tuple[str, int], list[Paragraph]] = defaultdict(list)
        for r in c.execute(
            "SELECT id, govdoc_id, page, para_no, label, text FROM govdoc_paragraphs"
            " ORDER BY page, char_start, id"
        ):
            p = Paragraph(*r)
            self.paragraphs[p.id] = p
            parts[p.doc, p.number].append(p)
        for group in parts.values():
            for p in group:
                p.whole = "\n".join(x.text for x in group)
                p.pages = tuple(x.page for x in group)
        self.runs = {
            r[0]: r
            for r in c.execute(
                "SELECT id, purpose, model_name, model_sha256, prompt_version, params_json, seed"
                " FROM model_runs"
            )
        }
        self.claims: dict[str, Claim] = {}
        for i, p, text, kind, status, run in c.execute(
            "SELECT id, paragraph_id, text, claim_type, status, model_run_id FROM claims"
        ):
            self.claims[i] = Claim(i, p, text, kind, status, run is not None)
        self.order = sorted(
            (i for i, x in self.claims.items() if x.status != "removed"), key=by_name
        )
        self.run = c.execute(
            "SELECT id, started_at_utc, baker_version, contracts_version, rule_version,"
            " config_json, note FROM pipeline_runs WHERE status = 'completed'"
            " ORDER BY started_at_utc DESC, id DESC LIMIT 1"
        ).fetchone()
        self.configs: dict[str, dict] = {
            i: json.loads(x or "{}")
            for i, x in c.execute("SELECT id, config_json FROM pipeline_runs")
        }
        self.history = CaseLog(c, self.log, self.run)
        self.search = SearchLog(c, self.log, self.run)
        self.notices = [
            json.loads(p)
            for (p,) in c.execute(
                "SELECT payload_json FROM audit_log WHERE action = 'import.format'"
            )
        ]
        self._read_run(c)

    @property
    def first_run(self) -> str:
        """The audit whose parts, checks and labels the verdicts rest on: verdicts run again
        after a review have none of their own."""
        assert self.run is not None  # noqa: S101 - callers have a run
        return json.loads(self.run[5] or "{}").get("evidence_from_run") or self.run[0]

    @cached_property
    def challenged(self) -> set[str]:
        """The items the challenge step stored in that audit, as its log entries name them."""
        out: set[str] = set()
        for _seq, _at, _who, action, payload, _hash in self.log:
            if action == "challenge.query":
                d = json.loads(payload)
                if d.get("run_id") == self.first_run:
                    out.update(d.get("stored", ()))
        return out

    def _read_run(self, c: sqlite3.Connection) -> None:
        cited: dict[str, dict] = {}
        self.assumptions: dict[str, Assumption] = {}
        self.claim_of: dict[str, Claim] = {}
        self.items: dict[str, Item] = {}
        if self.run is None:
            return
        audit = self.first_run
        for p in c.execute("SELECT payload_json FROM audit_log WHERE action = 'pipeline.claim'"):
            d = json.loads(p[0])
            if d.get("run_id", audit) == audit and "claim_id" in d:
                cited[d["claim_id"]] = d
        of = self.claim_of  # each part's claim
        # what that audit stored for each claim: an audit made again leaves the rows of the one
        # before it in the case, and the claim no longer rests on them
        place = {
            i: k
            for d in cited.values()
            for ids in (d.get("manifest") or {}).values()
            for k, i in enumerate(ids)
        }
        kept = {cid for cid, d in cited.items() if d.get("manifest")}

        def mine(cid: str, i: str) -> bool:
            return i in place or cid not in kept

        for i, cid, kind, text, core, tier, params, form in c.execute(
            "SELECT id, claim_id, kind, text, is_core, tier, params_json, template_id"
            " FROM assumptions ORDER BY rowid"
        ):
            a = Assumption(i, kind, text, bool(core), tier, json.loads(params), form)
            self.assumptions[i] = a
            of[i] = self.claims[cid]
            if mine(cid, i):
                of[i].assumptions.append(a)
        for r in c.execute(
            "SELECT id, assumption_id, check_name, check_version, outcome, searched,"
            " record_ids_json, source_ids_json, detail FROM check_results ORDER BY rowid"
        ):
            x = Check(*r[:6], json.loads(r[6]), json.loads(r[7]), r[8])
            if mine(of[x.assumption].id, x.id):
                of[x.assumption].checks.append(x)
        for r in c.execute(
            "SELECT id, assumption_id, source_id, locator, record_id, stance, quote, rationale,"
            " tier, model_run_id FROM evidence_items ORDER BY rowid"
        ):
            it = Item(*r)
            self.items[it.id] = it
            if mine(of[it.assumption].id, it.id):
                of[it.assumption].items.append(it)
        for claim in self.claims.values():
            for held in (claim.assumptions, claim.checks, claim.items):
                held.sort(key=lambda x: place.get(x.id, 0))  # type: ignore[attr-defined]
        last = ""
        for r in c.execute(
            "SELECT evidence_id, reviewer_kind, reviewer, status, reason, decided_at_utc, id"
            " FROM evidence_reviews ORDER BY evidence_id, seq"
        ):
            it, log = self.items[r[0]], self.history
            again = log.again(of[it.assumption].id, r[6], last) if it.reviews else None
            it.again = again if r[1] == "expert" and r[3] == "open" else None
            if it.again:
                it.asked.add(len(it.reviews))
            it.reviews.append(tuple(r[1:6]))  # type: ignore[arg-type]
            last = r[6]
        for r in c.execute(
            "SELECT claim_id, verdict, supported_basis, rule_version, reasons_json, coverage_json,"
            " cited_json, confirmed_by, override_note, decided_at_utc, id FROM verdicts WHERE"
            " pipeline_run_id = ?",
            (self.run[0],),
        ):
            covered = {
                x["assumption_id"]: (bool(x["covered"]), x.get("tier")) for x in json.loads(r[5])
            }
            cites = {x["assumption_id"]: x.get("cited_ids") or [] for x in json.loads(r[5])}
            signed = self.history.signed.get(r[10])
            # an examiner's own verdict stays theirs when one confirms it after
            note = signed.note if r[8] is None and signed and signed.how == "overridden" else r[8]
            self.claims[r[0]].verdict = Verdict(
                *r[1:4],
                [as_written(x, self.claims[r[0]].text) for x in json.loads(r[4])],
                covered,
                json.loads(r[6]),
                r[7],
                note,
                r[9],
                cites,
                signed,
            )
        self.logged = cited
