"""The Claims page, read whole: the headline, the verdict bar, every card and every row.

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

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
        UNTESTED: ["Unproven", "not tested", "no check settles it"],
    }.get(label, [label])
    v = c.verdict
    if v is not None and v.verdict == "contradicted" and v.note is None:
        # a failed check the verdict does not cite is not its reason
        if any(k.outcome == "fail" and k.id in v.cited.get("checks", ()) for k in c.checks):
            out.append("records check failed")
        cited = {i for ids in v.cited.values() for i in ids}
        if any(k.id in cited for g in r.states.near(c) for k in g):
            out.append("near miss confirmed by an expert")
        if any(x.id in cited and x.settled == "accepted" for x in c.items):
            out.append("expert-accepted records")
    return out + [topic for topic, _ in r.states.gap_lines(c)]


def chips(r: PageReader, c: Claim) -> str:
    """What waits on the expert, as counts."""
    s, out = r.states, []
    if edited := r.words.history.edited.get(c.id):
        out.append(f"Claim {edited} changed: run the full audit again")
    if s.untested(c):
        out.append("Check this claim yourself")
    if held := sum(s.unread(x) for x in c.items):
        out.append(f"{held} {'rationale' if held == 1 else 'rationales'} withheld")
    if confirm := s.to_confirm(c):
        out.append(f"{confirm} to confirm")
    if near := len(s.near_waiting(c)):
        out.append(f"{near} near {'miss' if near == 1 else 'misses'} to answer")
    if waits := sum(x.asks for x in c.items) - confirm:
        out.append(f"{waits} {'item' if waits == 1 else 'items'} not reviewed")
    if any(t == OWNER_ONLY[1] for _, t in s.needs(c)):
        out.append("Check who used the phone")
    if s.overtaken(c) and c.id not in r.words.history.edited:
        if s.decided_since(c) or s.not_current(c):
            out.append(f"Waits on {'a new audit' if s.needs_audit(c) else 'a re-run'}")
    out = list(dict.fromkeys(out))
    if no := sum(x.bears and x.settled == "dismissed" for x in c.items):
        out.append(f"{no} dismissed")
    return "".join(out)


BASIS = ("expert-confirmed", "code checks")  # what support can rest on, strongest first


def splits(r: PageReader, g: str, claims: list[Claim], named: bool = False) -> list[str]:
    """How a verdict's count splits: what its support rests on, the verdicts an examiner gave in
    place of the rules' own, those nothing tested, those something changed under."""
    ruled = [c for c in claims if c.verdict is not None and c.verdict.note is None]
    out = []
    for words in BASIS if g == "sup" else ():
        of = [c for c in ruled if pill(r, c)[1:2] == [words]]
        if words == BASIS[0]:  # an examiner's word on a verdict something changed under since
            old = [c for c in of if r.states.overtaken(c)]
            of = [c for c in of if c not in old]
            out += [f"{len(old)} {words} before a later change, not current"] if old else []
        few = f": {', '.join(c.id for c in of)}" if len(of) <= 6 else ""
        more = f", not confirmed{few}" if named and words != BASIS[0] else ""
        out += [f"{len(of)} {words}{more}"] if of else []
    if own := sum(c.verdict is not None for c in claims) - len(ruled):
        out.append(f"{own} expert override")
    if none := sum(r.states.untested(c) for c in claims):
        out.append(f"{none} not tested")
    if late := sum(map(r.states.not_current, claims)):
        out.append(f"{late} not current")
    return out


def groups(r: PageReader) -> dict[str, list[Claim]]:
    out: dict[str, list[Claim]] = {g: [] for g in GROUPS}
    waits = {i: k for k, i in enumerate(r.states.waiting)}
    claims = [r.words.claims[i] for i in r.words.order]
    # a claim whose verdict an examiner has yet to sign stands before one that is done
    for c in sorted(claims, key=lambda c: (waits.get(c.id, len(waits)), r.states.priority(c))):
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


def confirmed(r: PageReader, c: Claim) -> bool:
    return pill(r, c)[1:2] == [BASIS[0]] and not r.states.overtaken(c)


@rule("claims", "section.tally")
def _tally(r: PageReader, n: Node) -> object:
    """The bar: one piece a claim, each with its verdict; the legend counts them."""
    by = groups(r)
    waits = set(r.states.waiting)
    said, bar, legend, none = [], [], [], []
    for g, name in GROUPS.items():
        some = splits(r, g, by[g])
        if by[g]:
            said.append(f"{len(by[g])} {name}" + (f" ({', '.join(some)})" if some else ""))
            legend.append(f"{len(by[g])}{name}{''.join(some)}")
        elif g != "not":
            none.append(f"0{name}")
        # the bar: what waits first, support an examiner confirmed last
        for c in sorted(by[g], key=lambda c: (c.id not in waits, confirmed(r, c))):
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
        kinds = {tuple(pill(r, c)[1:2]) for c in mine if c.verdict and c.verdict.note is None}
        if not kinds <= {(x,) for x in BASIS}:
            return GO  # no other kind of support is known here: it stays unread
        tail = "".join(splits(r, g, mine, named=True)) + tail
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
