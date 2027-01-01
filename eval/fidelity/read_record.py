"""One record's own page (/evidence), read whole: the question it puts, the record, the parts of
the claim it was judged for with what it shows for each, the conversation around it and all that
is known of it. Every number, name and time is worked out again from the case.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
An expert's decisions are read (read_decided.py). Counsel's, the AI reviewer's and flags say more
than this knows: those words stay unread and fail.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import groupby
from urllib.parse import unquote

from eval.fidelity.case_facts import MONTHS, Fact, length_words, order, utc
from eval.fidelity.case_people import People, counted, listed
from eval.fidelity.case_quotes import pause
from eval.fidelity.case_standing import goes
from eval.fidelity.case_words import Assumption, Claim, Item, by_name, shown
from eval.fidelity.claim_state import CONFIRM, SUPPORT
from eval.fidelity.near_misses import is_date
from eval.fidelity.page_tree import Node, fold
from eval.fidelity.read_decided import said_by_expert, tier_said
from eval.fidelity.read_words import GO, PageReader, bare, fits, rule, steps

NEAR = 5  # messages in view on each side of the record
DRAWN = 200  # the most messages a fold lists
LONG = 900  # characters of a record printed beside the question
TWO_LENGTHS = (  # a call's length when its record writes two
    "The record writes two different lengths Which one is right is not known: open the record in "
    "the tool that made the export"
)
NAMED = 6  # accounts named in a conversation's head
VERB = {"supports": "support", "contradicts": "contradict", "complicates": "complicate"}
COUNTS = ("message_count", "no_contact")
REOPENED = (
    "Reopened, it waits for a decision again. Every decision stays listed here with its reason,"
    " name and time. The verdict changes only {}."
)
REASON = "Your reason, in one sentence. The report prints it with your name."
FLAG = (
    "Optional. A flag goes into your flag summary for Mabillon's error log. It changes no verdict"
    " and nothing is sent."
)
ABOUT = {
    "sender": "who sent the quoted message",
    "record_time": "when it was sent",
    "caller": "who placed the call",
    "message_count": "how many there were",
    "no_contact": "whether there was contact",
    "same_account": "whether the names are one account",
    "contact_entry": "what the contact entry says",
    "weekday_date": "which date the weekday means",
    "meaning": "what the words mean",
    "authorship": "who wrote the words",
    "person_identity": "whose account it is",
    "role": "the role the claim states",
    "event": "whether the event happened",
}


def when(r: PageReader, f: Fact) -> str:
    """A time in reading words, the full value its title; whose clock it is on when unknown."""
    if f.utc is None:
        return r.facts.local(f)
    return r.facts.clock(f) + ("" if r.facts.zone(f) else " (device zone unknown)")


def on_day(r: PageReader, f: Fact) -> date | None:
    """The day a record falls on, on its phone's clock."""
    z = r.facts.zone(f)
    return None if f.utc is None else f.utc.astimezone(z).date() if z else f.utc.date()


def short(day: date) -> str:
    return f"{MONTHS[day.month - 1]} {day.day}"


def span(days: Sequence[date | None]) -> str:
    """ ", Feb 20, 2026", ", Feb 20 to Mar 28, 2026", ", Dec 30, 2025 to Jan 2, 2026"."""
    there = [d for d in (days[0], days[-1]) if d] if days else []
    if len(there) < 2:
        return ""
    a, b = there
    if a == b:
        return f", {short(a)}, {a.year}"
    return f", {short(a)}{'' if a.year == b.year else f', {a.year}'} to {short(b)}, {b.year}"


def way_said(f: Fact) -> str:
    way = f.direction
    return way if way in ("incoming", "outgoing") else f"direction {way}"


def stored_utc(f: Fact) -> str:
    return f"{f.utc:%Y-%m-%d %H:%M:%S} UTC" if f.utc else "time unknown"


def files_of(r: PageReader, f: Fact) -> str:
    """The files on a message, as its box names them."""
    names = ("No file name" if x == "(no file name)" else x for x in r.facts.files_on(f))
    return " ".join(names)


def box_words(r: PageReader, f: Fact) -> str:
    files = files_of(r, f)
    return f"{f.words.strip() or ('Attachment, no text.' if files else 'No text.')} {files}"


@dataclass
class Record:
    """What the page is about: the record, the claim that uses it, and its parts."""

    r: PageReader
    c: Claim
    item: Item
    f: Fact
    m: Fact | None  # the message it is, or is attached to
    parts: list[Item]  # one item for each part, those the rules read first
    people: People
    members: list[str]
    titles: dict[str, str]

    @property
    def noun(self) -> str:
        return self.f.kind

    @property
    def asked(self) -> list[Item]:
        return [x for x in self.parts if x.stance != "irrelevant"]

    @property
    def waiting(self) -> list[Item]:
        return [x for x in self.parts if x.asks]

    @property
    def settled(self) -> list[Item]:
        """Those an expert decided."""
        return [x for x in self.asked if not x.asks]

    @property
    def now(self) -> list[Item]:
        """What the page's question is about: the parts that wait, or all once none does."""
        return self.waiting or self.asked

    @property
    def aside(self) -> list[Item]:
        return [x for x in self.parts if x.stance == "irrelevant"]

    @property
    def file(self) -> str:
        return self.r.file_of(self.f.source)

    def rests(self, x: Item) -> Assumption:
        return self.r.words.assumptions[x.assumption]

    def lead(self, x: Item) -> str:
        return f"Part {self.parts.index(x) + 1}: " if len(self.parts) > 1 else ""

    def which(self, some: list[Item]) -> str:
        return listed(f"part {self.parts.index(x) + 1}" for x in some)

    def confirms(self, x: Item) -> bool:
        return x.asks and self.r.states.confirms(x) and self.r.states.open(self.c)

    @property
    def alike(self) -> bool:
        """They stand the same way: one label, and the same decisions for the same reasons."""
        return len({(x.stance, self.confirms(x), _decisions(x)) for x in self.now}) == 1

    def names(self, aid: str) -> list[str]:
        return self.people.names(aid, self.titles.get(aid, ""))

    def told(self, aid: str, head: bool = False) -> str:
        return self.people.told(aid, self.names(aid), head)


def _decisions(x: Item) -> tuple:
    return tuple((kind, by, did, why, at[:19]) for kind, by, did, why, at in x.reviews)


def the_record(r: PageReader) -> Record | None:
    """The item the page is for is the one its link back opens again on the claim's page."""
    a = next((x for box in r.root.find("div", "k-back") for x in box.find("a")), None)
    q = r.query(a) if a is not None else {}
    it, c = r.words.items.get(q.get("item", [""])[0]), r.words.claims.get(q.get("id", [""])[0])
    f = r.facts.recs.get(it.record) if it is not None else None
    if it is None or c is None or f is None or it not in c.items:
        return None
    if (f.source, f.locator) != (it.source, it.locator):
        return None
    m = f if f.kind == "message" else r.facts.recs.get(f.carrier or "")
    place = {
        x.id: n for n, x in enumerate(sorted(c.assumptions, key=lambda a: not a.core))
    }  # those that have to be true first, in the claim's order
    parts = sorted(
        (x for x in c.items if x.record == it.record),
        key=lambda x: (x.stance == "irrelevant", place[x.assumption]),
    )
    people = r.people
    members = people.members(m.thread or "") if m is not None else []
    titles = people.titles(m, members) if m is not None else {}
    return Record(r, c, it, f, m, parts, people, members, titles)


def in_order(box: Node, r: PageReader, want: list[tuple[str, str]], also: str = "") -> list[Node]:
    """What a box holds, kind by kind, in this very order: each a selector and its text. also:
    kinds that stand there only if they are wanted. The elements found."""
    ways = {sel: steps(sel) for sel in [*(s for s, _ in want), *filter(None, also.split(", "))]}
    each = ((n, next((s for s, way in ways.items() if fits(n, way)), None)) for n in box.all())
    found = [(n, sel) for n, sel in each if sel is not None]
    for (n, got), (sel, text) in zip(found, want, strict=False):
        if got != sel:
            r.fault("wrong text", n, r.said(n), f"{sel}: {bare(text)}")
            r.whole(n)
        else:
            r.same(n, text)
    for n, _ in found[len(want) :]:
        r.same(n, "")
    for sel, text in want[len(found) :]:
        r.fault("missing text", box, "", f"{sel}: {bare(text)}")
    return [n for n, _ in found]


# ---------------------------------------------------------------- the question and the record


@rule("evidence", "div.pg-evidence")
def _page(r: PageReader, n: Node) -> object:
    x = the_record(r)
    if x is None:
        r.fault("wrong text", n, "a record's page", "a stored item and its record")
        r.whole(n)
        return None
    r.record = x
    bound = [i for i in n.find("input") if i.attrs.get("name") == "id"]
    hidden = [i for i in bound if i.up("div", "k-note") is not None]
    ids = [i.attrs.get("value", "") for i in bound if i not in hidden]
    if any(v not in (x.item.id, x.c.id) for v in ids) or x.item.id not in ids:
        r.fault("wrong text", n, ", ".join(ids), x.item.id)
    read = r.words.history.read
    held = [p.id for p in x.parts if r.states.withheld(p) is not None and p.id not in read]
    if [i.attrs.get("value", "") for i in hidden] != held:
        r.fault("wrong text", n, "the reasons to acknowledge", ", ".join(held) or "none")
    for form in n.find("form"):  # each choice is for the part it stands beside
        sent = [i.attrs.get("value", "") for i in form.find("input")
                if re.fullmatch(r"item\d+", i.attrs.get("name", ""))]  # fmt: skip
        if any(v not in {p.id for p in x.parts} for v in sent) or len(set(sent)) != len(sent):
            r.fault("wrong text", form, ", ".join(sent), "the items of the parts it shows")
    _each_part_there(r, n, x)
    _links(r, n, x)
    want = [("div.k-back", _back(x)), ("h1", _question(x)), ("div.rc-msg", _box(x, n))]
    state, last = _state(x)
    want.append(("div.k-state", state))
    if last is not None:  # why, who and when, and every decision before it
        want += _signed(last) if last.asks is False else _history(last)
    for head in n.find("header", "k-head"):
        in_order(head, r, want, "p.rc-said, p.rc-by, ol.rc-past")
    return GO


def _links(r: PageReader, n: Node, x: Record) -> None:
    """The page's links are about this record and this claim, a step goes the way it says, and the
    link back opens the claim at this item. An exhibit that shows the message is named in a link
    to it."""
    mine = {x.item.id, x.c.id, x.f.id}
    shown = [a for a in n.find("a") if a.attrs.get("href", "").startswith("/exhibit")]
    want = r.quotes.marks().exhibits(x.f.id) if x.f.kind == "message" else []
    goes(r, shown, [(name, f"/exhibit?id={i}") for i, name in want], n)
    for a in (a for a in n.find("a") if a not in shown):
        q, to = r.query(a), a.attrs.get("href", "")
        ids = [*q.get("id", []), *q.get("item", [])]
        if "#ev" in to:
            ids.append(unquote(to.split("#", 1)[1]))
        step = q.get("to", [""])[0]
        way = f"{step.capitalize()} record" if step else a.attrs.get("aria-label", "")
        if not mine.issuperset(ids) or a.attrs.get("aria-label", "") != way:
            r.fault("wrong text", a, f"a link to {to}", f"{x.item.id}, {x.f.id} or {x.c.id}")


def _each_part_there(r: PageReader, n: Node, x: Record) -> None:
    """The page has its question, its form, the conversation where there is one, and the facts,
    each once."""
    cards = 1 + bool(x.waiting and (x.settled or x.aside))
    for sel, k in (
        ("header.k-head", 1),
        (".k-ask", cards),
        ("section.cv", int(_has_talk(x))),
        ("section.rc-about", 1),
        (
            "div.k-note",
            bool(_twice(r, x.f)) + sum(r.states.withheld(p) is not None for p in x.parts),
        ),
    ):
        way = steps(sel)
        have = sum(fits(b, way) for b in n.all())
        if have != k:
            r.fault("missing text" if have < k else "wrong text", n, f"{have} {sel}", f"{k} {sel}")


@rule("evidence", "title")
def _title(r: PageReader, n: Node) -> object:
    x = the_record(r)
    if x is None:
        return GO
    return r.same(n, f"A record {'of' if x.asked else 'set aside for'} {x.c.id} · Mabillon")


def turns(r: PageReader, c: Claim) -> list[str]:
    """The records a claim's rules read, by time, those with none last."""
    ids = {x.record for x in c.items if x.stance != "irrelevant"}

    def key(i: str) -> tuple:
        f = r.facts.recs[i]
        return f.ts_utc is None, f.ts_utc or "", [(not d, v) for d, v in order(i)]

    return sorted(ids, key=key)


def _back(x: Record) -> str:
    out = f"Back to {x.c.id}"
    row = turns(x.r, x.c)
    if x.asked and len(row) > 1:
        n = row.index(x.f.id)
        out += "⟦Previous record⟧" if n else ""
        out += f"Record {n + 1} of {len(row)}"
        out += "⟦Next record⟧" if n + 1 < len(row) else ""
    return out


def _question(x: Record) -> str:
    n = len(x.now)
    if not n:
        return f"Does this {x.noun} matter to {x.c.id}?"
    of = f"{'this part' if n == 1 else f'these {n} parts'} of {x.c.id}"
    stances = {p.stance for p in x.now}
    if len(stances) > 1:
        return f"What does this {x.noun} show for {of}?"
    return f"Does this {x.noun} {VERB[stances.pop()]} {of}?"


def _box(x: Record, page: Node) -> str:
    """The record beside the question: its words, whose they are and when."""
    r, f = x.r, x.f
    talk = _has_talk(x)
    quotes = [q for q in dict.fromkeys(p.quote.strip() for p in x.parts) if q]
    part = [q for q in quotes if q != f.words.strip()]
    words, lines = f.words, []
    if talk and len(f.words) > LONG:
        shown = next((r.raw(b) for b in page.find("div", "rc-x")), "")
        piece, whole = shown.strip("… "), fold(f.words)
        at = whole.find(piece)
        cut = at >= 0 and len(piece) > LONG // 2 and all(fold(q) in piece for q in part[:1])
        starts = shown.startswith("…") == (at > 0)
        if cut and starts and shown.endswith("…") == (at + len(piece) < len(whole)):
            words = shown
        lines.append(
            f"Shown in part: it has {len(f.words):,} characters. All of it stands in its"
            " conversation"
        )
    if part:
        lines.append(f"The label rests on these words: {listed(f'“«{q}»”' for q in part)}")
    if f.kind == "attachment":
        body = words
    else:
        body = words if f.words.strip() else ""
        files = files_of(r, f) if f.kind == "message" else ""
        body = f"{body or ('Attachment, no text.' if files else 'No text.')} {files}"
    told = [_whose(x), when(r, f) if f.kind != "contact" else "", _tier(x)]
    line = " · ".join(t for t in told if t)
    if talk:
        line += " See the messages around it" if f.kind == "call" else " See it in its conversation"
    return " ".join([body, *lines, line])


def _tier(x: Record) -> str:
    """Beside the record while nothing about it was accepted; with the decision after."""
    return "" if any(p.settled == "accepted" for p in x.parts) else x.item.tier


def _whose(x: Record) -> str:
    f, unknown = x.f, "an unknown account"
    if f.kind == "contact":
        phone = x.r.facts.phones.get(f.phone or "")
        return f"A contact saved on {phone.label if phone else 'a phone the file does not name'}"
    if f.kind == "call":
        frm = x.told(f.sender) if f.sender else unknown
        return f"From {frm} to {x.told(f.to[0]) if f.to else unknown}"
    if x.m is None:
        return "The file does not say which message it was attached to"
    file = f.kind == "attachment"
    who = x.told(x.m.sender) if x.m.sender else unknown if file else "Sender not known"
    if not x.r.facts.follows(x.m):
        who += f" · {way_said(x.m)}"
    return f"Attached to a message from {who}" if file else who


def _twice(r: PageReader, f: Fact) -> str:
    """What a record writes more than once, or names more people for than the case stores."""
    lines = (
        r.two_texts(f), r.group_call(f), r.no_side(f), r.lengths(f), r.unsent(f), r.more_to(f),
    )  # fmt: skip
    return " ".join(x for x in lines if x)


def _waits(x: Record, p: Item) -> str:
    if x.confirms(p):
        return f"{CONFIRM} Confirming it makes {x.c.id} Contradicted."
    if p.again:
        since = p.again.since
        return f"Asked again {since[0].upper()}{since[1:]} after this was decided."
    if p.reviews:  # an expert opened it again
        return "Reopened It waits for a decision again."
    if p.stance == "supports":
        return "Not reviewed It counts only if you accept it."
    return "Not reviewed It waits for your decision."


def _when(at: str) -> str:
    """When a decision was made, on this computer's clock and as the log keeps it."""
    t = datetime.fromisoformat(at)
    here = t.astimezone()
    half = "AM" if here.hour < 12 else "PM"
    return (
        f"{short(here.date())}, {here.year}, {here.hour % 12 or 12}:{here:%M:%S} {half} ·"
        f" {t.astimezone(UTC):%Y-%m-%d %H:%M:%S} UTC"
    )


def _history(p: Item, last: bool = True) -> list[tuple[str, str]]:
    """An item's decisions, the newest first: the last in a line of its own if asked for, then
    those before it."""
    told = []
    for k in range(len(p.reviews) - bool(p.again), 0, -1):
        did, by, why = said_by_expert(p, k)
        line = f"{did} by {by}{f': {why}' if why else ''}"
        if k - 1 in p.asked:  # Mabillon's own words, though the row names an examiner
            line = p.reviews[k - 1][3]
        told.append(f"{line} {_when(p.reviews[k - 1][4])}")
    if p.again and told:
        told[0] += f" {shown(p.again.then)}"
    out = [("p.rc-by", told[0])] if last and told else []
    if told[1:]:
        out += [("p.rc-by", "Before that:"), ("ol.rc-past", " ".join(told[1:]))]
    return out


def _mark(p: Item) -> str:
    return "dismissed by an expert" if p.settled == "dismissed" else tier_said(p)


def _decided(p: Item) -> str:
    """How an expert decided one part, in the words of the choice they had."""
    did = "Confirmed: it does" if p.stance == "contradicts" else "Accepted: it does"
    return f"{'Dismissed: it does not' if p.settled == 'dismissed' else did} {_mark(p)}"


def _signed(p: Item) -> list[tuple[str, str]]:
    """Why, by whom, when, and what was decided before."""
    _, by, why = said_by_expert(p)
    line = f"{by} {_when(p.reviews[-1][4])}"
    return [("p.rc-said", why), ("p.rc-by", line), *_history(p, last=False)]


def _told(parts: list[tuple[str, str]]) -> str:
    return " ".join(text for _, text in parts)


def _state(x: Record) -> tuple[str, Item | None]:
    """How the decision on the record stands, and the part whose decision is told under it: any
    of them, where they were all decided alike."""
    if not x.asked:
        out = "Labeled irrelevant It counts for nothing in the verdict"
        held = any(x.r.states.withheld(p) for p in x.parts)
        return out + ("." if held else ", and nothing waits for you here."), None
    if not x.waiting:
        yes = sum(p.settled == "accepted" for p in x.settled)
        if not x.alike:
            return f"Decided: {yes} accepted, {len(x.settled) - yes} dismissed", None
        return _decided(x.settled[0]), x.settled[0]
    if not x.alike:
        return f"{len(x.waiting)} parts wait for your decision", None
    return _waits(x, x.waiting[0]), x.waiting[0]


# ---------------------------------------------------------------- what is asked


@rule("evidence", "div.k-note")
def _held(r: PageReader, n: Node) -> object:
    """What the record writes more than once, then a model's reason that is not shown, one note for
    each part it was given for."""
    x = r.record
    held = [p for p in x.parts if r.states.withheld(p)] if x is not None else []
    notes = [b for b in r.root.find("div", "k-note")]
    k = notes.index(n)
    if x is not None and (two := _twice(r, x.f)):
        if not k:
            return r.same(n, two)
        k -= 1
    if x is None or k >= len(held):
        return GO  # no note this reader knows
    return r.same(n, f"{x.lead(held[k])}{r.withheld(held[k])}")


@rule("evidence", "form.k-ask, div.k-ask")
def _card(r: PageReader, n: Node) -> object:
    """The claim's words and what is asked of the record, part by part."""
    x = r.record
    if x is None:
        return GO
    cards = [b for b in r.root.all() if "k-ask" in b.classes]
    want: list[tuple[str, str]] = []
    if n is cards[0]:
        want = [("p.k-doc", x.c.text), ("p.k-src", _source(r, x.c))]
        edited = [("p.rc-fine", s) for s in _edited(x)]
        if x.settled and not x.waiting:
            want += [("p.rc-now", _verdict_now(x)), *edited, *_changes(x, not x.alike)]
        elif x.waiting:
            want += edited
            want += [("div.part", _part(x, p)) for p in x.waiting]
            want += [("p.rc-fine", s) for s in _meaning(x)]
            many = len(x.waiting)
            record = "Record decision" if many == 1 else f"Record {many} decisions"
            want += [("div.why", f"{REASON} {record}"), ("p.after", _next(x))]
        else:
            want += [*edited, *_aside_flag(x)]
    if x.settled and x.waiting and n is cards[-1]:
        want += [("h2", "Already decided"), ("p.rc-now", _verdict_now(x)), *_changes(x, True)]
    if x.aside and n is cards[-1]:
        want += _aside(x)
    in_order(n, r, want, "p.rc-fine, p.rc-now, div.part, summary, h2")
    return GO


def _edited(x: Record) -> list[str]:
    """What was done to the claim's words or type since its parts were made from them."""
    did = {
        "text": (" was reworded", "words"),
        "type": ("'s type was set back", "type"),
        "text and type": (" was reworded and its type set back", "words and type"),
    }.get(x.r.words.history.edited.get(x.c.id, ""))
    if did is None:
        return []
    return [
        f"The claim{did[0]} after this audit, so it needs the full audit again. The parts below"
        f" come from its earlier {did[1]}."
    ]


def _verdict_now(x: Record) -> str:
    """How the claim stands beside a decided record: as the last run left it, once a decision
    was made after it."""
    states = x.r.states
    if not states.overtaken(x.c):
        return f"{x.c.id} is now {states.label(x.c)}"
    said = states.label(x.c)
    then = "Unproven" if said in (SUPPORT, CONFIRM) else said
    return f"When the verdicts last ran, {x.c.id} was {then}"


def _changes(x: Record, each: bool) -> list[tuple[str, str]]:
    """The parts an expert decided, each with its fold to change the decision. each: they stand
    differently, or others wait, so each says how it was decided."""
    out: list[tuple[str, str]] = []
    for p in x.settled:
        own = f"{_decided(p)} {_told(_signed(p))}" if each else ""
        of = f" on part {x.parts.index(p) + 1}" if len(x.settled) > 1 else ""
        out += [
            ("div.part", f"{_words(x, p)} {own}"),
            ("summary", f"Change this decision{of}"),
            ("div.part", f"⟦Your decision⟧{_pick(p)}⟦open⟧Reopen it"),
            *(("p.rc-fine", s) for s in _counted(x, [p])),
            ("div.why", f"{REASON} Record decision"),
            (
                "p.after",
                REOPENED.format(
                    "with the next full audit"
                    if x.r.states.needs_audit(x.c)
                    else "when you re-run the verdicts"
                ),
            ),
        ]
    return out


def _source(r: PageReader, c: Claim) -> str:
    doc = r.words.paragraphs[c.paragraph].doc
    title = f" {r.words.docs[doc]}" if len(r.words.docs) > 1 else ""
    return f"The government's document{title}, {r.place_of(c.paragraph)}"


def _words(x: Record, p: Item) -> str:
    """The part, what the record shows for it, and a day off the one the claim writes."""
    note = x.r.day_note(p)  # that it holds two texts stands over the form
    return f"{x.lead(p)}{x.r.assumption_text(p.assumption)} {_shows(x, p)} {note}"


def _part(x: Record, p: Item) -> str:
    own = ""
    if not (x.alike or p.stance == "irrelevant"):
        own = f"{_waits(x, p)} {_told(_history(p))}"
    return f"{_words(x, p)} {own} {_pick(p)}"


def _pick(p: Item) -> str:
    yes, no = {
        "contradicts": ("Confirm: it does", "Dismiss: it does not"),
        "irrelevant": ("Accept", "Dismiss"),
    }.get(p.stance, ("Accept: it does", "Dismiss: it does not"))
    return f"⟦accepted⟧{yes}⟦dismissed⟧{no}"


def _meaning(x: Record) -> list[str]:
    """What accepting does where it is not support, and where the part is a count."""
    out = []
    if any(x.confirms(p) for p in x.waiting):
        out.append(
            f"Confirm it only if the {x.noun} shows that the part is wrong. Dismiss it if it does"
            " not."
        )
    if any(p.stance == "complicates" for p in x.waiting):
        out.append(
            "Accept a complication if it bears on the part without settling it. Once accepted, it"
            f" keeps {x.c.id} from becoming Supported. Dismiss it if it has no bearing."
        )
    return out + _counted(x, x.waiting)


def _counted(x: Record, some: list[Item]) -> list[str]:
    """What a decision does where the part is a count."""
    if not any(p.stance == "supports" and x.rests(p).params.get("count_op") for p in some):
        return []
    which = "This part" if len(some) == 1 else "A part of the claim"
    return [
        f"{which} is a count. Accept the {x.noun} if it is one of those counted. Dismiss it if"
        " it is not, and the count leaves it out."
    ]


def _next(x: Record) -> str:
    late = x.r.states.needs_audit(x.c)  # only an audit can give the claim its verdict
    if any(x.confirms(p) for p in x.waiting):
        if late:
            return f"Next: back to {x.c.id}. Its verdict waits for the full audit."
        return f"This re-runs the verdicts, then takes you back to {x.c.id}."
    others = {p.record for p in x.c.items if p.asks} - {x.f.id}
    states = x.r.states
    if others and x.c.id in states.waiting:
        wait = "waits" if len(others) == 1 else "wait"
        return f"Next: back to {x.c.id}, where {counted(len(others), 'more record')} {wait}."
    if late:
        return f"Next: back to {x.c.id}. Its verdict waits for the full audit."
    near = states.near_waiting(x.c)
    if k := len({"date" if is_date(g) else tuple(g[0].records) for g in near}):
        said = counted(k, "near miss", "near misses")
        return f"Next: back to {x.c.id}, with {said} to answer."
    return f"Next: back to {x.c.id}, to re-run the verdicts."


# ---- a record labeled irrelevant


def _aside_flag(x: Record) -> list[tuple[str, str]]:
    kinds = [ABOUT.get(x.rests(p).template, "") for p in x.parts]
    n = len(x.parts)
    if n > 1 and all(kinds) and len(set(kinds)) == n:
        about = f"For {'either' if n == 2 else 'any'} part: {listed(kinds)}."
        if set(kinds) == {ABOUT["sender"], ABOUT["record_time"]}:
            about = "For either part: who sent the quoted message, and when."
    else:
        said = "; ".join(x.r.assumption_text(p.assumption) for p in x.parts)
        about = f"For {'this part' if n == 1 else _all(n)}: {said}"
    ask = f"If it matters, the label is wrong. What should it be? {about}"
    pick = "⟦supports⟧Supports⟦contradicts⟧Contradicts⟦complicates⟧Complicates⟦not_sure⟧Not sure"
    return [
        ("div.part", f"{ask} {pick}"),
        ("div.why", "Note (optional) Flag this label"),
        (
            "p.after",
            f"{FLAG}{_each_part(n)} To use this {x.noun} now, name it in your note when you"
            f" confirm {x.c.id}'s verdict.",
        ),
    ]


def _all(n: int) -> str:
    return "both parts" if n == 2 else f"all {n} parts"


def _each_part(n: int) -> str:
    return f" It is kept once for each of the {n} parts." if n > 1 else ""


def _aside(x: Record) -> list[tuple[str, str]]:
    title = "Accept or dismiss it anyway"
    if x.asked:
        title = f"Labeled irrelevant to {x.which(x.aside)}: accept or dismiss it anyway"
    n = len(x.aside)
    record = "Record decision" if n == 1 else f"Record {n} decisions"
    return [
        ("summary", title),
        (
            "form>p",
            "The verdict rules do not read a record labeled irrelevant, so a decision here does"
            f" not change {x.c.id}. It is kept with your name and reason.",
        ),
        *(("div.part", _part(x, p)) for p in x.aside),
        ("div.why", f"Your reason, in one sentence {record}"),
    ]


# ---------------------------------------------------------------- what the record shows


def _shows(x: Record, p: Item) -> str:
    a, f = x.rests(p), x.f
    if f.kind not in ("message", "call") or _twice(x.r, f):
        return ""
    if a.template == ("caller" if f.kind == "call" else "sender"):
        return _shows_sender(x, a)
    if a.template == "record_time":
        return _shows_time(x.r, f)
    return _shows_counted(x, a) if a.template in COUNTS else ""


def _did(f: Fact) -> str:
    words = {"outgoing": "Sent", "incoming": "Received"}
    if f.kind == "call":
        words = {"outgoing": "Placed", "incoming": "Received", "missed": "Missed"}
    return words.get(f.direction, "Dated")


def _shows_sender(x: Record, a: Assumption) -> str:
    f, people = x.f, x.people
    verb = "Placed" if f.kind == "call" else "Sent"
    if not f.sender:
        return f"Which account {verb.lower()} it is not known."
    if not people.own(f.sender):
        return f"{verb} from {people.ident(f.sender)}. {people.tie(f.sender)}"
    phone = people.phone_of_account(f.sender)
    which = f" {people.ident(f.sender)}" if a.params.get("account_ids") else ""
    out = f"{verb} from this phone's own account{which}, {people.used(phone)}."
    if phone in people.owner:
        out += " Whose phone it is does not say who used it."
    return out


def _shows_time(r: PageReader, f: Fact) -> str:
    day = on_day(r, f)
    if day is None or f.utc is None:
        return "The file gives it no usable time."
    out = f"{_did(f)} {when(r, f)}"
    out += f", {length_words(f.seconds)} long." if f.seconds else "."
    there = f.utc.date()
    if f.raw and r.facts.offsets.get(f.id) == 0 and there != day and not f.seconds_note:
        way = "already" if there > day else "still"
        out += f" The file prints the same moment in UTC, {way} {short(there)}: {f.raw}."
    return out


def _shows_counted(x: Record, a: Assumption) -> str:
    f, w = x.f, a.params.get("window")
    if f.utc is None or not w:
        return ""
    bits = []
    start, end = utc(w["start_utc"]), utc(w["end_utc"])
    if start and end and start <= f.utc <= end:
        bits.append("inside these dates")
    elif not x.r.day_note_of(w, f):  # else it says how far
        bits.append("outside these dates")
    sides = _sides_asked(x, a)
    if len(sides) == 2 and f.sender:
        frm, to = x.people.one(f.sender), {x.people.one(i) for i in f.to}
        one, two = sides
        if (frm in one and to & two) or (frm in two and to & one):
            both = len(a.params.get("person_ids") or []) == 2
            bits.append(f"between these two {'people' if both else 'accounts'}")
    return f"{_did(f)} {when(x.r, f)}{', ' if bits else ''}{' and '.join(bits)}."


def _sides_asked(x: Record, a: Assumption) -> list[set[tuple[str, str]]]:
    """The accounts of each side a count is between: a person's are one side, the accounts and
    names it writes together another."""
    out = [x.people.of(p) for p in a.params.get("person_ids") or []]
    ids, handles = a.params.get("account_ids") or [], a.params.get("handles") or []
    if ids or handles:
        side = {x.people.one(i) for i in ids if i in x.r.facts.accounts}
        for h in handles:
            hit = {
                x.people.one(k)
                for k in x.r.facts.accounts
                if bare(h).lstrip("@").casefold()
                in {v.lstrip("@").casefold() for v in x.r.names_of(k)}
            }
            if len(hit) != 1:
                side = set()
                break
            side |= hit
        out.append(side)
    return out


# ---------------------------------------------------------------- the conversation


def _has_talk(x: Record) -> bool:
    if x.f.kind == "call":
        return len(x.r.facts.around(x.f, NEAR)) > 1
    return x.m is not None


@rule("evidence", "section.cv")
def _talk(r: PageReader, n: Node) -> object:
    """The conversation the record stands in, or the messages around a call: each row whole, the
    rows in the file's order, each day under its own heading, all that is folded counted."""
    x = r.record
    if x is None or not _has_talk(x):
        return GO
    want, lines = _around_call(x) if x.f.kind == "call" else _conversation(x)
    found = in_order(n, r, want, "p.rc-left, h3.cv-day, li.cv-m, details.cv-more>summary")
    rows = [b for b in found if b.tag == "li"]
    target = x.f if x.f.kind == "call" else x.m
    held = r.quotes.marks()
    for li, f in zip(rows, lines, strict=False):
        r.sides(li, f, target)
        if (li.attrs.get("id") == "this") != (f is target):
            r.fault("wrong text", li, "marked as the record", f.id)
        if ("left" in li.classes) != (f.id in held.left):
            r.fault("wrong text", li, "drawn as not quoted", f.id)
        for b in li.find("mark"):
            if not held.quotes_words(f.id, r.raw(b)):
                r.fault("wrong text", li, f"marked: {r.raw(b)}", "words a paragraph quotes")
    return GO


def _day_said(day: date | None) -> str:
    if day is None:
        return "No usable time"
    return f"{day:%A}, {short(day)}, {day.year}"


Want = list[tuple[str, str]]


def _conversation(x: Record) -> tuple[Want, list[Fact]]:
    r, m = x.r, x.m
    assert m is not None  # noqa: S101 - the caller asks for a message's conversation
    row = r.facts.in_thread(m.thread or "")
    day = {id(f): on_day(r, f) for f in row}
    at = row.index(m)
    a, b = max(0, at - NEAR), at + 1 + NEAR
    if a and day[id(row[a - 1])] == day[id(row[a])] != day[id(row[a + 1])]:
        a += 1  # the one message left of a folded day goes with its day
    before, near, after = row[:a], row[a:b], row[b:]
    first = max(0, at - NEAR)
    drawn = row[max(0, first - DRAWN) : b + DRAWN]
    many = len(x.members) > 2
    want: Want = [("header.cv-head", _head(x, row, drawn))]
    out: list[Fact] = []

    def rows(some: list[Fact], above: Fact | None) -> None:
        for d, of in groupby(some, key=lambda f: day[id(f)]):
            group, gap = list(of), ""
            if d is not None and above is not None and above.utc and day[id(above)] != d:
                since = pause((group[0].utc - above.utc).total_seconds())  # type: ignore[operator]
                gap = f" {since} after the message above"
            want.append(("h3.cv-day", f"{_day_said(d)}{gap}"))
            want.extend(("li.cv-m", _row(x, f, m, many, "")) for f in group)
            above = group[-1]
        out.extend(some)

    if before:
        some = before[-DRAWN:]
        want.append(("details.cv-more>summary", _more(r, "earlier", before, m)))
        want += _left(before, some, "before")
        rows(some, None)
    rows(near, before[-1] if before else None)
    if after:
        some = after[:DRAWN]
        want.append(("details.cv-more>summary", _more(r, "later", after, m)))
        rows(some, near[-1])
        want += _left(after, some, "after")
    want.append(("div.cv-foot", _foot(x, any(f.utc for f in drawn), len(row) == 1)))
    return want, out


def _left(every: list[Fact], some: list[Fact], way: str) -> Want:
    k = len(every) - len(some)
    if not k:
        return []
    return [
        (
            "p.rc-left",
            f"The nearest {len(some)} are listed. The file holds {k:,} more {way} them in this"
            " conversation.",
        )
    ]


def _more(r: PageReader, way: str, some: list[Fact], target: Fact) -> str:
    timed = [f for f in some if f.utc is not None]
    k = len(some) - len(timed)
    if timed:
        said = counted(len(timed), f"{way} message")
        if target.utc is None:
            said = counted(len(timed), "message with a time", "messages with a time")
        said += span([on_day(r, f) for f in timed])
        return said + (f", and {k:,} with no usable time" if k else "")
    if target.utc is not None:
        return counted(k, "message with no usable time", "messages with no usable time")
    side = "before" if way == "earlier" else "after"
    return counted(k, f"message listed {side} it", f"messages listed {side} it")


def _head(x: Record, row: list[Fact], drawn: list[Fact]) -> str:
    r = x.r
    title = r.facts.db.execute("SELECT title FROM threads WHERE id = ?", (row[0].thread,))
    held = f"{counted(len(row), 'message')} in {x.file}"
    if len(row) == 1:
        held = f"The only message {x.file} holds in this conversation"
    held += span([on_day(r, f) for f in row if f.utc is not None])
    own = [a for a in x.members if x.people.own(a)]
    others = [a for a in x.members if a not in own]
    named = [x.told(a, head=True) for a in x.members]
    fold_ = ""
    if len(x.members) > NAMED:
        named = [*named[: len(own)], f"{len(others):,} other accounts"]
        each = " ".join(x.told(a) for a in others)
        fold_ = f" The {len(others):,} other accounts {each}"
    who = f"{'Between' if len(named) > 1 else 'With'} {listed(named)} " if named else ""
    return (
        f"{row[0].app} conversation {title.fetchone()[0] or ''} {who}{held}{fold_}"
        f" {_key(r, row[0], drawn)}"
    )


def _key(r: PageReader, on: Fact, drawn: list[Fact]) -> str:
    out = ""
    if any(f.direction == "outgoing" and f.kind == "message" for f in drawn):
        out = "Dark: sent by this phone's own account "
    if any(f.utc for f in drawn):
        name = r.facts.zone_names.get(on.source)
        out += (
            f"Times: this phone's local time, {name}"
            if name
            else "Times: UTC, since the phone's time zone is not known"
        )
    return out


def _row(x: Record, f: Fact, target: Fact, many: bool, place: str) -> str:
    """One row: its time, who sent it, its words, what marks it, and its place in the file."""
    r, people, on = x.r, x.people, f is target
    z = r.facts.zone(f)
    clock = "No time"
    if f.utc is not None:
        t = f.utc.astimezone(z) if z else f.utc
        half = "AM" if t.hour < 12 else "PM"
        clock = f"{t.hour % 12 or 12}:{t:%M:%S} {half} {t.tzname() if z else 'UTC'}"
    who, small = "Sender not known", []
    if f.sender and people.own(f.sender):
        who = "This phone"
        small = [people.ident(f.sender), people.called(x.names(f.sender))] if on else []
    elif f.sender:
        who = people.ident(f.sender)
        small = x.names(f.sender) if on or many else []
    to: list[str] = []
    others = {a for a in x.members if not people.own(a)}
    if f.kind == "message" and f.direction == "outgoing" and (many or place):
        to = sorted(f.to) if set(f.to) != others else []
    if to:
        ids = ", ".join(people.ident(a) for a in to)
        small.append(f"to {ids if len(to) <= NAMED else counted(len(to), 'account')}")
    if f.shown_as:
        small.append(f"shown as {f.shown_as}")
    if f.kind == "message" and not r.facts.follows(f):
        small.append(way_said(f))
    marks = []
    if on:
        its = "This record is its attachment" if x.f.kind == "attachment" else "This record"
        marks.append(its)
        if x.settled and not x.waiting and x.alike:
            marks.append(_mark(x.settled[0]))
    held = r.quotes.marks()
    cited = on and x.f.kind != "attachment"  # whose words the page quotes: a file's name is none
    twice = _twice(r, f) if cited else r.two_texts(f, quoted=f.id in held.words)
    marks += [*held.said(f.id), twice]
    if place:
        marks.append(place)
    printed = f"{f.raw}{f.seconds_note}" if f.raw else "not given"
    sent = f"Sent to {', '.join(people.ident(a) for a in to)} " if to else ""
    return (
        f"⟦{r.facts.local(f)}⟧{clock} {who} {', '.join(s for s in small if s)}"
        f" {f.words if f.kind == 'call' else box_words(r, f)} {' '.join(filter(None, marks))}"
        f" {_filed_as(r, f)} UTC {stored_utc(f)} As printed {printed} {sent}{_placed(r, f)}"
        f"Record id {f.id}"
    )


def _sheet(r: PageReader, f: Fact) -> tuple[str, str] | None:
    """The sheet and row of a record of a spreadsheet report."""
    m = re.fullmatch(r"(.+)!(\d+)", f.locator)
    return (m[1], m[2]) if m and r.facts.sources[f.source].kind == "cellebrite_excel" else None


def _filed_as(r: PageReader, f: Fact) -> str:
    s = _sheet(r, f)
    return f"row {s[1]}" if s else "in the file"


def _placed(r: PageReader, f: Fact) -> str:
    return "" if _sheet(r, f) else f"Place {f.locator} "


def _around_call(x: Record) -> tuple[Want, list[Fact]]:
    r, f = x.r, x.f
    lines = r.facts.around(f, NEAR)
    near = [m for m in lines if m is not f]
    talks = len({m.thread for m in near})
    apart = " They are not one conversation." if talks > 1 else ""
    want: Want = [
        (
            "header.cv-head",
            f"Messages around this call {counted(len(near), 'message')} near this call in"
            f" {x.file}, from {counted(talks, 'conversation')}, listed by time.{apart}"
            f" {_key(r, f, near)}",
        )
    ]
    for d, of in groupby(lines, key=lambda m: on_day(r, m)):
        want.append(("h3.cv-day", _day_said(d)))
        want += [
            (
                "li.cv-m",
                _row(x, m, f, False, "" if m is f else f"In the {m.app} conversation {m.title}"),
            )
            for m in of
        ]
    want.append(("div.cv-foot", _foot(x, True)))
    return want, lines


def _foot(x: Record, timed: bool, lone: bool = False) -> str:
    sheet = _sheet(x.r, x.f) if x.f.kind != "call" else None
    out = f"observed Every message is read straight from {x.file}"
    out += f", {sheet[0]} sheet." if sheet else "."
    out += _how(x, timed)
    if lone:
        out += " Others may exist that the file does not hold."
    return f"{out} {_coverage(x)}"


def _how(x: Record, timed: bool) -> str:
    out = ""
    if timed and x.r.facts.zone(x.f) is not None:
        out = " Local times are derived from UTC and the phone's time zone."
    if x.r.facts.sources[x.f.source].kind == "cellebrite_excel":
        out += " A row number is the spreadsheet's own, not the report's # column."
    return out


def _coverage(x: Record) -> str:
    held = x.r.facts.sources[x.f.source].fidelity
    if held == "curated_report":
        return (
            f"{x.file} is a curated report: whoever made it chose which records went in, so a"
            " message missing here may have been left out."
        )
    if held == "full_extraction":
        return (
            f"{x.file} is recorded as a full extraction. A message missing here was not in what it"
            " read, which does not say that it was never sent."
        )
    return (
        f"Nothing says whether {x.file} holds every record of the phone, so a message missing here"
        " may have been left out."
    )


# ---------------------------------------------------------------- what is known of the record


@rule("evidence", "section.rc-about")
def _about(r: PageReader, n: Node) -> object:
    x = r.record
    if x is None:
        return GO
    want: Want = [("h2", f"About this {x.noun}")]
    alone = not _has_talk(x)
    if alone:
        want.append(("div.k-limit", _alone(x)))
    want.append(("dl.k-facts", " ".join(f"{name} {what}" for name, what in _facts(x))))
    how = _how(x, x.f.utc is not None) if alone else ""
    if how:
        want.append(("section.rc-about>p.rc-fine", how))
    if x.asked:
        want.append(("div.k-folds", _flag_fold(x)))
    in_order(n, r, want, "section.rc-about>p.rc-fine, div.k-limit, div.k-folds")
    return GO


def _alone(x: Record) -> str:
    if x.f.kind == "contact":
        return "A contact has no conversation, and Mabillon reads no time for it."
    if x.f.kind == "call":
        return f"{x.file} holds no message near this call. {_coverage(x)}"
    return "The case holds no conversation for this record."


def _facts(x: Record) -> list[tuple[str, str]]:
    r, f, people = x.r, x.f, x.people
    out = []
    if f.phone:
        who = people.owner.get(f.phone)
        used = (
            f"Used by {r.facts.people[who]}, by the phone-owner stipulation"
            if who
            else "No phone-owner stipulation says whose phone it is. Who used each phone"
        )
        out.append(("Phone", f"{r.facts.phones[f.phone].label} {used}"))
    if f.kind == "call":
        out += [("From", _side(x, [f.sender] if f.sender else [])), ("To", _side(x, f.to))]
        length = "Not given" if f.seconds is None else length_words(f.seconds)
        out.append(("Length", TWO_LENGTHS if f.two_lengths else length))
    elif x.m is not None:
        sent = ("Sent by", _side(x, [x.m.sender] if x.m.sender else []))
        got = ("Sent to", _side(x, sorted(x.m.to)))
        out += {"outgoing": [got], "incoming": [sent]}.get(x.m.direction, [sent, got])
    if f.kind == "contact":
        out.append(("Saved as", f.name or "The file gives it no name"))
        out.append(("Number or account", f.ident))
    if f.kind == "attachment":
        mime, sha = r.facts.db.execute(
            "SELECT mime_type, sha256 FROM attachments WHERE id = ?", (f.id,)
        ).fetchone()
        out.append(("File type", f"{mime or 'Type not given'}{f' SHA-256 {sha}' if sha else ''}"))
    out.append(("In the file", _filed(x)))
    if f.kind == "message" and (quoted := r.quotes.marks().quoted_in(f.id)):
        out.append(("Quoted in", quoted))
    return [*out, ("Label", _label(x)), ("Other claims", _others(x))]


def _side(x: Record, ids: list[str]) -> str:
    if not ids:
        return "Not known Mabillon could not read it from the file"
    if len(ids) > 1:
        each = ", ".join(x.people.ident(a) for a in ids)
        return f"{counted(len(ids), 'account')} {each}"
    called = x.people.called(x.names(ids[0]))
    line = x.people.ident(ids[0]) + (f", {called}" if called else "")
    if x.people.own(ids[0]):
        return f"{line} This phone's own account"
    return f"{line} {x.people.tie(ids[0])} People and accounts"


def _filed(x: Record) -> str:
    r, f = x.r, x.f
    sheet = _sheet(r, f)
    out = [f"{x.file}, {sheet[0]} sheet, row {sheet[1]}" if sheet else f"{x.file}, at {f.locator}"]
    if f.kind != "contact":
        time = "no usable time" if f.raw else "no time given"
        time = stored_utc(f) if f.utc else time
        out.append(
            f"Its message: {time}" if f.kind == "attachment" else time[:1].upper() + time[1:]
        )
        if f.raw:
            out.append(f"Printed {f.raw}{f.seconds_note}")
        elif f.utc:
            out.append("The time as the file prints it is not kept")
        if f.side is not None:
            what, stored, raw = f.side
            out.append(f"Stored {what} {stored}{f', source wrote {raw}' if raw else ''}")
    out.append(f"Record id {f.id}")
    if f.kind == "attachment" and x.m is not None:
        out.append(f"Its message's record id {x.m.id}")
    notice = str((r.words.coverage.get(f.source, {}).get("format_check") or {}).get("notice", ""))
    if notice.startswith("Untested"):
        out.append("Untested export format: check it against the source tool.")
    return " ".join(out)


def _label(x: Record) -> str:
    r = x.r
    by: dict[str, list[Item]] = {}
    for p in x.parts:
        by.setdefault(p.stance, []).append(p)
    if len(by) == 1:
        out = x.parts[0].stance + (f", for {_all(len(x.parts))}" if len(x.parts) > 1 else "")
    else:
        out = "; ".join(f"{s}, for {x.which(some)}" for s, some in by.items())
    if x.waiting:
        out += ". A proposal until you decide."
    lines = list(dict.fromkeys(f"{_labeled(r, p)}." for p in x.parts))
    if not x.asked:
        lines += [
            f"The reason given with it (inferred): “{t}”"
            for t in dict.fromkeys(p.rationale for p in x.parts if not r.states.withheld(p))
        ]
    for mark, on in (
        ("Needs expert review", [p for p in x.parts if r.states.withheld(p)]),
        ("Found by the challenge step", [p for p in x.parts if p.id in r.words.challenged]),
    ):
        if on:
            lines.append(mark + (f", for {x.which(on)}" if len(on) < len(x.parts) else ""))
    return " ".join([out, *lines])


def _labeled(r: PageReader, p: Item) -> str:
    return re.split(r"\. Model rationale|\.$", r.label_note(p))[0]


def _others(x: Record) -> str:
    """What other claims do with the record, the strongest use of each."""
    r, rid = x.r, x.f.id
    uses: dict[str, tuple[int, str]] = {}
    lines: list[tuple[int, str]] = []
    for i in r.words.order:
        c = r.words.claims[i]
        if c is x.c:
            continue
        for p in c.items:
            if p.record != rid:
                continue
            how = {
                "supports": "as support for",
                "contradicts": "as a contradiction of",
                "complicates": "as a complication of",
            }.get(p.stance)
            place, did = {
                "accepted": (1, "Accepted by an expert"),
                "dismissed": (6, "Dismissed by an expert"),
            }.get(p.settled or "", (4, "Waits for a decision"))
            use = (place, f"{did} {how}") if how else (9, "Labeled irrelevant to")
            uses[i] = min(use, uses.get(i, use))
    cites = []
    for i in r.words.order:
        c = r.words.claims[i]
        if c is x.c or c.verdict is None or c.verdict.verdict != "contradicted" or c.verdict.note:
            continue
        cites += [
            (k.id, i, k.records)
            for k in c.checks
            if k.outcome == "fail" and rid in k.records and r.words.assumptions[k.assumption].core
        ]
    for _id, i, ids in sorted(cites):
        noun = "message" if all(k.startswith("msg:") for k in ids) else "record"
        which = f"One of the {len(ids):,} {noun}s" if len(ids) > 1 else f"The one {noun}"
        lines.append((5, f"{which} cited by the check that contradicts {i}"))
    for use in sorted(set(uses.values())):
        of = sorted((i for i, u in uses.items() if u == use), key=by_name)
        lines.append((use[0], f"{use[1]} {listed(of)}"))
    said = [t for _, t in sorted(lines, key=lambda t: t[0])]
    if not said:
        return "None in this audit"
    return " ".join([said[0], ". ".join(said[1:])])


def _flag_fold(x: Record) -> str:
    """The reason given with each label, and the form that flags a wrong one."""
    r = x.r
    by: dict[str, list[Item]] = {}
    for p in x.parts:
        by.setdefault(p.stance, []).append(p)
    out = ["Where the label comes from, and how to flag a wrong one"]
    for stance, some in by.items():
        if len(by) > 1:
            out.append(f"Labeled {stance}, for {x.which(some)}")
        given: dict[str, list[Item]] = {}
        for p in some:
            held = "The reason given with the label is withheld: the note above the form says why."
            if r.states.withheld(p) is None:
                held = f"The reason given with the label (tier: inferred): “{p.rationale}”"
            given.setdefault(held, []).append(p)
        for words, of in given.items():
            out.append(words if len(given) == 1 else f"For {x.which(of)}. {words}")
        pick = "⟦not_sure⟧Not sure" + "".join(
            f"⟦{s}⟧{s.capitalize()}"
            for s in ("supports", "contradicts", "complicates", "irrelevant")
            if s != stance
        )
        out.append(
            f"If the label is wrong, it should be: {pick} Note (optional) Flag this label {FLAG}"
            f"{_each_part(len(some))}"
        )
    return " ".join(out)
