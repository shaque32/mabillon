"""The claim page, read whole: what each line, card, check and lead must say (read_words.py).

Part of the citation tracer (trace_citations.py); imports nothing from core/ or ui/ on purpose.
"""

from __future__ import annotations

import re
from collections import Counter

from eval.fidelity import no_answers
from eval.fidelity.case_log import person
from eval.fidelity.case_words import Assumption, Check, Claim, as_written, shown
from eval.fidelity.claim_state import CONFIRM, TOPIC
from eval.fidelity.near_misses import TITLE, asked
from eval.fidelity.page_tree import Node
from eval.fidelity.read_decided import (
    accepted,
    acts_on,
    decided,
    empty,
    part_state,
    review_line,
    tier_said,
)
from eval.fidelity.read_words import GO, PageReader, bare, fits, rule, steps

# ---------------------------------------------------------------- the claim page


@rule("claim", "article.v-item")
def _card(r: PageReader, n: Node) -> object:
    """One evidence item's card: every line of it is its item's and its record's."""
    cards = n.parent.find("article", "v-item") if n.parent is not None else [n]
    k, of = cards.index(n) + 1, len(cards)
    done = accepted(r.claim) if r.claim is not None else []  # shown once nothing waits
    it = done[k - 1] if k <= len(done) else r.words.items.get(n.attrs.get("id", ""))
    if it is None or r.claim is None or it not in r.claim.items:
        r.fault("wrong text", n, "a card for no stored item", n.attrs.get("id", ""))
        return GO
    f = r.facts.recs.get(it.record)
    if f is None or (f.source, f.locator) != (it.source, it.locator):
        r.fault("wrong text", n, f"{it.source} {it.locator}", f"the place of {it.record}")
        return GO
    is_msg = f.kind == "message"
    lines = r.facts.around(f, 1)
    drawn = len(lines) >= 2
    target = r.facts.recs[f.carrier] if f.carrier else f
    head = f"{f.app} thread {f.title}" if is_msg else f.kind.capitalize()
    whole = drawn and (
        r.body(target).strip() == it.quote.strip()
        or (not is_msg and r.body(target).strip().endswith(it.quote.strip()))
    )
    note = r.label_note(it)
    held = r.withheld(it)
    text = r.exported_fold(it, f)
    finalizes = r.verb(it) != "Accept"
    state = "Contradiction found, confirm to finalize" if finalizes else "Not reviewed"
    if done:
        state = "Accepted by an expert"
        if [i for a in n.find("a") for i in r.opens(a)] != [it.id]:
            r.fault("wrong text", n, "a link to another item", it.id)
    elif it.reviews and not finalizes:
        state = "Asked again" if it.again else "Reopened"
    acts_on(r, n, "id", {it.id})
    acts_on(r, n, "evidence", {it.id})
    counts = r.words.assumptions[it.assumption].params.get("count_op") is not None
    parts: list[tuple[str, str | None]] = [
        (
            "div.v-title",
            f"{head}{r.file_of(f.source)}"
            f"{' found by the challenge step' if it.id in r.words.challenged else ''}",
        ),
        (
            "span.v-lab",
            f"{it.stance}{state}{'needs expert review' if held else ''}",
        ),
        ("p.quoted", f"Quoted: {it.quote}" if drawn and not whole else None),
        ("p.ev-rec", r.facts.record_line(f, it.quote) if not (drawn and is_msg) else None),
        ("blockquote.v-quote", None if drawn else it.quote),
        ("div.v-facts>span.badge", tier_said(it)),
        ("span.v-src", f"{r.file_of(f.source)}at {f.locator}"),
        ("div.v-facts>strong", r.beside(it) or None),
        (
            "div.v-facts>details.more",
            f"Exported values and model note {text}"
            f" {note if not held else note.split('. ')[0] + '.'}",
        ),
        ("div.v-review>p.for", f"Judged for {r.assumption_text(it.assumption)}"),
        ("div.v-review>p.ev-review", review_line(it) if it.reviews else None),
        (
            "div.v-review>p.hint",
            "Change your decision, under Already decided."
            if done
            else f"{r.verb(it)} if this record is one of those the part above counts;"
            " Dismiss if it is not."
            if it.stance == "supports" and counts
            else f"{r.verb(it)} if this record {it.stance} the part above; Dismiss if it does not.",
        ),
        ("div.v-held", held),
    ]
    r.position(n, k, of)
    if of > 1:
        before = "" if k == 1 else "⟦Previous item⟧Previous item"
        after = "" if k == of else "⟦Next item⟧Next item"
        parts.append(("span.pager", f"⟦Item {k} of {of}⟧{before}{k} of {of}{after}"))
    r.hold(n, parts)
    again = [x for x in n.find("button") if x.attrs.get("value") == "open"]
    reopens = it.reviews and not done and not it.again
    for x in again:  # an item somebody decided before can be opened again
        r.same(x, "⟦open⟧Reopen" if reopens else "")
    if reopens and len(again) != 1:
        r.fault("missing text", n, "", "Reopen")
    r.messages(n, lines if drawn else [], target, is_msg)
    return GO


@rule("claim", "h1.claimtext, textarea")
def _claim_words(r: PageReader, n: Node) -> object:
    assert r.claim is not None  # noqa: S101 - a claim page is read with its claim
    return r.same(n, r.claim.text)


@rule("claim", "p.loc")
def _claim_place(r: PageReader, n: Node) -> object:
    assert r.claim is not None  # noqa: S101
    c = r.claim
    by = "(model-proposed)" if c.proposed else "by the expert"
    wording = "" if c.status == "accepted" and not c.proposed else f"wording {c.status} {by}"
    return r.same(n, r.place_of(c.paragraph) + c.kind.replace("_", " ") + wording)


@rule("claim", "ul.checklist>li")
def _part(r: PageReader, n: Node) -> object:
    """One line of "What has to be true": the assumption's words, its kind and its state."""
    c = r.claim
    head = next((x for x in n.kids if isinstance(x, Node) and x.is_a("div", "ttl")), None)
    a = r.assumption_of(n)
    if c is None or a is None or c.verdict is None:
        r.fault("wrong text", n, r.said(head) if head is not None else "", "a part of this claim")
        return GO
    answers = r.words.history.answers
    yes = {i for i, said in answers.items() if said[0]}
    state, colour = part_state(c, a, yes, r.states.overtaken(c))
    if colour not in n.classes:
        r.fault("wrong text", n, f"drawn as {' '.join(sorted(n.classes))}", colour)
    zone = _zone_line(r, n, c, a)
    waits = sum(x.asks for x in c.items if x.assumption == a.id)
    done = sum(x.assumption == a.id for x in decided(c))
    counts = f"{f'{waits} to review' if waits else ''}{f'{done} decided' if done else ''}"
    role = "core" if a.core else "context, not needed for the verdict"
    if head is not None:
        r.whole(head)
    r.hold(
        n,
        [
            ("li>p.zone-waits", zone),
            ("li>span.said", state),
            ("li>span.counts", counts or None),
            ("li>div.meta", f"{TOPIC[a.kind]} · {role}"),
        ],
    )
    picks = sum(len(x.find("label")) for x in n.find("div", "picks"))
    if picks != waits:  # which item each opens: _pick
        r.fault("missing text", n, f"{picks} items", f"{waits} to pick from")
    return GO


def _zone_line(r: PageReader, n: Node, c: Claim, a: Assumption) -> str | None:
    """What stands under a part whose result another time zone would change: once a page for each
    window, with a link to the question while it waits for the answer."""
    line = r.zones.line(a) if a in r.zones.held(c) else None
    above = n.parent.kids[: n.parent.kids.index(n)] if n.parent is not None else []
    parts = [r.assumption_of(x) for x in above if isinstance(x, Node) and x.is_a("li")]
    if line is None or line in r.zones.lines([x for x in parts if x in r.zones.held(c)]):
        return None
    if not line[1]:
        return line[0]
    if [x.attrs.get("href") for p in n.find("p", "zone-waits") for x in p.find("a")] != [
        "/#zone-question"
    ]:
        r.fault("wrong text", n, "another link", "a link to the question on the Case page")
    return f"{line[0]} The question is on the Case page"


@rule("claim", "div.picks>label")
def _pick(r: PageReader, n: Node) -> object:
    """A line's "Item 3" opens the third card, and that card is judged for this line."""
    a = r.assumption_of(n.up("li"))
    cards = r.root.find("article", "v-item")
    m = re.fullmatch(r"Item (\d+)", r.said(n))
    r.whole(n)
    if m is None or not 0 < int(m[1]) <= len(cards):
        r.fault("wrong text", n, r.said(n), "an item of this claim")
        return None
    it = r.words.items.get(cards[int(m[1]) - 1].attrs.get("id", ""))
    # each card's own control stands right before it
    picks = [x.attrs.get("id", "") for x in r.root.find("input", "vpick")]
    if (
        n.attrs.get("for") != f"pick-{m[1]}"
        or picks.count(f"pick-{m[1]}") != 1
        or (picks.index(f"pick-{m[1]}") != int(m[1]) - 1)
    ):
        r.fault("wrong text", n, f"opens {n.attrs.get('for')}", r.said(n))
    if a is None or it is None or it.assumption != a.id:
        r.fault("wrong text", n, r.said(n), "an item judged for this line")
    return None


@rule("claim", "ul.checklist")
def _parts(r: PageReader, n: Node) -> object:
    """Every assumption has its line, once, in order."""
    if r.claim is not None:
        said = [r.said(x) for x in n.find("div", "ttl")]
        waits = {x.assumption for x in r.claim.items if x.asks}
        # the core parts first, and of those the ones with records to review
        want = sorted(r.claim.assumptions, key=lambda a: (not a.core, a.id not in waits))
        r.listed(n, said, [shown(a.text) for a in want], "a part of the claim")
    return GO


@rule("claim", "aside.viewer")
def _viewer(r: PageReader, n: Node) -> object:
    """Every item that waits for the expert has its card; when none does, those an expert
    accepted have theirs."""
    if r.claim is not None:
        there = [x.attrs.get("id") for x in n.find("article", "v-item")]
        for it in r.claim.items:
            if it.asks and there.count(it.id) != 1:
                r.fault("missing text", n, "", f"one card for {it.id}")
        done, c = accepted(r.claim), r.claim
        none = not (any(x.asks for x in c.items) or r.states.untested(c) or r.states.near(c))
        r.hold(
            n,
            [
                ("h2.v-h", f"Accepted by an expert ({len(done)})" if done else None),
                ("div.v-empty", empty(len(decided(c))) if none and decided(c) else None),
            ]
            if decided(c)
            else [("h2.v-h", None)],
        )
        if done and len(there) != len(done):
            r.fault("missing text", n, f"{len(there)} cards", f"{len(done)} accepted items")
    return GO


@rule("claim", "p.signoff")
def _signed(r: PageReader, n: Node) -> object:
    said = r.states.signoff(r.claim) if r.claim is not None else None
    return r.same(n, said or "(nobody signed this verdict off)")


@rule("claim", "ul.why-lines>li")
def _why(r: PageReader, n: Node) -> object:
    if r.claim is None or r.said(n) not in [bare(x) for x in r.states.why(r.claim)]:
        r.fault("unread text", n, r.said(n))
    r.whole(n)
    return None


@rule("claim", "div.why")
def _all_whys(r: PageReader, n: Node) -> object:
    if r.claim is not None:
        # a part the records back is told apart, after the others
        said = [[r.said(x) for x in ul.find("li")] for ul in n.find("ul", "why-lines")]
        want = [bare(x) for x in r.states.why(r.claim)]
        last = said[1] if len(said) > 1 else []
        now = [x for x in want if x not in last] + [x for x in want if x in last]
        r.listed(n, [x for one in said for x in one], now, "why")
        if any(not x.startswith("Shown by ") for x in last):
            r.fault("wrong text", n, " | ".join(last), "only parts the records show")
    return GO


@rule("claim", "details.fold table")
def _working(r: PageReader, n: Node) -> object:
    """The rules' working: the assumptions and the checks as stored, row by row."""
    c = r.claim
    if c is None or "recs" in n.classes:
        return GO
    heads = [r.said(x) for x in n.find("th")]
    rows = [x for x in n.find("tr") if x.one("td")]
    if heads == ["Assumption", "Kind", "Core", "Covered (computed by the rules)"]:
        want = [
            [bare(a.text), a.kind, "yes" if a.core else "no", r.cover(c, a)] for a in c.assumptions
        ]
    elif heads == ["Check", "Outcome", "What was searched", "Detail"]:
        want = [[f"{k.name} {k.version}", k.outcome, k.searched, k.detail] for k in c.checks]
    else:
        return GO
    for x in n.find("th"):
        r.whole(x)
    r.cells(n, rows, want)
    return None


@rule("claim", "details#technical ul")
def _all_reasons(r: PageReader, n: Node) -> object:
    v = r.claim.verdict if r.claim is not None else None
    if v is not None and len(n.find("li")) < len(v.reasons):
        r.fault("missing text", n, "", v.reasons[-1])
    return GO


@rule("claim", "div.holdings")
def _files(r: PageReader, n: Node) -> object:
    """The phone files a claim with nothing tested could have been tested on."""
    said = [r.said(x) for x in n.find("li")]
    r.listed(n, said, r.held_files(), "a file of the case")
    return GO


@rule("claim", "details#technical ul>li")
def _reasons(r: PageReader, n: Node) -> object:
    """Technical details: the reasons exactly as stored, in order."""
    c, ul = r.claim, n.parent
    assert c is not None and ul is not None  # noqa: S101 - the selector picks a list's line
    if c.verdict is None:
        return GO
    i = [x for x in ul.kids if isinstance(x, Node)].index(n)
    return r.same(n, c.verdict.reasons[i] if i < len(c.verdict.reasons) else "")


@rule("claim", "details.fold blockquote")
def _printed(r: PageReader, n: Node) -> object:
    assert r.claim is not None  # noqa: S101
    return r.same(n, r.words.paragraphs[r.claim.paragraph].whole)


@rule("claim", "span.verdict")
def _verdict(r: PageReader, n: Node) -> object:
    assert r.claim is not None  # noqa: S101
    return r.same(n, r.states.label(r.claim))


@rule("claim evidence", "p.cited-note")
def _note(r: PageReader, n: Node) -> object:
    """How to read the times: the zone named is the one the page's times are read in."""
    if n.up("div", "no-answer") is not None and r.claim is not None:
        ids = r.unanswered(r.claim)[: no_answers.SHOWN]
        return r.same(n, r.times_note([r.facts.recs[i] for i in ids]))
    box = n.up("div", "v-blocks") or n.up("div", "asm-ev")
    return GO if box is None else failed_note(r, n)


@rule("claim", "table.recs")
def _cited(r: PageReader, n: Node) -> object:
    """The records a failed check cites, each a row, in the check's order."""
    k = failed_check(r, n)
    if k is None:
        r.fault("wrong text", n, "a table of records", "a failed check that cites them")
        return None
    recs = [r.facts.recs[i] for i in k.records if i in r.facts.recs]
    r.table_of(n, recs, recs[:12])
    return None


@rule("claim", "div.no-answer")
def _no_answer(r: PageReader, n: Node) -> object:
    """The records the AI gave no usable answer about, as the audit logged them, in order."""
    assert r.claim is not None  # noqa: S101
    ids, found = r.unanswered(r.claim), n.find("li")
    recs = [r.facts.recs[i] for i in ids[: no_answers.SHOWN]]
    want = [
        f"{f.words if f.words.strip() else '(no text)'} · {r.facts.record_line(f, f.words)}"
        + (" · Open it in its conversation" if f.kind == "message" else "")
        for f in recs
    ]
    lead = n.one("p")
    if lead is None or r.said(lead) != no_answers.told(len(ids)):
        r.fault("wrong text", n, r.said(lead) if lead else "", no_answers.told(len(ids)))
    r.each(n, found, want + no_answers.more(len(ids)))
    for li, f in zip(found, recs, strict=False):
        if any(i != f.id for a in li.find("a") for i in r.opens(a)):
            r.fault("wrong text", li, r.said(li), f"a link that opens {f.id}")
    return GO


@rule("claim", "ol.cited")
def _cited_values(r: PageReader, n: Node) -> object:
    k = failed_check(r, n)
    ids = k.records[:12] if k is not None else []
    want = []
    for i in ids:
        f = r.facts.recs.get(i)
        if f is not None:
            want.append(f"{r.facts.exported(f)} · {f.id}{r.carrier_note(f)}")
    r.each(n, n.find("li"), want)
    return None


# ---------------------------------------------------------------- the records a failed check cites


def failed_check(r: PageReader, n: Node) -> Check | None:
    """The failed check a block belongs to: the blocks are drawn one a check, in order, under
    the line the check failed on or beside the claim."""
    box = n
    while box.parent is not None and not any(
        isinstance(k, Node) and k.is_a("h3", "ev-group") for k in box.parent.kids
    ):
        box = box.parent
    if box.parent is None or r.claim is None:
        return None
    kids = [k for k in box.parent.kids if isinstance(k, Node)]
    at = sum(1 for k in kids[: kids.index(box) + 1] if k.is_a("h3", "ev-group")) - 1
    fails = r.states.failed_checks(r.claim)
    line = box.up("ul", "checklist")
    if line is not None:
        a = r.assumption_of(box.up("li"))
        fails = [k for k in fails if a is not None and k.assumption == a.id]
    return fails[at] if 0 <= at < len(fails) else None


def failed_note(r: PageReader, n: Node) -> object:
    """The line above a failed check's records: the assumption, or what the records are."""
    k = failed_check(r, n)
    if k is None:
        return GO
    if r.said(n).startswith("Assumption: "):
        return r.same(n, f"Assumption: {r.assumption_text(k.assumption)}")
    recs = [r.facts.recs[i] for i in k.records if i in r.facts.recs]
    if len(recs) != len(k.records):
        return GO
    one = len(recs) == 1
    only = all(f.kind == "message" for f in recs)
    apps = {f.app for f in recs if f.kind == "message"}
    threads = {f.thread: f.title for f in recs if f.kind == "message"}
    files = {f.source for f in recs}
    app = next(iter(apps)) if len(apps) == 1 else ""
    thread = next(iter(threads.values())) if len(threads) == 1 else ""
    file = r.file_of(next(iter(files))) if len(files) == 1 else ""
    if app and only:
        out = f"Observed {app} message{'' if one else 's'}" + (
            f" in thread {thread}" if thread else ""
        )
        out += (f", {file}" if thread else f" in {file}") if file else ""
    else:
        out = f"Observed record{'' if one else 's'}" + (f" in {file}" if file else "")
        count = sum(1 for f in recs if f.kind == "message")
        if app:
            of = app + (f" thread {thread}" if thread else "")
            out += f"; the message{' is' if count == 1 else 's are'} from {of}"
    times = r.times_note(recs)
    return r.same(n, f"{out}.{' ' + times if times else ''}")


# ---------------------------------------------------------------- what stands around the parts


@rule("claim", "span.tally")
def _tally(r: PageReader, n: Node) -> object:
    """The heading's counts: how many lines of each state, when there is more than one line."""
    box = n.up("section", "truths")
    lines = [] if box is None else [x for x in box.find("li") if fits(x, steps("ul.checklist>li"))]
    states = Counter(r.said(x).split(" (")[0] for li in lines for x in li.find("span", "said"))
    return r.same(n, "".join(f"{w} {k}" for w, k in states.items()) if len(lines) > 1 else "")


@rule("claim", "nav.crumbs")
def _crumbs(r: PageReader, n: Node) -> object:
    """The claims before and after this one, its place among them, and the next that waits."""
    c, order, waits = r.claim, r.words.order, r.states.waiting
    assert c is not None  # noqa: S101
    i = order.index(c.id)
    if c.id in waits:
        k = waits.index(c.id)
        waits = waits[k + 1 :] + waits[:k]
    links = [("All claims", None)]
    out = "⟦Claims, one at a time⟧All claims"
    for step, word in ((-1, "Previous"), (1, "Next")):
        if 0 <= i + step < len(order):
            other = order[i + step]
            out += f"⟦{word}: {other}⟧⟦{word} claim, {other}⟧"
            links.append((other, other))
        out += f"{c.id} of {len(order)}" if step < 0 else ""
    if waits:
        out += f"Next needing you: {waits[0]}"
        links.append((waits[0], waits[0]))
    for a, (text, cid) in zip(n.find("a"), links, strict=False):
        if cid is not None and r.opens(a) != [cid]:
            r.fault("wrong text", a, a.attrs.get("href", ""), f"the page of {text}")
    return r.same(n, out)


@rule("claim", "a.nextup")
def _next_up(r: PageReader, n: Node) -> object:
    """The same link at the foot of the page."""
    assert r.claim is not None  # noqa: S101
    waits = r.states.waiting
    k = waits.index(r.claim.id) + 1 if r.claim.id in waits else 0
    first = (waits[k:] + waits[:k])[0] if waits else ""
    if r.opens(n) != ([first] if first else []):
        r.fault("wrong text", n, n.attrs.get("href", ""), f"the page of {first}")
    return r.same(n, f"Next needing you: {first}")


ELSEWHERE = ("Not tested: ", "Verdict not yet ")


@rule("claim", "section.vcard")
def _verdict_card(r: PageReader, n: Node) -> object:
    """What the claim waits for and what is not established, each line once, in order."""
    assert r.claim is not None  # noqa: S101
    # what the page's other parts say already: the empty search, the verdict's own buttons
    needs = [t for _, t in r.states.needs(r.claim) if not t.startswith(ELSEWHERE)]
    steps_ = [x for ul in n.find("ul", "needs") for x in ul.find("li")]
    r.listed(n, [r.said(x) for x in steps_], needs, "a next step")
    gaps = n.find("div", "gap")
    want = [f"{k} {t}" for k, t in r.states.gap_lines(r.claim)]
    r.listed(n, [r.said(x) for x in gaps], want, "what is not established")
    for x in (*steps_, *gaps):
        r.whole(x)
    return GO


@rule("claim", "section#near-miss")
def _near(r: PageReader, n: Node) -> object:
    """What the checks almost matched, each once, with the question the expert answers."""
    assert r.claim is not None  # noqa: S101
    groups = r.states.near(r.claim)
    found = n.find("li")
    r.hold(n, [("h2", TITLE)])
    said = [r.states.answer(g) for g in groups]
    told = [x and (x[0], person(x[1]), shown(x[2])) for x in said]
    r.each(n, found, [asked(g, shown(g[0].detail), t) for g, t in zip(groups, told, strict=True)])
    for li, g in zip(found, groups, strict=False):
        acts_on(r, li, "check", {k.id for k in g})
        opens = [i for a in li.find("a") if r.said(a) == "Open it" for i in r.opens(a)]
        if opens != [i for i in g[0].records if i.startswith("msg:")]:
            r.fault("wrong text", li, " ".join(opens), " ".join(g[0].records))
    return GO


@rule("claim", "p.gap-detail")
def _search(r: PageReader, n: Node) -> object:
    """What a check searched and what it found, as stored."""
    assert r.claim is not None  # noqa: S101
    said = r.said(n)
    if not any(
        said in (bare(f"Searched {k.searched}"), bare(f"Found {k.detail.removeprefix('Found ')}"))
        for k in r.claim.checks
    ):
        r.fault("wrong text", n, said, "a check's own words")
    r.whole(n)
    return None


@rule("claim", "p.ev-review")
def _review(r: PageReader, n: Node) -> object:
    assert r.claim is not None  # noqa: S101
    k = r.states.to_confirm(r.claim)
    return r.same(n, f"{CONFIRM} ({k}): go to the first.") if k else GO


@rule("claim", "details.why-tech>p.muted")
def _refused(r: PageReader, n: Node) -> object:
    """Why the claim was not tested, as the run logged it."""
    assert r.claim is not None  # noqa: S101
    told = str(r.words.logged.get(r.claim.id, {}).get("not_tested") or "")
    return (
        r.same(n, "Refused:" + as_written(told, r.claim.text).partition("Refused:")[2])
        if told
        else GO
    )


@rule("claim", "details#irrelevant li")
def _irrelevant(r: PageReader, n: Node) -> object:
    """A record the model set aside: its quote and its record line."""
    assert r.claim is not None  # noqa: S101
    ids = [i for x in n.find("a") for i in r.opens(x)]
    it = r.words.items.get(ids[0]) if ids else None
    if it is None or it not in r.claim.items or it.stance != "irrelevant":
        r.fault("wrong text", n, r.said(n), "a record of this claim labeled irrelevant")
        return None
    held = " needs expert review" if r.states.withheld(it) else ""
    line = r.facts.record_line(r.facts.recs[it.record], it.quote)
    return r.same(n, f"{it.quote} · {line} · Open, or flag this label{held}")
