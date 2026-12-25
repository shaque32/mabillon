"""One evidence item's own page, read whole: the card, the conversation around it, its history.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

from eval.fidelity.case_facts import Fact
from eval.fidelity.case_words import Item
from eval.fidelity.page_tree import Node, fold
from eval.fidelity.read_words import GO, PageReader, bare, rule

WINDOW = 10  # messages either side of the record on this page


def _item(r: PageReader) -> Item | None:
    """The item the page is for: the one its claim link opens again."""
    a = next((x for p in r.root.find("p", "ev-of") for x in p.find("a")), None)
    q = r.query(a) if a is not None else {}
    return r.words.items.get(q.get("item", [""])[0])


@rule("evidence", "div.pg-evidence")
def _page(r: PageReader, n: Node) -> object:
    it = _item(r)
    f = r.facts.recs.get(it.record) if it is not None else None
    if it is None or f is None or (f.source, f.locator) != (it.source, it.locator):
        r.fault("wrong text", n, "an evidence page", "a stored item and its record")
        return GO
    c = next(c for c in r.words.claims.values() if it in c.items)
    box = next(iter(n.find("div", "item")), n)
    if box.attrs.get("id") != it.id:
        r.fault("wrong text", box, box.attrs.get("id", ""), it.id)
    held = r.withheld(it)
    note = r.label_note(it)
    if held is not None:
        note = note.split(". ")[0] + "."
    r.hold(
        n,
        [
            ("p.ev-of", f"Claim {c.id}. Assumption: {r.assumption_text(it.assumption)}"),
            ("div.ev-tags", f"{it.stance}{it.tier}{'needs expert review' if held else ''}"),
            ("div.item>blockquote", it.quote),
            ("p.ev-rec", r.facts.record_line(f, it.quote)),
            ("p.ev-review", "Review: Not reviewed"),
        ],
    )
    more = next(iter(box.find("details", "more")), None)
    if more is None:
        r.fault("missing text", box, "", "the exported values")
    else:
        r.same(more, f"Exported values and model note {r.exported_fold(it, f)} {note}")
    lines = r.facts.around(f, WINDOW)
    target = r.facts.recs[f.carrier] if f.carrier else f
    if f.kind != "contact":
        _thread(r, n, lines, target)
    want = r.times_note([f, *lines])
    r.hold(n, [("p.cited-note", want or None)])
    if f.kind == "contact":
        r.each(
            n,
            [x for box in n.find("div", "thread") for x in box.find("div", "msg")],
            [
                fold(
                    f"⟦none⟧contact list · direction none [contact] {f.words} This recordno"
                    f" time in source"
                )
            ],
        )
    elif not lines and "No surrounding messages for this kind of record." not in r.said(n):
        r.fault("missing text", n, "", "No surrounding messages for this kind of record.")
    return GO


def _thread(r: PageReader, n: Node, lines: list[Fact], target: Fact) -> None:
    """The messages around the record, in order, each whole. A sender is said again only when
    the account on that side changes, and always on the record itself."""
    found = [x for box in n.find("div", "thread") for x in box.find("div", "msg")]
    last: dict[bool, tuple[str, str, str]] = {}
    want = []
    for f, to in r.turns(lines):
        who = r.account_words(f) + (" (this phone)" if f.own else "")
        side = f.direction == "outgoing"
        plain = f.direction in ("incoming", "outgoing")
        key = (who, to, f.direction)
        again = last.get(side) == key and plain and f is not target
        last[side] = key
        head = f"⟦{f.direction}⟧{who}{f' to {to}' if to else ''}"
        if not plain:
            head += f" · direction {f.direction}"
        mark = "This record" if f is target else ""
        want.append(fold(f"{'' if again else head} {r.body(f)} {mark}{r.facts.stamp(f)}"))
    for li, f in zip(found, lines, strict=False):
        r.sides(li, f, target)
    r.each(n, found, want)


@rule("evidence", "div.v-held")
def _held(r: PageReader, n: Node) -> object:
    it = _item(r)
    return r.same(n, r.withheld(it) or "") if it is not None else GO


@rule("evidence", "div.item>p")
def _rationale(r: PageReader, n: Node) -> object:
    """The notice that stands for a rationale Mabillon does not print."""
    it = _item(r)
    held = r.withheld(it) if it is not None else None
    if held is None or id(n) in r.done or not r.said(n).startswith("Rationale withheld"):
        return GO
    if not bare(held).startswith(r.said(n)):
        r.fault("wrong text", n, r.said(n), bare(held))
    r.whole(n)
    return None
