"""What an examiner has decided on a claim, as its page shows it after a review: the records under
"Already decided", each with every part it was judged for, who decided it and why, and the
accepted ones shown beside the claim once nothing waits.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
Only an expert's decisions are read. Counsel's and the AI reviewer's words stay unread and fail.
"""

from __future__ import annotations

from eval.fidelity.case_log import person
from eval.fidelity.case_words import Assumption, Claim, Item, shown
from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import PageReader, fold, rule

ACCEPT = "⟦Reason⟧⟦accepted⟧Accept⟦dismissed⟧Dismiss"
OWN_PAGE = "Open this item on its own page, with more of the conversation"
STANCES = ("supports", "contradicts", "complicates", "irrelevant")
DID = {"accepted": "Accepted", "dismissed": "Dismissed", "open": "Reopened"}
NOT_TAUGHT = "(a review this tracer cannot read)"


def decided(c: Claim) -> list[Item]:
    return [x for x in c.items if x.bears and x.settled is not None]


def accepted(c: Claim) -> list[Item]:
    """What the page shows beside the claim once no record of it waits."""
    return [] if any(x.asks for x in c.items) else [x for x in c.items if x.settled == "accepted"]


def said_by_expert(it: Item, k: int = 0) -> tuple[str, str, str]:
    """The last word on a record, or its k-th from the first: what was done, by whom, and the
    reason as it was typed."""
    kind, by, status, reason, _ = it.reviews[k - 1] if it.reviews else ("", "", "", "", "")
    if kind != "expert" or status not in DID:
        return NOT_TAUGHT, "", ""
    return DID[status], person(by), f"“{shown(reason)}”" if reason.strip() else ""


def before_again(it: Item) -> str:
    """The decision an audit asks for again: "Dana Reyes accepted"."""
    did, by, _ = said_by_expert(it, len(it.reviews) - 1)
    return f"{by} {did.lower()}"


def review_line(it: Item) -> str:
    if it.again:
        why = said_by_expert(it, len(it.reviews) - 1)[2]
        return (
            f"Review: Asked again, because {it.again.since} after {before_again(it)} this: {why}"
            f" {shown(it.again.then)}"
        )
    did, by, why = said_by_expert(it)
    return f"Review: {did} by {by}{f': {why}' if why else ''}"


def tier_said(it: Item) -> str:
    return "confirmed: accepted by an expert" if it.settled == "accepted" else it.tier


def flag_form(it: Item) -> str:
    """What a label can be said to be instead: anything but what it is."""
    others = "".join(f"⟦{x}⟧{x.capitalize()}" for x in STANCES if x != it.stance)
    return f"It should be ⟦not_sure⟧Not sure{others}⟦Note (optional)⟧Save flag"


def acts_on(r: PageReader, n: Node, name: str, ids: set[str]) -> None:
    """A form decides the record it stands under, and no other."""
    for x in n.find("input"):
        if x.attrs.get("name") == name and x.attrs.get("value", "") not in ids:
            r.fault("wrong text", n, f"a form for {x.attrs.get('value', '')}", " ".join(ids))


def row(r: PageReader, it: Item, k: int, part: str, quoted: bool) -> str:
    """One part a record was judged for: the label, who decided it and why, and the record as
    it was exported."""
    f = r.facts.recs[it.record]
    did, by, why = said_by_expert(it)
    held, note = r.withheld(it), r.label_note(it)
    words = [
        f"{k}{part}",
        f"{it.stance}{tier_said(it)}{'needs expert review' if held else ''}",
        f"Quoted: {it.quote}" if quoted else "",
        r.beside(it),
        held or "",
        f"{did} by an expert: {by}",
        "Reason and details",
        why,
        f"Change your decision {ACCEPT}⟦open⟧Reopen",
        "Exported values and model note",
        r.facts.record_line(f, it.quote),
        r.exported_fold(it, f),
        f"{note.split('. ')[0]}." if held else note,
        OWN_PAGE,
        f"Flag this label {flag_form(it)}",
    ]
    return " ".join(x for x in words if x)


@rule("claim", "section.decided")
def _decided(r: PageReader, n: Node) -> object:
    """Every record an examiner decided, once, with a row for each part it was judged for."""
    c = r.claim
    assert c is not None  # noqa: S101 - a claim page is read with its claim
    items = decided(c)
    of: dict[str, list[Item]] = {}
    for x in items:
        of.setdefault(x.record, []).append(x)
    parts = {x.assumption for x in items}
    alone = len(items) > 1 and len(parts) == 1  # one part for them all is said once, above
    r.hold(
        n,
        [
            (
                "section>div.h2row",
                f"Already decided{count(items, 'item')} on {count(of, 'record')}",
            ),
            (
                "section>p.d-part",
                f"All {len(items)} judged for: {r.assumption_text(items[0].assumption)}"
                if alone
                else None,
            ),
        ],
    )
    cards = n.find("div", "d-card")
    there: list[str] = []
    for card in cards:
        ids = [x.attrs.get("id", "") for ol in card.find("ol", "d-rows") for x in ol.find("li")]
        ids = [i for i in ids if i]
        there += ids
        first = r.words.items.get(ids[0]) if ids else None
        group = of.get(first.record, []) if first is not None else []
        if not group or sorted(ids) != sorted(x.id for x in group):
            r.fault("wrong text", card, " ".join(ids), "one record's decided items, each once")
            continue
        _record(r, card, group[0], len({x.quote.strip() for x in group}) == 1)
        rows = [x for ol in card.find("ol", "d-rows") for x in ol.find("li") if x.attrs.get("id")]
        for k, (li, i) in enumerate(zip(rows, ids, strict=True), 1):
            it = r.words.items[i]
            said = "" if alone else r.assumption_text(it.assumption)
            r.same(li, row(r, it, k, said, len({x.quote.strip() for x in group}) > 1))
            acts_on(r, li, "id", {i})
            acts_on(r, li, "evidence", {i})
            if [y for a in li.find("a") for y in r.opens(a)] != [i]:
                r.fault("wrong text", li, "a link to another item", i)
        r.whole(card)
    for x in items:
        if there.count(x.id) != 1:
            r.fault("missing text", n, "", f"one row for {x.id}")
    r.shell(n)
    return None


def _record(r: PageReader, card: Node, it: Item, quote: bool) -> None:
    """The record a card is about: its words, its facts and the messages beside it."""
    f = r.facts.recs[it.record]
    lines = r.facts.around(f, 1)
    target = r.facts.recs[f.carrier] if f.carrier else f
    is_msg = f.kind == "message"
    part = is_msg and r.body(target).strip() != it.quote.strip()
    beside = sum(x is not target for x in lines) if len(lines) >= 2 else 0
    top = card.one("div", "d-rec")
    if top is None:
        r.fault("missing text", card, "", f"the record {it.record}")
        return
    r.hold(
        top,
        [
            ("p.ev-q", f"{'Quoted: ' * part}{it.quote}" if quote else None),
            ("p.ev-rec", r.facts.record_line(f, it.quote)),
            ("summary", f"The messages around it ({beside})" if beside else None),
        ],
    )
    r.messages(top, lines if beside else [], target, is_msg)
    r.rest(top)


def count(of: list | dict, word: str) -> str:
    return f"{len(of)} {word}{'' if len(of) == 1 else 's'}"


def part_state(c: Claim, a: Assumption, answered: set[str], overtaken: bool) -> tuple[str, str]:
    """The state of one line of "What has to be true", and how it is drawn."""
    v = c.verdict
    assert v is not None  # noqa: S101 - the caller has one
    cited = set(v.cited.get("checks", ()))
    on = [x for x in c.checks if x.assumption == a.id and x.id in cited]
    if overtaken:
        return "Not current", "na"
    if a.id not in v.coverage:  # the rules weigh only what has to be true
        return "Not computed", "na"
    covered, tier = v.coverage[a.id]
    if v.verdict == "contradicted" and v.note is None and any(x.id in answered for x in on):
        return "Wrong, as an expert confirmed", "con"
    if covered:
        return f"Records found ({(tier or '?').replace('_', ' ')})", "ok"
    if any(x.outcome == "fail" for x in on):
        return "Contradicted by the records", "con"
    return "Not established", "no"


def empty(n: int) -> str:
    """What stands where the records to decide would, when none is left."""
    listed = f"{n} item{' is' if n == 1 else 's are'} listed under Already decided."
    return fold(f"No evidence item to decide. {listed if n else ''}")
