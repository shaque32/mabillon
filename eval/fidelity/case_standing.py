"""Where a case stands, worked out from its stored rows: the claims that wait and what each asks,
what its files are and what they cannot show. Case overview and Report both say it.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose. It
knows a case whose audit has finished, before, during and after an examiner's review of it, with the
verdicts run again since; the words of any other case stay unread, and fail.
"""

from __future__ import annotations

from datetime import datetime
from functools import cached_property
from typing import TYPE_CHECKING
from urllib.parse import unquote

from eval.fidelity.case_facts import MONTHS, utc
from eval.fidelity.case_people import counted, listed
from eval.fidelity.case_words import Claim, by_name
from eval.fidelity.claim_state import CHECKED, CONFIRM, EXPERT, SUPPORT, UNTESTED
from eval.fidelity.page_tree import Node

if TYPE_CHECKING:
    from eval.fidelity.read_words import PageReader

STEPS = (
    "Files",
    "Where the AI runs",
    "Claims",
    "Who used each phone",
    "Run the audit",
    "Review the records",
    "Re-run verdicts",
    "Confirm each verdict",
    "Save the report",
)
# the steps that can be next once an audit has finished; the audit again, once a question about a
# phone's time zone that a result waits for is answered
AUDIT, REVIEW, CONFIRM_STEP, SAVE = 5, 6, 8, 9
GROUPS = ("contradicted", "unproven", "supported")
# what a contradicted verdict of the rules can rest on
GROUNDS = (
    "a check of the phone records",
    "a near miss an expert confirmed",
    "records an expert accepted",
)
NOUN = {"message": "message", "call": "call", "contact": "contact"}
UNPROVEN = "Not established either way. It does not mean the claim is false."


def day(at: str) -> str:
    """The day a time Mabillon stored falls on, on the clock of the computer that drew the page,
    which this must run on too."""
    t = utc(at)
    if t is None:
        return at
    t = t.astimezone()
    return f"{MONTHS[t.month - 1]} {t.day}, {t.year}"


def clock(at: str) -> str:
    t = utc(at)
    if t is None:
        return at
    t = t.astimezone()
    return f"{day(at)}, {t.hour % 12 or 12}:{t:%M:%S} {'AM' if t.hour < 12 else 'PM'}"


def in_utc(at: str) -> str:
    t = utc(at)
    return f"{t:%Y-%m-%d %H:%M:%S} UTC" if isinstance(t, datetime) else at


class Standing:
    def __init__(self, r: PageReader) -> None:
        self.r, self.s, self.w = r, r.states, r.words
        claims = [self.w.claims[i] for i in self.w.order]
        self.claims = sorted(claims, key=lambda c: (self.s.priority(c), by_name(c.id)))
        self.waiting = [self.w.claims[i] for i in self.s.waiting]
        # those that wait for a new run of the rules alone, which reads what was decided since
        self.late = [c for c in self.waiting if not any(0 < p < 4 for p, _ in self.s.needs(c))]
        self.judged = [c for c in self.claims if c.verdict is not None]
        self.zones = r.zones.waits()
        # an answer about a phone's zone given since: the one change after an audit known here
        self.overtaken = r.zones.now != r.zones.at_audit
        # the verdicts an examiner has neither confirmed nor set
        self.unsigned = sorted(
            (c for c in self.judged if c.verdict and c.verdict.confirmed_by is None),
            key=lambda c: (GROUPS.index(c.verdict.verdict), by_name(c.id)),  # type: ignore[union-attr]
        )
        last = CONFIRM_STEP if self.unsigned else SAVE
        self.step = AUDIT if self.zones else REVIEW if self.waiting else last
        self.next = (self.waiting or self.unsigned or self.judged or [None])[0]
        self.phones = sorted(
            (s for s in r.facts.sources.values() if s.kind != "govdoc"), key=lambda s: s.id
        )

    @property
    def need(self) -> str:
        """How many claims need the examiner, where some do only because their verdict was reached
        before a decision that may change it; "" where none is out of date."""
        n, old = len(self.waiting), len(self.late)
        if not old:
            return ""
        its = "its verdict is" if old == 1 else "their verdicts are"
        said = f"{counted(n, 'claim')} {'needs' if n == 1 else 'need'} you"
        if n == old:
            return f"{said}, only because {its} out of date"
        return (
            f"{said}: {n - old:,} with something to decide, {old:,} only because {its} out of date"
        )

    @property
    def signed(self) -> int:
        return len(self.judged) - len(self.unsigned)

    @property
    def did(self) -> str:
        """What the examiner did with the verdicts: one they gave themselves is set."""
        own = any(c.verdict and c.verdict.note is not None for c in self.judged)
        return "confirmed or set" if own else "confirmed"

    @property
    def undecided(self) -> int:
        """The records nobody has decided, on whichever claim, one that waits for nothing too."""
        return len({x.record for c in self.claims for x in self.open(c)})

    @property
    def all_decided(self) -> str:
        if k := self.undecided:
            return f"({counted(k, 'record')} not decided)"
        return "Every record is decided"

    # ---- the question about a phone's time zone

    @property
    def zones_wait(self) -> str:
        """What waits for an answer about a phone's zone."""
        return f"Results wait for your answer{'s' * (len(self.zones) != 1)} about {self.whose}"

    @property
    def whose(self) -> str:
        n = len(self.zones)
        return "a phone's time zone" if n == 1 else f"{n:,} phones' time zones"

    @property
    def go(self) -> str:
        return f"Go to the question{'s' * (len(self.zones) != 1)}"

    # ---- what a claim asks

    @staticmethod
    def open(c: Claim) -> list:
        return [x for x in c.items if x.asks]

    def grounds(self, c: Claim) -> list[str]:
        """What a contradicted verdict of the rules rests on, by what it cites."""
        v = c.verdict
        if v is None or v.verdict != "contradicted" or v.note is not None:
            return []
        cited = {i for ids in v.cited.values() for i in ids}
        near = any(k.id in cited for g in self.s.near(c) for k in g)
        so = (
            any(k.outcome == "fail" and k.id in cited for k in c.checks),
            near,
            any(x.id in cited and x.settled == "accepted" for x in c.items),
        )
        return [words for words, is_ in zip(GROUNDS, so, strict=True) if is_]

    def ask(self, c: Claim) -> str:
        """What waits on the examiner, in a few words."""
        items = self.open(c)
        records = {x.record for x in items}
        if self.s.to_confirm(c):  # what speaks against it; what supports it waits too
            against = {x.record for x in items if self.s.confirms(x)}
            return f"{counted(len(against), 'record')} to confirm or dismiss"
        n = len(self.s.near_waiting(c))
        near = f"{counted(n, 'near miss', 'near misses')} to answer" if n else ""
        if self.s.untested(c):
            return f"Not tested: {near or 'check it yourself'}"
        if held := sum(self.s.unread(x) for x in c.items):
            return f"{counted(held, 'withheld rationale')} to acknowledge"
        if items:
            kinds = {self.r.facts.recs[i].kind for i in records}
            noun = NOUN.get(next(iter(kinds)), "record") if len(kinds) == 1 else "record"
            said = f"{counted(len(records), noun)} to decide"
            if near:
                return f"{near} and {said}"
            parts = len({x.assumption for x in items})
            return f"{said}, for {parts} parts of the claim" if len(items) > len(records) else said
        if self.s.overtaken(c):
            return near or "Re-run the verdicts"
        return near or ("Check who used the phone" if self.s.owner_only(c) else "")

    @property
    def settled(self) -> str:
        """With no claim waiting: the records nobody decided, each once."""
        n = len({x.record for c in self.claims for x in self.open(c)})
        are = "is" if n == 1 else "are"
        return f"{counted(n, 'record')} on settled claims {are} not decided" if n else ""

    @property
    def decisions(self) -> int:
        return sum(len(self.open(c)) for c in self.waiting)

    # ---- the verdicts, name by name

    def by_label(self, group: str) -> dict[str, list[Claim]]:
        """The claims of one verdict by the name the page gives it, one nothing tested last."""
        out: dict[str, list[Claim]] = {}
        mine = [c for c in self.judged if c.verdict and c.verdict.verdict == group]
        for c in sorted(mine, key=self.s.untested):
            out.setdefault(self.s.label(c), []).append(c)
        return out

    def named(self) -> list[tuple[str, list[Claim]]]:
        """Every name with its claims: Contradicted, what an expert has to settle, Unproven, not
        tested, Supported, not audited."""
        own = "(expert override)"  # a verdict of the examiner's own after the rules' of its kind
        rows = sorted(self.by_label("contradicted").items(), key=lambda x: own in x[0])
        first = (CONFIRM, SUPPORT)
        rows += sorted(
            self.by_label("unproven").items(),
            key=lambda x: (x[0] not in first, x[0] == UNTESTED, own in x[0], x[0]),
        )
        rows += self.supported()
        if none := [c for c in self.claims if c.verdict is None]:
            rows.append(("Not audited", none))
        return rows

    def supported(self) -> list[tuple[str, list[Claim]]]:
        """The kinds of support, the strongest first."""
        kinds = (EXPERT, CHECKED)
        by = self.by_label("supported").items()
        return sorted(by, key=lambda x: kinds.index(x[0]) if x[0] in kinds else len(kinds))

    @cached_property
    def withheld(self) -> list[tuple[Claim, str]]:
        """The items whose model's reason is not shown."""
        return [
            (c, x.id)
            for c in self.claims
            for a in c.assumptions
            for x in c.items
            if x.assumption == a.id and self.s.withheld(x)
        ]

    # ---- the phone files

    def _of(self, fidelity: str) -> int:
        return sum(s.fidelity == fidelity for s in self.phones)

    @property
    def curated(self) -> int:
        return self._of("curated_report")

    @property
    def unknown(self) -> int:
        return self._of("unknown")

    @property
    def untested(self) -> int:
        """The phone files of an export format Mabillon was not tested with."""
        return sum(str(d["notice"]).startswith("Untested") for d in self.w.notices)

    def left_out(self) -> int:
        """The messages around the document's quotes that it does not quote, one seen on two
        phones once."""
        left = sorted(self.r.quotes.marks().left)
        one = {"run": left, "left": left, "picked": [], "between": []}
        return self.r.quotes.counts.totals([one])["left"]


class Own(str):
    """The words a box says itself, beside the parts its caller reads."""


def stack(r: PageReader, box: Node, want: list[tuple[str, str | None]]) -> list[Node]:
    """What stands in a box, one under the other: a tag with its classes, and its whole text, or
    None (or its Own words) where the caller reads the parts of it. Nothing more and nothing less
    may be there. The elements."""
    kids = [k for k in box.kids if isinstance(k, Node)]
    r.shell(box)
    for k, (kind, text) in zip(kids, want, strict=False):
        tag, *classes = kind.split(".")
        if k.tag != tag or not set(classes) <= set(k.classes):
            r.fault("wrong text", k, r.said(k), f"{kind}: {text or ''}")
        elif text is None or isinstance(text, Own):
            r.shell(k, text or "")
        else:
            r.same(k, text)
    for k in kids[len(want) :]:
        r.same(k, "")
    for kind, text in want[len(kids) :]:
        r.fault("missing text", box, "", f"{kind}: {text or ''}")
    return kids


def goes(r: PageReader, found: list[Node], want: list[tuple[str, str]], box: Node) -> None:
    """Every link of a box, in order: what it says and where it goes."""
    for a, (said, to) in zip(found, want, strict=False):
        name = f"⟦{a.attrs['aria-label']}⟧" if a.attrs.get("aria-label") else r.raw(a)
        there = unquote(a.attrs.get("href", ""))
        if (name, there) != (said, to):
            r.fault("wrong text", a, f"{name}, a link to {there}", f"{said}, a link to {to}")
    for a in found[len(want) :]:
        r.fault("wrong text", a, f"{r.said(a)}, a link to {a.attrs.get('href', '')}", "no link")
    for said, to in want[len(found) :]:
        r.fault("missing text", box, "", f"{said}, a link to {to}")


def files_said(n: int, of: int) -> str:
    """ "Both phone files", "1 of 3 phone files"."""
    if n < of:
        return f"{n} of {of} phone files"
    return {1: "The phone file", 2: "Both phone files"}.get(n, f"All {n} phone files")


__all__ = [
    "Own",
    "Standing",
    "clock",
    "counted",
    "day",
    "files_said",
    "goes",
    "in_utc",
    "listed",
    "stack",
]
