"""The Claims page, read whole: the headline, the verdict bar, every card and every row.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

from collections import Counter

from eval.fidelity.case_words import Claim
from eval.fidelity.claim_state import OWNER_ONLY, UNTESTED, plural
from eval.fidelity.page_tree import Node
from eval.fidelity.read_words import GO, PageReader, bare, rule

GROUPS = {"con": "Contradicted", "unp": "Unproven", "sup": "Supported", "not": "Not audited"}


def group_of(r: PageReader, c: Claim) -> str:
    v = c.verdict
    if v is None:
        return "not"
    return {"contradicted": "con", "supported": "sup"}.get(v.verdict, "unp")


def pill(r: PageReader, c: Claim) -> list[str]:
    """The verdict in the queue's words, then what it rests on or what is not established."""
    label = r.states.label(c)
    out = {
        "Supported (expert-confirmed)": ["Supported", "expert-confirmed"],
        "Supported by the records (code checks)": ["Supported", "code checks", "not confirmed"],
        UNTESTED: ["Unproven", "not tested", "no record was searched"],
    }.get(label, [label])
    v = c.verdict
    if v is not None and v.verdict == "contradicted" and v.note is None:
        # a failed check the verdict does not cite is not its reason
        if any(k.outcome == "fail" and k.id in v.cited.get("checks", ()) for k in c.checks):
            out.append("records check failed")
    return out + [topic for topic, _ in r.states.gap_lines(c)]


def chips(r: PageReader, c: Claim) -> str:
    """What waits on the expert, as counts."""
    s, out = r.states, []
    if s.untested(c):
        out.append("Check this claim yourself")
    if held := sum(s.withheld(x) is not None for x in c.items if x.stance != "irrelevant"):
        out.append(f"{held} {'rationale' if held == 1 else 'rationales'} withheld")
    if confirm := s.to_confirm(c):
        out.append(f"{confirm} to confirm")
    if near := len(s.near_waiting(c)):
        out.append(f"{near} near {'miss' if near == 1 else 'misses'} to answer")
    if waits := sum(x.stance != "irrelevant" for x in c.items) - confirm:
        out.append(f"{waits} {'item' if waits == 1 else 'items'} not reviewed")
    if any(t == OWNER_ONLY[1] for _, t in s.needs(c)):
        out.append("Check who used the phone")
    return "".join(dict.fromkeys(out))


def groups(r: PageReader) -> dict[str, list[Claim]]:
    out: dict[str, list[Claim]] = {g: [] for g in GROUPS}
    waits = {i: k for k, i in enumerate(r.states.waiting)}
    claims = [r.words.claims[i] for i in r.words.order]
    for c in sorted(claims, key=lambda c: waits.get(c.id, len(waits))):
        out[group_of(r, c)].append(c)
    return out


def _count(n: int) -> str:
    return plural(n, "claim")


@rule("claims", "header.hero")
def _head(r: PageReader, n: Node) -> object:
    """What waits on the expert. Pages drawn before #373 put it in a box, under the number of
    claims."""
    boxed = any(isinstance(k, Node) and k.tag == "div" for k in n.kids)
    n_ = len(r.states.waiting)
    head = f"{_count(n_)} need{'' if n_ > 1 else 's'} you" if n_ else "Nothing waits on you"
    return r.hold(n, [("p.total", _count(len(r.words.order)) if boxed else None), ("h1", head)])


@rule("claims", "section.tally")
def _tally(r: PageReader, n: Node) -> object:
    """The bar: one piece a claim, each with its verdict; the legend counts them."""
    by = groups(r)
    waits = set(r.states.waiting)
    said, bar, legend, none = [], [], [], []
    for g, name in GROUPS.items():
        split = sum(r.states.untested(c) for c in by[g])
        sub = f"{split} not tested" if split else ""
        if g == "sup" and by[g] and all(pill(r, c)[1:2] == ["code checks"] for c in by[g]):
            sub = f"{len(by[g])} code checks"
        if by[g]:
            said.append(f"{len(by[g])} {name}" + (f" ({sub})" if sub else ""))
            legend.append(f"{len(by[g])}{name}{sub}")
        elif g != "not":
            none.append(f"0{name}")
        for c in by[g]:
            you = ", needs you" if c.id in waits else ""
            bar.append(f"⟦{c.id} · {', '.join(pill(r, c))}{you}⟧")
    total = f"⟦{_count(len(r.words.order))} by verdict: {'; '.join(said)}⟧"
    return r.same(
        n, f"⟦Verdicts⟧{total}{''.join(bar)}⟦Claims by verdict⟧{''.join(legend)}{''.join(none)}"
    )


@rule("claims", "section#you")
def _you(r: PageReader, n: Node) -> object:
    """Every claim that waits, as a card, the most urgent first."""
    found = n.find("li", "ncard")
    ids = [x.attrs.get("id", "").removeprefix("need-") for x in found]
    if ids != r.states.waiting:
        r.fault("wrong text", n, " ".join(ids), " ".join(r.states.waiting))
    r.hold(n, [("div.ghead", f"Needs you{len(r.states.waiting)}")])
    for li, cid in zip(found, ids, strict=True):
        c = r.words.claims.get(cid)
        if c is None:
            r.same(li, "")
            continue
        lines = [t for p, t in r.states.needs(c) if p < 6]
        lines += [f"{k} {t}" for k, t in r.states.gap_lines(c)]
        r.same(
            li,
            f"{cid}{r.place_of(c.paragraph)} {c.text} {''.join(pill(r, c))} {chips(r, c)}"
            f" What to do: {cid} {' '.join(lines)} ⟦Review {cid}⟧Review",
        )
        for a in li.find("a"):
            if r.opens(a) != [cid]:
                r.fault("wrong text", a, a.attrs.get("href", ""), f"the page of {cid}")
    return GO


@rule("claims", "section.group")
def _group(r: PageReader, n: Node) -> object:
    """A verdict's claims: its count, a row for each that waits for nobody, and the names of
    those above."""
    g = n.attrs.get("id", "")
    mine = groups(r).get(g, [])
    waits = set(r.states.waiting)
    ours = {c.id for c in mine}
    above = [i for i in r.states.waiting if i in ours]
    rows = [c for c in mine if c.id not in waits]
    tail = ""
    if above:
        names = f"{', '.join(above[:-1])} and {above[-1]}" if len(above) > 1 else above[0]
        tail = f"{names} {'is' if len(above) == 1 else 'are'} above"
    if g == "sup":
        kinds = Counter(pill(r, c)[1] if len(pill(r, c)) > 1 else "" for c in mine)
        if set(kinds) != {"code checks"}:
            return GO  # no other kind of support is known here: it stays unread
        few = f": {', '.join(c.id for c in mine)}" if len(mine) <= 6 else ""
        tail = f"{len(mine)} code checks, not confirmed{few}{tail}"
        if rows:
            tail += f"Show {_count(len(rows))}Hide"
    r.hold(n, [("div.ghead" if n.one("div", "ghead") else "summary.ghead",
                f"{GROUPS.get(g, '')}{len(mine)}{tail}")])  # fmt: skip
    found = [x for u in n.find("ul", "ledger") for x in u.find("li")]
    want = []
    for c in rows:
        page, para = r.place_of(c.paragraph).removeprefix("page ").split(", paragraph ")
        want.append(
            f"{c.id} {c.text} {''.join(pill(r, c))}p. {page} ¶ {para}{r.place_of(c.paragraph)}"
        )
    r.each(n, found, want)
    for li, c in zip(found, rows, strict=False):
        for a in li.find("a"):
            if r.opens(a) != [c.id]:
                r.fault("wrong text", a, bare(a.attrs.get("href", "")), f"the page of {c.id}")
    return GO
